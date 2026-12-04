"""The demo's sample library: four documents of Sinag Solar, a MADE-UP solar company.

Honest on purpose: every document here is labelled Sample on every page. But
they go through the REAL code: each file is read by parsing.parse_upload, just
like an upload, and saved with its original bytes, so "Open the PDF" and
"Download the original" work in the demo too. Then they are cut into passages and
embedded with the free practice embedder by the real indexing code, so the Search
Index and every document's Passages tab show real numbers from the start.

The files live in footnote/samples/. The PDF and the Word file are made by
docs/make_samples.py; the two Markdown files are written by hand.
"""
from datetime import timedelta
from pathlib import Path

from flask import current_app

from . import documents, indexing, parsing

SAMPLES = Path(__file__).resolve().parent / "samples"

# (file, title, added this many days ago). The newest comes first in the library.
LIBRARY = [
    ("sinag-staff-handbook.pdf", "Sinag Solar Staff Handbook", 6),
    ("sb5-home-battery-manual.docx", "SB-5 Home Battery User Manual", 5),
    ("customer-faq.md", "Sinag Solar Customer FAQ", 3),
    ("q3-planning-notes.md", "Q3 2026 Planning Meeting Notes", 1),
]

# Example searches on Find Passages. Each is answered by one of the samples above.
SEARCHES = [
    "How many vacation days do I get?",
    "What does a red light on the battery mean?",
    "When is the Cebu warehouse opening?",
    "Can I sell extra power back to the grid?",
]


def sample_file(name):
    return (SAMPLES / name).read_bytes()


def fill(s, me, moment):
    app = current_app._get_current_object()
    index = indexing.main_set(s, app, me)  # the practice embedder: a demo starts free
    index.sample = True
    for name, title, days in LIBRARY:
        data = sample_file(name)
        parsed = parsing.parse_upload(name, data)
        document = documents.save(s, me, parsed, title=title, source_name=name, data=data, sample=True)
        document.created_at = document.updated_at = moment - timedelta(days=days)
        indexing.add_document(s, app, me, document)
    # Embed now, in this same transaction (the demo user isn't saved yet).
    indexing.embed_waiting(s, app, index.id, commit=False)
    index.created_at = moment - timedelta(days=6)
    s.flush()
