"""Cutting documents into passages (chunking.py) and sentences (sentences.py)."""
from pathlib import Path

import pytest

from page_turner import chunking, parsing, sentences

SAMPLES = Path(__file__).resolve().parent.parent / "page_turner" / "samples"
SAMPLE_NAMES = ["sinag-staff-handbook.pdf", "sb5-home-battery-manual.docx", "q3-planning-notes.md", "customer-faq.md"]


def sample(name):
    parsed = parsing.parse_upload(name, (SAMPLES / name).read_bytes())
    return parsed.text, parsed.page_starts()


def long_section():
    """A document with one heading and enough sentences for several passages."""
    body = " ".join(f"Rule number {n} says that crews check the harness and the anchor before work." for n in range(1, 41))
    text = f"# Safety Rules\n\n## On the Roof\n\n{body}\n\n## In the Van\n\nKeep the tools tied down while driving."
    return text, [0]


# ---------- Sentences ----------

@pytest.mark.parametrize("text, expected", [
    ("Leave is 15 days. Sick leave is 10 days.", ["Leave is 15 days.", "Sick leave is 10 days."]),
    ("See p. 4 and No. 3, e.g. the form. Then sign.", ["See p. 4 and No. 3, e.g. the form.", "Then sign."]),
    ("Ask J. Cruz first. Done!", ["Ask J. Cruz first.", "Done!"]),
    ('He said "Go." Then he left.', ['He said "Go."', "Then he left."]),
    ("It costs PHP 1,500. 30 days later it is paid.", ["It costs PHP 1,500.", "30 days later it is paid."]),
    ("pay 1.25 days per month", ["pay 1.25 days per month"]),
    ("## Vacation Leave", ["Vacation Leave"]),
    ("- Bring your ID. Then go.\n\nNext block", ["Bring your ID.", "Then go.", "Next block"]),
])
def test_sentences(text, expected):
    assert sentences.split(text) == expected


def test_sentence_spans_point_into_the_text():
    text = "## Leave\n\nLeave is 15 days. Sick leave is 10 days."
    for start, end in sentences.spans(text, offset=100):
        assert text[start - 100:end - 100] in ("Leave", "Leave is 15 days.", "Sick leave is 10 days.")


# ---------- Tokens and settings ----------

def test_tokens_are_estimated_from_words_and_marks():
    assert chunking.approx_tokens("Leave is 15 days.") == 5
    assert chunking.approx_tokens("internationalisation") == 3  # a long word counts more


@pytest.mark.parametrize("given, expected", [
    (("paragraph", 300, 50), ("paragraph", 300, 0)),       # paragraphs have no overlap
    (("fixed", 250, 40), ("fixed", 200, 40)),              # the nearest allowed size (the first of a tie)
    (("fixed", 100, 90), ("fixed", 100, 50)),              # overlap at most half the size
    (("sentence", "x", "y"), ("sentence", 200, 50)),       # nonsense -> the defaults
    (("bogus", 300, 0), ("paragraph", 300, 0)),
])
def test_settings_are_made_safe(given, expected):
    assert chunking.clean_settings(*given) == expected


# ---------- Every way of cutting ----------

@pytest.mark.parametrize("name", SAMPLE_NAMES)
@pytest.mark.parametrize("strategy", list(chunking.STRATEGIES))
def test_every_passage_is_a_span_of_the_full_text(name, strategy):
    text, starts = sample(name)
    size, overlap = chunking.DEFAULTS[strategy]
    pieces = chunking.chunk(text, starts, strategy, size, overlap)
    assert pieces
    for piece in pieces:
        assert text[piece.start:piece.end] == piece.text
        assert piece.text == piece.text.strip()
        assert 1 <= piece.page <= piece.page_end <= len(starts)


@pytest.mark.parametrize("strategy", ["paragraph", "sentence"])
def test_no_words_are_lost(strategy):
    """Together the passages cover every word of the document (headings and all)."""
    text, starts = sample("sinag-staff-handbook.pdf")
    pieces = chunking.chunk(text, starts, strategy, *chunking.DEFAULTS[strategy])
    covered = set()
    for piece in pieces:
        covered.update(range(piece.start, piece.end))
    missing = "".join(ch for i, ch in enumerate(text) if i not in covered and not ch.isspace())
    assert missing == ""


def test_paragraph_passages_follow_the_headings():
    text, starts = sample("sinag-staff-handbook.pdf")
    pieces = chunking.chunk(text, starts, "paragraph", 300)
    vacation = next(p for p in pieces if "15 days of vacation leave" in p.text)
    # A PDF has no heading levels to read, so every heading is a section of its own; the
    # document's title stays out of the path.
    assert vacation.heading == "Vacation Leave"
    # "## Leave" has no words of its own before "## Vacation Leave", so both start this passage.
    assert vacation.text.startswith("## Leave\n\n## Vacation Leave\n\nRegular employees earn 15 days")
    for piece in pieces:  # a heading only ever starts a passage (or several headings in a row do)
        blocks = piece.text.split("\n\n")
        words_at = next(i for i, block in enumerate(blocks) if not block.startswith("#"))
        assert not any(block.startswith("#") for block in blocks[words_at:])


def test_heading_paths_nest_by_level():
    text = ("# Handbook\n\n## Leave\n\nLeave rules for everyone at the company are below.\n\n"
            "### Vacation Leave\n\nRegular employees earn fifteen days a year.\n\n## Pay\n\nPay day is the 15th.")
    pieces = chunking.chunk(text, [0], "paragraph", 300)
    assert [p.heading for p in pieces] == ["Leave", "Leave > Vacation Leave", "Pay"]


def test_paragraph_passages_stay_under_the_size_unless_one_sentence_is_bigger():
    text, starts = long_section()
    pieces = chunking.chunk(text, starts, "paragraph", 100)
    assert len(pieces) > 3
    assert all(piece.tokens <= 100 + 20 for piece in pieces)  # sentences aren't cut, so a little over is fine
    assert pieces[-1].heading == "In the Van" and pieces[-1].text.startswith("## In the Van")
    assert all("## In the Van" not in piece.text for piece in pieces[:-1])


def test_sentence_passages_overlap_but_never_across_a_heading():
    text, starts = long_section()
    pieces = chunking.chunk(text, starts, "sentence", 100, 25)
    roof = [p for p in pieces if p.heading == "On the Roof"]
    assert len(roof) > 3
    for before, after in zip(roof, roof[1:]):
        assert after.start < before.end  # they share the last sentence(s)
        assert text[after.start:before.end].endswith(".")
    van = [p for p in pieces if p.heading == "In the Van"]
    assert len(van) == 1 and "Rule number" not in van[0].text


def test_fixed_windows_slide_with_overlap_and_ignore_headings():
    text, starts = long_section()
    pieces = chunking.chunk(text, starts, "fixed", 100, 25)
    assert all(piece.tokens <= 100 for piece in pieces)
    for before, after in zip(pieces, pieces[1:]):
        assert before.start < after.start < before.end  # moved on, but overlapping
    assert pieces[-1].end == len(text)


def test_a_passage_knows_the_pages_it_spans():
    page_one = "## Leave\n\n" + "Vacation leave is fifteen days a year for every regular employee. " * 3
    page_two = "It must be filed two weeks ahead in the Araw app."
    text = page_one.strip() + parsing.PAGE_JOIN + page_two
    pieces = chunking.chunk(text, [0, len(page_one.strip()) + 2], "paragraph", 300)
    assert len(pieces) == 1 and (pieces[0].page, pieces[0].page_end) == (1, 2)


def test_an_empty_document_has_no_passages():
    assert chunking.chunk("", [0]) == []
