"""The agent's document search tool (M3-04).

search_documents runs the hybrid search in retrieval/search.py over the project
documentation and the KDD Cup 1998 data dictionary, and returns the best passages with
their citations (file > section), so that Claude can answer questions about definitions,
decisions, data quality, and limitations, and cite its sources.

The search index is loaded on the first search, together with the embedding model. If a
document has changed since the index was built, the result says so, so that Claude can
mention it; rebuild the index with: uv run python -m retrieval.index
"""

from dataclasses import dataclass, field

SEARCH_RESULTS = 5

SEARCH_TOOL = {
    "name": "search_documents",
    "description": (
        "Search the project documentation and the KDD Cup 1998 data dictionary. Returns up to "
        f"{SEARCH_RESULTS} passages, each with its citation (file > section). Use it for the meaning "
        "of a field or a code, the project's design decisions, data quality findings, how the "
        "models were built and evaluated, and the project's limitations. It does not query the data."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "What to look for, in plain words; include field names or codes if known."},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


class SearchFailed(Exception):
    """The search could not run, for example because the index has not been built."""


@dataclass
class SearchRecord:
    query: str
    citations: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)  # documents changed since the index was built
    error: str = ""

    def to_model_dict(self, results) -> dict:
        reply = {"results": [result.to_model_dict() for result in results]}
        if self.stale:
            reply["note"] = ("These documents changed after the search index was built, so their "
                             "passages may be out of date: " + ", ".join(self.stale))
        return reply


class DocumentSearch:
    """Loads the retriever on first use, so that questions without a search pay nothing."""

    def __init__(self):
        self._retriever = None
        self._stale: list[str] | None = None

    def search(self, query: str) -> tuple[SearchRecord, list]:
        record = SearchRecord(query=query)
        try:
            if self._retriever is None:
                from retrieval.search import Retriever  # loads NumPy, BM25, and fastembed
                self._retriever = Retriever()
                self._stale = self._retriever.stale_sources()
            results = self._retriever.search(query, k=SEARCH_RESULTS)
        except FileNotFoundError as error:
            raise SearchFailed(f"The search index is missing ({error}). Build it with: "
                               "uv run python -m retrieval.index") from None
        record.citations = [result.chunk.citation for result in results]
        record.stale = self._stale or []
        return record, results
