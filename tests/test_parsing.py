"""Reading documents (parsing.py): every kind of file becomes pages of clean blocks, and every
block knows exactly where it sits in the document's full text."""
import io
import zipfile
from pathlib import Path

import pytest

from page_turner import parsing
from page_turner.parsing import PAGE_JOIN, ParseProblem

SAMPLES = Path(__file__).resolve().parent.parent / "page_turner" / "samples"
FILLER = ("Every regular employee earns fifteen days of vacation leave a year, added a little each month, "
          "and may carry five of them over.")


def sample(name):
    return (SAMPLES / name).read_bytes()


def make_docx(build):
    from docx import Document
    document = Document()
    build(document)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


# ---------- PDF ----------

def test_the_handbook_pdf_reads_as_pages_of_paragraphs():
    parsed = parsing.parse_upload("sinag-staff-handbook.pdf", sample("sinag-staff-handbook.pdf"))
    assert parsed.kind == "pdf" and len(parsed.pages) == 4
    assert parsing.guess_title(parsed, "sinag-staff-handbook.pdf") == "Sinag Solar Staff Handbook"
    first = parsed.pages[0]
    # The heading that opens the document is its title; the next ones are sections.
    assert first.startswith("# Sinag Solar Staff Handbook\n\n## Welcome to Sinag Solar\n\n")
    # The header and the "Page 1 of 4" footer are on every page: they are dropped.
    assert "Page 1 of" not in parsed.text and "Sinag Solar · Staff Handbook" not in parsed.text
    # Wrapped lines are joined again, and each paragraph is its own block, even when its
    # last line is as long as a full line.
    assert ("Today we are a team of 140 across three offices: Manila (head office), Batangas and Iloilo."
            + PAGE_JOIN + "This handbook explains how we work together") in first
    assert "## Working Hours" in first and "## Remote Work" in first


def test_a_pdf_with_no_text_is_a_scan(monkeypatch):
    monkeypatch.setattr(parsing, "pdf_page_text", lambda page: "")
    with pytest.raises(ParseProblem, match="scan"):
        parsing.parse_upload("scan.pdf", sample("sinag-staff-handbook.pdf"))


def test_a_broken_pdf_is_a_clear_problem():
    with pytest.raises(ParseProblem, match="couldn't be read"):
        parsing.parse_upload("broken.pdf", b"%PDF-1.7 this is not really a PDF")


def test_two_columns_side_by_side_are_noticed():
    columns = "\n".join(f"Left column words here {n}          Right column words here {n}" for n in range(8))
    justified = "\n".join("Words  spread  out  by  justified  text  but  not  far" for _ in range(8))
    assert parsing.in_columns(columns)
    assert not parsing.in_columns(justified)


def test_pdf_blocks_join_wrapped_lines_and_keep_headings_and_bullets():
    lines = ["Leave and Holidays",
             "Regular employees earn fifteen days of vacation leave a year, added at",
             "one and a quarter days per month.",
             "• Bring your ID on the first day",
             "Overtime must be approved by your team lead before you work it, and pipe-",
             "lines are not a word here."]
    # A full line here is about 72 characters (pdf_pages measures it over the whole page).
    assert parsing.pdf_blocks(lines, full=72) == [
        "## Leave and Holidays",
        "Regular employees earn fifteen days of vacation leave a year, added at one and a quarter days per month.",
        "- Bring your ID on the first day",
        "Overtime must be approved by your team lead before you work it, and pipelines are not a word here.",
    ]


def test_page_furniture_is_lines_repeated_at_the_edges():
    pages = [f"Staff Handbook\nText of page {n} goes here.\nMore text.\nPage {n} of 3" for n in (1, 2, 3)]
    furniture = parsing.page_furniture(pages)
    assert "staff handbook" in furniture and "page # of #" in furniture
    assert "more text." in furniture  # it repeats too: a real document rarely does that
    assert parsing.page_furniture(pages[:1]) == set()


def test_a_blank_pdf_page_keeps_the_page_numbers():
    parsed = parsing.check(parsing.Parsed("pdf", ["", FILLER, FILLER]))
    assert len(parsed.pages) == 3 and parsed.pages[0] == ""


# ---------- Word ----------

def test_a_word_file_keeps_headings_lists_tables_and_page_breaks():
    from docx.enum.text import WD_BREAK

    def build(document):
        document.add_paragraph("Battery Manual", style="Title")
        document.add_paragraph("Installation", style="Heading 1")
        document.add_paragraph(FILLER)
        document.add_paragraph("Check that the inverter is off.", style="List Bullet")
        document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        document.add_paragraph("Error Codes", style="Heading 1")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = "Code", "Meaning"
        table.cell(1, 0).text, table.cell(1, 1).text = "E01", "Battery too hot"

    parsed = parsing.parse_upload("manual.docx", make_docx(build))
    assert parsed.kind == "docx"
    assert parsed.pages == [
        f"# Battery Manual\n\n## Installation\n\n{FILLER}\n\n- Check that the inverter is off.",
        "## Error Codes\n\nCode | Meaning\n\nE01 | Battery too hot",
    ]
    assert parsing.guess_title(parsed) == "Battery Manual"


def test_the_sample_manual_has_four_pages():
    parsed = parsing.parse_upload("sb5-home-battery-manual.docx", sample("sb5-home-battery-manual.docx"))
    assert len(parsed.pages) == 4
    assert "E05 | Insulation fault | Do not touch the battery; switch off and call Sinag support" in parsed.text


def test_old_and_broken_word_files_are_clear_problems():
    with pytest.raises(ParseProblem, match=r"\.doc\)"):
        parsing.parse_upload("old.doc", b"anything")
    with pytest.raises(ParseProblem, match="Word file couldn't be read"):
        parsing.parse_upload("broken.docx", b"PK not a real zip")


# ---------- Markdown, text and pasted text ----------

def test_markdown_keeps_its_shape_and_loses_its_marks():
    source = f"# Notes\n\n**Date:** 8 June\n\n## Decisions\n\n- Open a **warehouse** in [Cebu](http://x)\n* Hire two crews\n\n{FILLER}\n"
    parsed = parsing.parse_upload("notes.md", source.encode())
    assert parsed.pages == [f"# Notes\n\nDate: 8 June\n\n## Decisions\n\n- Open a warehouse in Cebu\n\n- Hire two crews\n\n{FILLER}"]


def test_a_text_file_joins_wrapped_lines_and_a_form_feed_starts_a_page():
    source = "First paragraph that was\nwrapped by hand at a short width.\n\n" + FILLER + "\fPage two starts here. " + FILLER
    parsed = parsing.parse_upload("notes.txt", source.encode("utf-8"))
    assert parsed.pages == [f"First paragraph that was wrapped by hand at a short width.\n\n{FILLER}",
                            f"Page two starts here. {FILLER}"]


def test_a_text_file_in_windows_encoding_still_reads():
    parsed = parsing.parse_upload("notes.txt", ("Café notes. " + FILLER).encode("cp1252"))
    assert parsed.text.startswith("Café notes.")


def test_odd_letters_are_cleaned():
    assert parsing.clean_text("ﬁle name​ with\x07 bell") == "file name with bell"


def test_pasted_text_is_kind_paste():
    parsed = parsing.parse_text("## Leave\n\n" + FILLER)
    assert parsed.kind == "paste" and parsed.pages == ["## Leave\n\n" + FILLER]


@pytest.mark.parametrize("filename, data, problem", [
    ("empty.txt", b"", "empty"),
    ("short.txt", b"Too short to ask about.", "too little text"),
    ("photo.png", b"\x89PNG not text", "reads PDF, Word"),
    ("binary.txt", b"abc\x00def " * 20, "isn't plain text"),
    ("huge.txt", b"word " * 1_000_001, "at most 5 MB"),
    ("long.txt", (FILLER + "\n\n").encode() * 3500, "too long"),
])
def test_problems_are_explained(filename, data, problem):
    with pytest.raises(ParseProblem, match=problem):
        parsing.parse_upload(filename, data)


# ---------- Blocks and offsets ----------

@pytest.mark.parametrize("name", ["sinag-staff-handbook.pdf", "sb5-home-battery-manual.docx",
                                  "q3-planning-notes.md", "customer-faq.md"])
def test_block_offsets_point_into_the_full_text(name):
    """What later stages rely on: text[block.start:block.end] is exactly the block."""
    parsed = parsing.parse_upload(name, sample(name))
    full = parsed.text
    for page, start in zip(parsed.pages, parsed.page_starts()):
        assert full[start:start + len(page)] == page
        for block in parsing.blocks(page, start):
            raw = full[block.start:block.end]
            assert raw.endswith(block.text)
            assert raw == {"heading": "#" * block.level + " ", "item": "- ", "para": ""}[block.kind] + block.text


def test_block_kinds():
    found = parsing.blocks("# Title\n\n### Small\n\n- An item\n\nA paragraph.", offset=100)
    assert [(b.kind, b.text, b.level, b.start) for b in found] == [
        ("heading", "Title", 1, 100), ("heading", "Small", 3, 109), ("item", "An item", 0, 120), ("para", "A paragraph.", 0, 131)]


def test_a_title_comes_from_the_file_name_when_there_is_no_heading():
    parsed = parsing.parse_text(FILLER)
    assert parsing.guess_title(parsed, "leave_policy-2026.txt") == "Leave policy 2026"
    assert parsing.guess_title(parsed) == "Every regular employee earns fifteen days of vacation..."


def test_a_word_file_that_unpacks_too_big_is_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("word/document.xml", b"\0" * (parsing.MAX_UNZIPPED + 1))
    assert len(out.getvalue()) < parsing.MAX_BYTES  # small on the outside
    with pytest.raises(ParseProblem, match="too big inside"):
        parsing.parse_upload("bomb.docx", out.getvalue())
