"""Cutting documents into passages ("chunks"): the first step of retrieval.

Search can't hand Claude a whole library, so each document is cut into passages of a
few hundred tokens. Each passage is embedded (embeddings.py) and searched on its own.
How you cut changes what search can find, so there are three ways (the Retrieval Lab
compares them in stage 7):

- **paragraph** (the default): follows the document's shape. A heading always starts a
  new passage, and whole paragraphs and list items are packed together up to `size`
  tokens. A paragraph bigger than that is split between its sentences.
- **fixed**: a window of `size` tokens that slides along the text, `overlap` tokens back
  each time. It ignores headings and sentences, so a passage may start mid-sentence: the
  plainest way, and a useful baseline to compare against.
- **sentence**: whole sentences packed up to `size` tokens; the next passage starts with
  the last sentences of this one (up to `overlap` tokens), so an answer that sits on the
  border is whole in one of them. It never crosses a heading.

Every passage is a span of the document's FULL TEXT (start_char, end_char): its text is
exactly `full_text[start:end]`, so a citation can always be found again. It also knows
its page and its HEADING PATH ("Leave > Vacation Leave"), which is added in front of the
text when it is embedded, so a passage that only says "15 days a year" still says what
it is about.

Tokens here are an ESTIMATE (words and punctuation marks; long words count twice), close
to what embedding models count. The money is counted from Voyage's own count.
"""
import bisect
import re
from dataclasses import dataclass

from . import parsing, sentences

STRATEGIES = {
    "paragraph": "Paragraphs, along the headings",
    "fixed": "Fixed windows of tokens",
    "sentence": "Whole sentences, with overlap",
}
DEFAULTS = {"paragraph": (300, 0), "fixed": (200, 40), "sentence": (200, 50)}  # (size, overlap)
SIZES = (100, 150, 200, 300, 400, 600, 800)
OVERLAPS = (0, 25, 50, 100)
TOKEN = re.compile(r"\w+|[^\w\s]")


def approx_tokens(text):
    """About how many tokens a model would count: each word or mark is one, a long word two."""
    return sum(1 + len(piece) // 9 for piece in TOKEN.findall(text))


def clean_settings(strategy, size, overlap):
    """(strategy, size, overlap) made safe: a known strategy, a size from the list, an overlap
    under half the size (the paragraph way has none)."""
    if strategy not in STRATEGIES:
        strategy = "paragraph"
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = DEFAULTS[strategy][0]
    size = min(SIZES, key=lambda allowed: abs(allowed - size))
    try:
        overlap = int(overlap)
    except (TypeError, ValueError):
        overlap = DEFAULTS[strategy][1]
    overlap = 0 if strategy == "paragraph" else max(0, min(overlap, size // 2))
    return strategy, size, overlap


@dataclass
class Piece:
    """One passage, before it is saved as a Chunk."""
    start: int
    end: int
    page: int
    page_end: int
    heading: str
    text: str
    tokens: int


@dataclass
class Unit:
    """Something chunkers pack: a block, a sentence or a word, with its place and heading path."""
    start: int
    end: int
    tokens: int
    path: tuple
    is_heading: bool = False


class Layout:
    """A document's full text, its page starts and its blocks with their heading paths."""

    def __init__(self, full_text, page_starts):
        self.text = full_text
        self.page_starts = list(page_starts) or [0]
        self.blocks = []  # (Block, heading path)
        path = []  # [(level, title)]
        for n, start in enumerate(self.page_starts):
            end = self.page_starts[n + 1] - len(parsing.PAGE_JOIN) if n + 1 < len(self.page_starts) else len(full_text)
            for block in parsing.blocks(full_text[start:end], start):
                # The heading that opens the document is its title: the passage already says
                # which document it is from, so the title stays out of the path.
                if block.kind == "heading" and not (block.level == 1 and not self.blocks):
                    path = [(level, title) for level, title in path if level < block.level] + [(block.level, block.text)]
                self.blocks.append((block, tuple(title for _, title in path)))

    def page_of(self, char):
        return bisect.bisect_right(self.page_starts, char)  # pages count from 1

    def piece(self, start, end, path):
        text = self.text[start:end]
        return Piece(start, end, self.page_of(start), self.page_of(max(start, end - 1)), " > ".join(path), text,
                     approx_tokens(text))

    def sentence_units(self, block, path):
        return [Unit(s, e, approx_tokens(self.text[s:e]), path) for s, e in sentences.spans(
            self.text[block.start:block.end], block.start)]


def chunk(full_text, page_starts, strategy="paragraph", size=300, overlap=0):
    """The passages of one document: [Piece], in reading order."""
    strategy, size, overlap = clean_settings(strategy, size, overlap)
    layout = Layout(full_text, page_starts)
    if not layout.blocks:
        return []
    return {"paragraph": by_paragraph, "fixed": by_window, "sentence": by_sentence}[strategy](layout, size, overlap)


def pack(layout, units, size, overlap=0):
    """Put units together up to `size` tokens. A heading unit always starts a new passage
    (and is never left alone at the end of one). The next passage repeats the last units of
    this one, up to `overlap` tokens."""
    pieces, current = [], []

    def has_words(group):
        return any(not unit.is_heading for unit in group)

    def close():
        words = next(unit for unit in current if not unit.is_heading)  # its path names the section
        pieces.append(layout.piece(current[0].start, current[-1].end, words.path))

    for unit in units:
        if current and has_words(current):
            if unit.is_heading:
                close()
                current = []
            elif sum(u.tokens for u in current) + unit.tokens > size:
                close()
                # Repeat the end of this passage, but never across a heading.
                current = [u for u in carry_over(current, overlap) if u.path == unit.path]
        current.append(unit)
    if current and has_words(current):
        close()
    return pieces


def carry_over(units, overlap):
    """The last units, up to `overlap` tokens (never the whole passage again)."""
    kept, total = [], 0
    for unit in reversed(units[1:]):
        if total + unit.tokens > overlap:
            break
        kept.insert(0, unit)
        total += unit.tokens
    return kept


def by_paragraph(layout, size, overlap):
    units = []
    for block, path in layout.blocks:
        tokens = approx_tokens(block.text)
        if block.kind == "heading":
            units.append(Unit(block.start, block.end, tokens, path, is_heading=True))
        elif tokens <= size:
            units.append(Unit(block.start, block.end, tokens, path))
        else:  # too big for one passage: its sentences are the units
            units.extend(layout.sentence_units(block, path))
    return pack(layout, units, size, 0)


def by_sentence(layout, size, overlap):
    units = []
    for block, path in layout.blocks:
        if block.kind == "heading":
            units.append(Unit(block.start, block.end, approx_tokens(block.text), path, is_heading=True))
        else:
            units.extend(layout.sentence_units(block, path))
    return pack(layout, units, size, overlap)


def by_window(layout, size, overlap):
    """Slide over the words of the whole text: `size` tokens a window, `overlap` tokens back each time."""
    words = [(m.start(), m.end(), approx_tokens(m.group())) for m in re.finditer(r"\S+", layout.text)]
    block_starts = [block.start for block, _ in layout.blocks]
    pieces, first = [], 0
    while first < len(words):
        total, last = 0, first
        while last < len(words) and (total + words[last][2] <= size or last == first):
            total += words[last][2]
            last += 1
        start, end = words[first][0], words[last - 1][1]
        at = max(0, bisect.bisect_right(block_starts, start) - 1)
        pieces.append(layout.piece(start, end, layout.blocks[at][1]))
        if last >= len(words):
            break
        back, step_back = 0, last
        while step_back - 1 > first and back + words[step_back - 1][2] <= overlap:
            step_back -= 1
            back += words[step_back][2]
        first = step_back
    return pieces
