"""The source viewer: a document's pages with the cited words MARKED.

A citation keeps the cited sentences' place in the document's full text
(start_char to end_char), and the full text never changes. So the viewer can
always find the words again, even after the index is built another way (the
passage that held them is then gone, but the place isn't).

The page is drawn from the same blocks as the document page (parsing.blocks),
and each block's text is cut where a cited range starts and ends.
"""
from dataclasses import dataclass

from markupsafe import Markup, escape

from . import parsing


@dataclass
class MarkedBlock:
    kind: str          # heading, item, para
    level: int
    html: Markup       # the block's words, with the cited parts in <mark>
    marked: bool
    first: bool = False  # the first marked block on the page (the page scrolls to it)


def text_start(block):
    """Where a block's words start in the full text: after a heading's "## " or an item's "- "."""
    if block.kind == "heading":
        return block.start + block.level + 1
    if block.kind == "item":
        return block.start + 2
    return block.start


def merged(cuts):
    out = []
    for a, b in sorted(cuts):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def marked(text, start, ranges):
    """`text` (which starts at `start` in the full text) as safe HTML, the parts inside any
    of the (start, end) ranges in <mark>. Returns (html, anything marked)."""
    end = start + len(text)
    cuts = merged([(max(a, start) - start, min(b, end) - start) for a, b in ranges if max(a, start) < min(b, end)])
    pieces, at = [], 0
    for a, b in cuts:
        pieces.append(escape(text[at:a]))
        pieces.append(Markup('<mark class="cited">') + escape(text[a:b]) + Markup("</mark>"))
        at = b
    pieces.append(escape(text[at:]))
    return Markup("").join(pieces), bool(cuts)


def page_span(page):
    return page.start_char, page.start_char + len(page.text)


def pages_with(document, ranges):
    """[(page, [MarkedBlock])] for every page the ranges touch, in order."""
    out, first_done = [], False
    for page in document.pages:
        start, end = page_span(page)
        if not any(a < end and b > start for a, b in ranges):
            continue
        blocks = []
        for block in parsing.blocks(page.text, page.start_char):
            html, hit = marked(block.text, text_start(block), ranges)
            item = MarkedBlock(block.kind, block.level or 0, html, hit)
            if hit and not first_done:
                item.first, first_done = True, True
            blocks.append(item)
        out.append((page, blocks))
    return out
