"""Build the search index of the project documents (M3-04).

Run from the repository root:

    uv run python -m retrieval.index

Cuts the documents into chunks (retrieval/documents.py), embeds each chunk with a local
open model run by fastembed, and saves to retrieval/index/:

- chunks.json: the file, section, and text of every chunk;
- embeddings.npy: one normalized embedding per chunk, in the same order;
- manifest.json: the model, the library version, the build time, the number of chunks,
  and the SHA-256 hash of every source file, so that retrieval/search.py can tell when a
  document has changed since the index was built.

The first run downloads the model into retrieval/cache/. The index and the cache are not
committed (docs/decisions.md, D12). Prints counts only.
"""

import hashlib
import importlib.metadata
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from retrieval.documents import all_chunks, sources

INDEX_DIR = Path("retrieval/index")
CACHE_DIR = Path("retrieval/cache")
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"


def embedding_model():
    from fastembed import TextEmbedding
    return TextEmbedding(model_name=EMBEDDING_MODEL, cache_dir=str(CACHE_DIR))


def normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return (vectors / np.where(norms == 0, 1, norms)).astype("float32")


def file_hashes() -> dict[str, str]:
    return {path.as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources()}


def main() -> int:
    started = time.perf_counter()
    chunks = all_chunks()
    counts = Counter(chunk.source for chunk in chunks)
    for source, count in counts.items():
        print(f"{source}: {count} chunk{'' if count == 1 else 's'}")
    print(f"Total: {len(chunks)} chunks. Embedding with {EMBEDDING_MODEL}.", flush=True)

    model = embedding_model()
    vectors = normalize(np.array(list(model.passage_embed([chunk.search_text for chunk in chunks]))))

    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "chunks.json").write_text(json.dumps(
        [{"source": c.source, "section": c.section, "text": c.text} for c in chunks], indent=1) + "\n",
        encoding="utf-8")
    np.save(INDEX_DIR / "embeddings.npy", vectors)
    manifest = {
        "embedding_model": EMBEDDING_MODEL,
        "fastembed": importlib.metadata.version("fastembed"),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "chunks": len(chunks),
        "dimensions": int(vectors.shape[1]),
        "sources": file_hashes(),
    }
    (INDEX_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {INDEX_DIR}/: {len(chunks)} chunks, {vectors.shape[1]} dimensions, "
          f"in {time.perf_counter() - started:.1f} s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
