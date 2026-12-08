"""The Retrieval Lab: the same question, searched up to three ways side by side.

Each COLUMN is one way to search: an index (how the documents were cut and
embedded), a mode (meaning, words or hybrid), how many passages (top k), and
reranking on or off. The Lab runs each one with the real retrieval.search and
shows what each found, how long it took and what it cost.

Two columns can use different indexes, whose passages are cut differently, so
"the same passage" can't mean the same chunk id. It means the same PLACE: two
hits are the same when they are in the same document and overlap by at least
half of the shorter one. Each hit says which other columns found it too, and
the summary says how much each pair of columns agrees.
"""
from dataclasses import dataclass, field

from . import retrieval

LETTERS = ("A", "B", "C")
LAB_INDEXES, DEMO_LAB_INDEXES = 3, 2   # indexes besides the main one


@dataclass
class Column:
    letter: str
    chunk_set: object            # a ChunkSet
    mode: str = "hybrid"
    k: int = retrieval.DEFAULT_K
    rerank: bool = False
    result: object = None        # a retrieval.SearchResult
    problem: str | None = None
    also: dict = field(default_factory=dict)   # hit rank -> letters of the other columns that found it

    @property
    def label(self):
        bits = [retrieval.MODES[self.mode], f"top {self.k}"]
        if self.rerank:
            bits.append("reranked")
        return " · ".join(bits)


def same_place(a, b):
    """Two passages (document_id, start, end) are the same when they overlap by half the shorter."""
    if a[0] != b[0]:
        return False
    overlap = min(a[2], b[2]) - max(a[1], b[1])
    return overlap > 0 and overlap >= 0.5 * min(a[2] - a[1], b[2] - b[1])


def place_of(hit):
    return hit.chunk.document_id, hit.chunk.start_char, hit.chunk.end_char


def run(s, app, user, question, columns, document_ids=None):
    """Search with every column, then mark which hits the other columns found too.
    The caller commits (paid searches write to the ledger)."""
    for column in columns:
        try:
            column.result = retrieval.search(s, app, user, column.chunk_set, question, column.mode, column.k,
                                             column.rerank, document_ids)
        except retrieval.SearchProblem as problem:
            column.problem = str(problem)
    for column in columns:
        if column.result is None:
            continue
        for hit in column.result.hits:
            column.also[hit.rank] = [other.letter for other in columns if other is not column and other.result
                                     and any(same_place(place_of(hit), place_of(o)) for o in other.result.hits)]
    return columns


def agreement(columns):
    """[(letter, letter, shared, of)]: for each pair, how many of the first column's passages the
    second found too."""
    out = []
    ready = [column for column in columns if column.result is not None]
    for i, a in enumerate(ready):
        for b in ready[i + 1:]:
            shared = sum(1 for hit in a.result.hits if b.letter in a.also.get(hit.rank, []))
            out.append((a.letter, b.letter, shared, len(a.result.hits)))
    return out
