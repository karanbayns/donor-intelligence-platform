"""Hybrid search over the project documents (M3-04).

Retriever loads the index built by retrieval/index.py and ranks the chunks for a query in
two ways: by cosine similarity between the query's embedding and each chunk's embedding,
and by BM25 keyword scores, which find exact codes such as RFA_2 or TCODE that an
embedding can miss. Reciprocal rank fusion merges the two rankings: each chunk scores
1 / (RRF_K + rank) in each ranking, and the scores are added.

Retriever.stale_sources() lists the documents that have changed, appeared, or disappeared
since the index was built; rebuild the index when it is not empty.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from retrieval.documents import Chunk
from retrieval.index import EMBEDDING_MODEL, INDEX_DIR, embedding_model, file_hashes, normalize

RRF_K = 60  # the usual constant of reciprocal rank fusion
CANDIDATES = 50  # how deep each ranking is read before the two are merged


# Common English words carry no meaning for keyword ranking, and dilute the field names.
STOPWORDS = frozenset(
    "a about above after all an and any are as at be been but by can could did do does doing "
    "for from had has have how i if in into is it its may might more most no not of on or "
    "other our should so such than that the their them then there these they this those to "
    "was we were what when where which while who whom why will with would you your".split())


def tokens(text: str) -> list[str]:
    """Lowercase words and codes, without common words; underscores are kept, so rfa_2 stays one token."""
    return [token for token in re.findall(r"[a-z0-9_]+", text.lower()) if token not in STOPWORDS]


@dataclass(frozen=True)
class Result:
    chunk: Chunk
    score: float  # the fused score
    embedding_rank: int | None  # 1 is best; None if outside the first CANDIDATES
    keyword_rank: int | None

    def to_model_dict(self) -> dict:
        return {"citation": self.chunk.citation, "text": self.chunk.text}


class Retriever:
    def __init__(self, index_dir: Path = INDEX_DIR):
        self.manifest = json.loads((index_dir / "manifest.json").read_text(encoding="utf-8"))
        if self.manifest["embedding_model"] != EMBEDDING_MODEL:
            raise RuntimeError(f"The index was built with {self.manifest['embedding_model']}, but "
                               f"search uses {EMBEDDING_MODEL}. Rebuild it: uv run python -m retrieval.index")
        records = json.loads((index_dir / "chunks.json").read_text(encoding="utf-8"))
        self.chunks = [Chunk(**record) for record in records]
        self.embeddings = np.load(index_dir / "embeddings.npy")
        if len(self.chunks) != len(self.embeddings):
            raise RuntimeError("The index is inconsistent; rebuild it: uv run python -m retrieval.index")
        self.bm25 = BM25Okapi([tokens(chunk.search_text) for chunk in self.chunks])
        self._model = None  # loaded on the first search

    def stale_sources(self) -> list[str]:
        built, current = self.manifest["sources"], file_hashes()
        return sorted({path for path in built.keys() | current.keys() if built.get(path) != current.get(path)})

    def search(self, query: str, k: int = 5) -> list[Result]:
        if self._model is None:
            self._model = embedding_model()
        vector = normalize(np.array([next(iter(self._model.query_embed(query)))]))[0]
        similarity = self.embeddings @ vector
        keyword = self.bm25.get_scores(tokens(query))

        embedding_order = np.argsort(-similarity, kind="stable")[:CANDIDATES]
        keyword_order = [index for index in np.argsort(-keyword, kind="stable")[:CANDIDATES] if keyword[index] > 0]
        embedding_rank = {int(index): rank for rank, index in enumerate(embedding_order, start=1)}
        keyword_rank = {int(index): rank for rank, index in enumerate(keyword_order, start=1)}
        fused = {index: sum(1.0 / (RRF_K + ranks[index]) for ranks in (embedding_rank, keyword_rank) if index in ranks)
                 for index in embedding_rank.keys() | keyword_rank.keys()}
        best = sorted(fused, key=lambda index: (-fused[index], index))[:k]
        return [Result(self.chunks[index], fused[index], embedding_rank.get(index), keyword_rank.get(index))
                for index in best]
