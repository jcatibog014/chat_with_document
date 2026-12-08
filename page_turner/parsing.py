"""Reading documents: a file becomes PAGES of clean text, made of blocks.

Everything later (chunking, citations, the source viewer) points at places in this
text by CHARACTER OFFSETS, so this step decides what the text is, once, and it never
changes after it is saved.

1. **Read the file**: a PDF (pypdf, one string per page), a Word file (python-docx;
   headings, lists and tables in order; a page break starts a new page), a Markdown or
   text file, or pasted text.
2. **Clean it**: ligatures and odd spaces become plain letters, control characters go,
   and in a PDF the lines that repeat at the top or bottom of most pages ("Staff
   Handbook", "Page 3 of 8") are dropped.
3. **Make blocks**: a block is a heading, a list item or a paragraph, separated by one
   blank line. The text keeps a little Markdown so the next steps can see the shape:
   "## Leave" is a heading, "- Bring your ID" a list item. A PDF has no shape to read,
   so lines it wrapped are joined into paragraphs again, and short title-like lines
   become headings.

The result is Parsed(kind, pages). A document's FULL TEXT is its pages joined by a
blank line (PAGE_JOIN); each page knows where it starts in it.
"""
import io
import re
import statistics
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass

MAX_BYTES = 5 * 1000 * 1000
MAX_CHARS = 300_000
MAX_PAGES = 300
MAX_UNZIPPED = 60 * 1000 * 1000  # a Word file's parts, unpacked
MIN_WORDS = 20
KINDS = {"pdf": "PDF file", "docx": "Word file", "md": "Markdown file", "txt": "Text file", "paste": "Pasted text"}
CONTENT_TYPES = {"pdf": "application/pdf", "md": "text/markdown; charset=utf-8", "txt": "text/plain; charset=utf-8",
                 "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
PAGE_JOIN = "\n\n"


class ParseProblem(Exception):
    """Why a document can't be read, in plain words for the form."""


@dataclass
class Parsed:
    kind: str
    pages: list  # one string per page, blocks separated by one blank line

    @property
    def text(self):
        return PAGE_JOIN.join(self.pages)

    @property
    def word_count(self):
        return sum(len(page.split()) for page in self.pages)

    def page_starts(self):
        """Where each page starts in the full text."""
        starts, at = [], 0
        for page in self.pages:
            starts.append(at)
            at += len(page) + len(PAGE_JOIN)
        return starts


@dataclass
class Block:
    kind: str     # heading, item or para
    text: str     # what people read (no "#" or "-" in front)
    start: int    # where the block starts in the full text (its "#" or "-" included)
    end: int
    level: int = 0  # a heading's level: 1 for "#", 2 for "##"


# ---------- 1. Reading the file ----------

def kind_of(filename):
    """'pdf', 'docx', 'md' or 'txt' from a file's name, or None if we can't read that kind."""
    ending = (filename or "").lower().rsplit(".", 1)[-1]
    return {"pdf": "pdf", "docx": "docx", "md": "md", "markdown": "md", "txt": "txt", "text": "txt"}.get(ending)


def parse_upload(filename, data):
    """An uploaded file -> Parsed, or ParseProblem with the reason."""
    if not data:
        raise ParseProblem("That file is empty.")
    if len(data) > MAX_BYTES:
        raise ParseProblem("That file is too big. A file can be at most 5 MB.")
    kind = kind_of(filename)
    if kind == "pdf":
        pages = pdf_pages(read_pdf(data))
    elif kind == "docx":
        pages = read_docx(data)
    elif kind in ("md", "txt"):
        pages = text_pages(decode_text(data), markdown=kind == "md")
    elif (filename or "").lower().endswith(".doc"):
        raise ParseProblem("Old Word files (.doc) can't be read. Save it as .docx or PDF, or paste the text.")
    else:
        raise ParseProblem("Page Turner reads PDF, Word (.docx), Markdown (.md) and text (.txt) files. You can also paste text.")
    return check(Parsed(kind, pages))


def parse_text(text, markdown=True):
    """Pasted text (Markdown headings and lists are understood) -> Parsed."""
    return check(Parsed("paste", text_pages(text or "", markdown=markdown)))


def check(parsed):
    if parsed.kind != "pdf":  # a PDF keeps a blank page, so page 7 here is still page 7 of the PDF
        parsed.pages = [page for page in parsed.pages if page.strip()] or [""]
    if parsed.word_count < MIN_WORDS:
        raise ParseProblem(f"There is too little text to ask about (at least {MIN_WORDS} words, please).")
    if len(parsed.text) > MAX_CHARS:
        raise ParseProblem(f"That document is too long ({len(parsed.text):,} characters). "
                           f"A document can be at most {MAX_CHARS:,} characters; split it into parts.")
    if len(parsed.pages) > MAX_PAGES:
        raise ParseProblem(f"That document has too many pages. A document can have at most {MAX_PAGES}.")
    return parsed


def read_pdf(data):
    """The raw text of each page."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ParseProblem("That PDF has a password. Save a copy without one, or paste the text.")
        pages = [pdf_page_text(page) for page in reader.pages]
    except ParseProblem:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as error:
        raise ParseProblem("That PDF couldn't be read. It may be damaged; try saving it again, or paste the text.") from error
    if sum(len(page.split()) for page in pages) < 5:
        # A scan is a picture of a page: it has no text to read.
        raise ParseProblem("This PDF is a picture of the pages (a scan), so it has no text to read. "
                           "Upload the Word file, or paste the text.")
    return pages


def pdf_page_text(page):
    """A page's text. Layout mode keeps a blank line between paragraphs, so paragraphs stay apart.
    But it also sets columns side by side on one line, so a page in columns is read the plain way.

    Some PDFs draw every word on its own (Google Docs makes them so), and the plain way then puts each
    word on a line of its own. For those the layout lines are kept even when they look like columns:
    they are usually a form or a table, a label and its answer on one line."""
    try:
        layout = page.extract_text(extraction_mode="layout") or ""
    except Exception:  # layout mode is newer and pickier about odd fonts; the plain way still works
        layout = ""
    if layout.strip() and not in_columns(layout):
        return layout
    plain = page.extract_text() or ""
    if word_per_line(plain):
        return layout if layout.strip() else " ".join(plain.split())
    return plain


def word_per_line(text):
    """True when most lines hold one word: text that lost its lines, not a list of single words."""
    lines = [line for line in text.splitlines() if line.strip()]
    return len(lines) >= 8 and sum(1 for line in lines if len(line.split()) == 1) >= len(lines) * 0.6


def in_columns(text):
    """True when many lines have a wide gap in the middle: two columns side by side. (Justified
    text spreads words by two or three spaces at most.)"""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    gapped = sum(1 for line in lines if re.search(r"\S {5,}\S", line))
    return len(lines) >= 6 and gapped >= len(lines) / 3


def read_docx(data):
    """A Word file's pages: headings ("Heading 2" -> "## "), list paragraphs ("- "), tables
    (a row becomes "cell | cell"), in reading order. A page break starts a new page."""
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        # A .docx is a zip. A small one can unpack to gigabytes (a "zip bomb"): look before opening it.
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            if sum(item.file_size for item in package.infolist()) > MAX_UNZIPPED:
                raise ParseProblem("That Word file is too big inside. Save it as PDF, or paste the text.")
        document = Document(io.BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, ValueError, KeyError) as error:
        raise ParseProblem("That Word file couldn't be read. Save it again as .docx, or paste the text.") from error
    pages, blocks = [], []

    def new_page():
        pages.append(PAGE_JOIN.join(blocks))
        blocks.clear()

    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            xml = child.xml
            if "w:pageBreakBefore" in xml and blocks:
                new_page()
            text = one_line(clean_text(paragraph.text))
            if text:
                blocks.append(docx_block(paragraph, text))
            if 'w:type="page"' in xml and blocks:
                new_page()
        elif tag == "tbl":
            for row in Table(child, document).rows:
                cells, seen = [], set()
                for cell in row.cells:
                    if id(cell._tc) in seen:  # a merged cell appears once per column it covers
                        continue
                    seen.add(id(cell._tc))
                    cells.append(one_line(clean_text(cell.text)))
                if any(cells):
                    blocks.append(" | ".join(cells))
    new_page()
    return pages


def docx_block(paragraph, text):
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    level = re.fullmatch(r"Heading (\d)", style)
    if style == "Title":
        return "# " + text
    if level:
        return "#" * min(int(level.group(1)) + 1, 4) + " " + text  # Title is "#", Heading 1 is "##"
    if style.startswith("List") or paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None:
        return "- " + text
    return text


def decode_text(data):
    if b"\x00" in data:
        raise ParseProblem("That file isn't plain text. Upload a PDF or Word file, or paste the text.")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# ---------- 2. Cleaning ----------

PAGE_MARK = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$", re.I)
SENTENCE_END = (".", "!", "?", ":", ";", '"', "”", ")")
BULLET = re.compile(r"^\s*(?:[•●▪■◦‣∙·○◆►▶➢✓✔*+–—-]|\d{1,2}[.)])\s+")


def clean_text(text):
    """Letters people would type: ligatures (ﬁ) split, odd spaces made plain, control characters gone."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("­", "")  # a soft hyphen is invisible
    text = re.sub(r"[​-‍﻿]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[^\S\n\f]+", " ", text)  # every kind of space -> one plain space (a form feed is a page break)
    return "".join(ch for ch in text if ch in "\n\f" or unicodedata.category(ch)[0] != "C")


def one_line(text):
    return " ".join(text.split())


def page_furniture(pages):
    """Lines that repeat at the top or bottom of most pages (a header, 'Page 2 of 3')."""
    if len(pages) < 2:
        return set()
    edges = Counter()
    for page in pages:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        for line in set(lines[:2] + lines[-2:]):
            edges[re.sub(r"\d+", "#", line.lower())] += 1
    return {line for line, times in edges.items() if times >= max(2, len(pages) // 2 + 1)}


def looks_like_heading(line):
    """A short line that reads like a title: "Leave and Holidays", "3. Warranty", "SAFETY"."""
    words = line.split()
    if not 1 <= len(words) <= 9 or len(line) > 70 or line.endswith((".", ",", ";", ":", "?", "!")):
        return False
    if BULLET.match(line) and not re.match(r"^\d{1,2}[.)]\s+[A-Z]", line):
        return False
    letters = [word for word in words if word[:1].isalpha()]
    if not letters:
        return False
    small_words = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with", "your"}
    capitalised = sum(1 for word in letters if word[:1].isupper() or word.lower() in small_words)
    return letters[0][:1].isupper() and capitalised == len(letters)


# ---------- 3. Blocks ----------

def pdf_pages(raw_pages):
    """A PDF's raw page texts -> clean pages of blocks. A blank line always ends a paragraph."""
    furniture = page_furniture(raw_pages)
    pages = []
    for raw in raw_pages:
        groups, lines = [], []
        for line in clean_text(raw).splitlines():
            line = line.strip()
            if not line:
                if lines:
                    groups.append(lines)
                    lines = []
            elif not PAGE_MARK.match(line) and re.sub(r"\d+", "#", line.lower()) not in furniture:
                lines.append(line)
        if lines:
            groups.append(lines)
        every_line = [line for group in groups for line in group]
        full = statistics.median(len(line) for line in every_line) if every_line else 0
        # When most lines look like headings, the page is a form or a list ("Author  Ana Cruz",
        # "College  College of Engineering"), not sections: only its opening line may be a heading.
        mostly = len(every_line) >= 4 and sum(map(looks_like_heading, every_line)) > len(every_line) / 2
        page_blocks = []
        for n, group in enumerate(groups):
            if mostly and n == 0 and looks_like_heading(group[0]):
                page_blocks.append("## " + group[0])
                group = group[1:]
            page_blocks += pdf_blocks(group, full, headings=not mostly)
        pages.append(PAGE_JOIN.join(page_blocks))
    # A heading that opens the document is its title.
    for n, page in enumerate(pages):
        if page.strip():
            if page.startswith("## "):
                pages[n] = page[1:]
            break
    return pages


def pdf_blocks(lines, full=None, headings=True):
    """Join what a PDF wrapped. A line ends its paragraph when it is clearly shorter than a full
    line (`full` characters) and ends a sentence; a heading or a bullet always stands alone.
    With `headings` off, no line is taken for a heading."""
    if not lines:
        return []
    if full is None:
        full = statistics.median(len(line) for line in lines)
    blocks, current, last = [], "", ""
    for line in lines:
        # After a full line that doesn't end a sentence, a short capitalised line is the rest of it
        # ("...Purchase Intention in Topical Cosmetic" / "Products"), not a heading.
        wrapped = bool(current) and len(last) >= full * 0.8 and not current.endswith(SENTENCE_END)
        last = line
        if headings and looks_like_heading(line) and not current.endswith(("-", ",")) and not wrapped:
            if current:
                blocks.append(current)
            blocks.append("## " + line)
            current = ""
            continue
        if BULLET.match(line):
            if current:
                blocks.append(current)
            current = "- " + BULLET.sub("", line)
        elif current and current[-1] == "-" and line[:1].islower():
            current = current[:-1] + line  # "pipe-" + "lines" -> "pipelines"
        elif current:
            current = f"{current} {line}"
        else:
            current = line
        # A short line ends a paragraph that ends a sentence, and ends a list item in any case
        # ("• Bring your ID" has no full stop).
        if len(line) < full * 0.8 and (current.endswith(SENTENCE_END) or current.startswith("- ")):
            blocks.append(current)
            current = ""
    if current:
        blocks.append(current)
    return blocks


def text_pages(text, markdown=True):
    """Text or Markdown -> pages. A form feed (\\f) starts a new page. Lines inside a paragraph are
    joined (text files are often wrapped by hand); headings and list items stay on their own."""
    pages = []
    for page in clean_text(text).split("\f"):
        blocks = []
        for chunk in re.split(r"\n\s*\n", page):
            blocks.extend(text_blocks(chunk.splitlines(), markdown))
        pages.append(PAGE_JOIN.join(blocks))
    return pages


def text_blocks(lines, markdown):
    blocks, current = [], ""
    for line in lines:
        line = line.strip()
        if not line or (markdown and re.fullmatch(r"[-*_=]{3,}", line)):
            continue
        heading = re.match(r"^(#{1,4})\s+(.+?)\s*#*$", line) if markdown else None
        if heading:
            blocks.extend([current] if current else [])
            blocks.append(f"{heading.group(1)} {plain_markdown(heading.group(2))}")
            current = ""
        elif BULLET.match(line):
            blocks.extend([current] if current else [])
            current = "- " + (plain_markdown(BULLET.sub("", line)) if markdown else BULLET.sub("", line))
        else:
            line = plain_markdown(line) if markdown else line
            current = f"{current} {line}" if current else line
    if current:
        blocks.append(current)
    return blocks


def plain_markdown(text):
    """The words of a Markdown line: **bold**, _italic_, `code` and [links](...) lose their marks."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])([*_])(?!\s)(.+?)(?<!\s)\1(?![\w*])", r"\2", text)
    return text.replace("`", "")


def blocks(text, offset=0):
    """The blocks of a page's text, each with where it starts and ends in the FULL text
    (offset = where the page starts). The document page and the source viewer draw these."""
    out, at = [], 0
    for part in text.split(PAGE_JOIN):
        start, end = offset + at, offset + at + len(part)
        at += len(part) + len(PAGE_JOIN)
        if not part.strip():
            continue
        heading = re.match(r"^(#{1,4}) (.*)$", part)
        if heading:
            out.append(Block("heading", heading.group(2), start, end, len(heading.group(1))))
        elif part.startswith("- "):
            out.append(Block("item", part[2:], start, end))
        else:
            out.append(Block("para", part, start, end))
    return out


def guess_title(parsed, filename=None):
    """The first heading, else the file's name, else the first words."""
    for page in parsed.pages[:2]:
        for block in blocks(page):
            if block.kind == "heading" and 2 <= len(block.text) <= 120:
                return block.text
    if filename:
        stem = re.sub(r"[_-]+", " ", filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].rsplit(".", 1)[0]).strip()
        if stem:
            return stem[:1].upper() + stem[1:]
    words = parsed.text.split()[:8]
    return " ".join(words) + ("..." if len(parsed.text.split()) > 8 else "")
