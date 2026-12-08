"""The demo's sample library: four documents of Sinag Solar, a MADE-UP solar company.

Honest on purpose: every document here is labelled Sample on every page. But
they go through the REAL code: each file is read by parsing.parse_upload, just
like an upload, and saved with its original bytes, so "Open the PDF" and
"Download the original" work in the demo too. Then they are cut into passages and
embedded with the free practice embedder by the real indexing code, so the Search
Index and every document's Passages tab show real numbers from the start.

The files live in page_turner/samples/. The PDF and the Word file are made by
docs/make_samples.py; the two Markdown files are written by hand.

The sample CHATS go through the real pipeline too (answers.run: the follow-up
rewrite, the search, the citations), but their answers are WRITTEN here, not
Claude's: a scripted FakeClaude says each sentence and names the words it cites,
and the real code finds them in the passages the search returned. They cost
nothing, and each says "Sample answer" on the page.

The sample TEST SET has gold quotes copied from these documents, and its sample
RUNS are real runs (evals.execute) with the practice embedder, answers and judge.
"""
from datetime import timedelta
from pathlib import Path

from flask import current_app

from . import answers, documents, embeddings, evals, indexing, llm, parsing, sharing
from .models import Chat, ChatDocument, Collection, CollectionDocument, Document, Message, TestSet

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


# The Retrieval Lab's example question, and the demo's Lab index: (name, strategy, size, overlap).
LAB_QUESTION = "How long is the battery warranty?"
LAB_INDEX = ("Small windows", "fixed", 150, 25)


def fill_lab(s, me, moment):
    """A second index, cut in small fixed windows, to compare with the main one (practice: free)."""
    app = current_app._get_current_object()
    name, strategy, size, overlap = LAB_INDEX
    found = indexing.new_set(s, app, me, name, strategy, size, overlap, embeddings.PRACTICE_MODEL, sample=True)
    indexing.embed_waiting(s, app, found.id, commit=False)
    found.created_at = moment - timedelta(days=2)
    s.flush()


# The sample collections: (name, note, documents in it, made this many days ago).
COLLECTIONS = [
    ("HR and Policies", "For new staff: leave, pay and the rules", ["Sinag Solar Staff Handbook"], 6),
    ("Customer Support", "What customers ask, and how the battery works",
     ["SB-5 Home Battery User Manual", "Sinag Solar Customer FAQ"], 3),
]


def fill_collections(s, me, moment):
    titles = {document.title: document.id for document in s.query(Document).filter_by(user_id=me.id)}
    for name, note, members, days in COLLECTIONS:
        found = Collection(user_id=me.id, name=name, note=note, sample=True, created_at=moment - timedelta(days=days))
        s.add(found)
        s.flush()
        s.add_all(CollectionDocument(collection_id=found.id, document_id=titles[title]) for title in members)
    s.flush()


# The sample chats: (days ago, documents searched, [(question, answer, feedback)]). What is searched
# is None (all documents), a list of document titles (chosen), or a collection's name.
# An answer is a list of (sentence, the words it cites): the words must be in a passage the
# search finds, or the sentence stays uncited (tests/test_demo.py checks they are all found).
CHATS = [
    (5, None, [
        ("How many vacation days do I get?", [
            ("Regular employees earn 15 days of vacation leave a year, added at 1.25 days a month", "15 days of vacation leave"),
            (". If you are still on probation, you earn leave from your first day but can use it only after three months",
             "Probationary employees earn leave"),
            (".\n\nFile it in the Araw app at least two weeks before your first day away", "File vacation leave in the Araw app"),
            (".", None)], 1),
        ("Can I carry the unused ones over?", [
            ("Yes, up to 5 unused vacation days carry over into the next year", "carry over up to 5 unused"),
            (". You must use them by 31 March, or they are lost", "must be used by 31 March"),
            (". Days beyond those 5 are not paid out as cash, except when you leave the company", "not converted to cash"),
            (".", None)], None),
    ]),
    (3, "Customer Support", [
        ("What does a red light on the battery mean?", [
            ("A red light means a fault: the battery has stopped working", "Red | A fault"),
            (". The manual's Error Codes table says what each code means and what to do", "See Error Codes"),
            (".", None)], None),
        ("And amber?", [
            ("Amber is a warning, not a fault: check the Sinag Home app to see what it is about", "Amber | A warning"),
            (".", None)], None),
    ]),
    (1, None, [
        ("What is the dress code for the Christmas party?", [
            ("The documents don't say. They cover leave, pay, safety and conduct at work, but not a dress code "
             "or a Christmas party.", None)], None),
    ]),
]


SHARED_CHAT_DAYS = 5   # the vacation chat: shared with a read-only link


def fill_chats(s, me, moment):
    app = current_app._get_current_object()
    titles = {document.title: document.id for document in s.query(Document).filter_by(user_id=me.id)}
    shelf = {collection.name: collection.id for collection in s.query(Collection).filter_by(user_id=me.id)}
    for days, searched, turns in CHATS:
        when = moment - timedelta(days=days)
        scope = "collection" if isinstance(searched, str) else "chosen" if searched else "all"
        chat = Chat(user_id=me.id, title=answers.title_from(turns[0][0]), scope=scope,
                    collection_id=shelf[searched] if scope == "collection" else None,
                    sample=True, created_at=when, updated_at=when)
        s.add(chat)
        s.flush()
        for title in searched if scope == "chosen" else []:
            s.add(ChatDocument(chat_id=chat.id, document_id=titles[title]))
        s.flush()
        s.expire(chat, ["documents", "collection"])
        writer = llm.FakeClaude(answers=[[(sentence, words) for sentence, words in plan] for _, plan, _ in turns])
        for n, (question, _, feedback) in enumerate(turns):
            at = when + timedelta(minutes=2 * n)
            chat.messages.append(Message(role="user", text=question, created_at=at))
            answer = Message(role="assistant", status="waiting", created_at=at)
            chat.messages.append(answer)
            s.flush()
            for _ in answers.run(s, app, me, answer, client=writer, commit=False):
                pass
            answer.feedback, answer.sample, answer.took_ms = feedback, True, 0
        chat.updated_at = when + timedelta(minutes=2 * (len(turns) - 1))
        if days == SHARED_CHAT_DAYS:  # one sample chat has a read-only link, to show sharing
            sharing.share(chat)
            chat.shared_at = chat.updated_at + timedelta(hours=1)
    s.flush()


# The sample test set: (question, document title, gold quotes, what a right answer says).
# A document of None marks a question the documents can't answer.
HANDBOOK, MANUAL = "Sinag Solar Staff Handbook", "SB-5 Home Battery User Manual"
FAQ, NOTES = "Sinag Solar Customer FAQ", "Q3 2026 Planning Meeting Notes"
TEST_SET = "Sinag Solar Basics"
TEST_CASES = [
    ("How many vacation days do regular employees get?", HANDBOOK,
     ["Regular employees earn 15 days of vacation leave a year"], "15 days a year."),
    ("Can unused vacation days be carried over to next year?", HANDBOOK,
     ["You may carry over up to 5 unused vacation days into the next year.",
      "Carried-over days must be used by 31 March or they are lost."],
     "Yes, up to 5 days, used by 31 March."),
    ("When do I need a medical certificate for sick leave?", HANDBOOK,
     ["For sick leave of more than two days in a row, upload a medical certificate"],
     "For more than two sick days in a row."),
    ("How much is the meal allowance on field trips?", HANDBOOK,
     ["Meals on field trips are covered up to PHP 500 a day."], "Up to PHP 500 a day."),
    ("What should installers do when there is lightning?", HANDBOOK,
     ["Stop all roof and electrical work when lightning is near."], "Stop all roof and electrical work."),
    ("What does a red light on the battery mean?", MANUAL,
     ["Red | A fault: the battery has stopped."], "A fault: the battery has stopped."),
    ("What does error E03 mean?", MANUAL,
     ["E03 | Communication lost with the inverter"], "Communication with the inverter was lost."),
    ("How long is the SB-5 battery warranty?", MANUAL,
     ["The SB-5 has a 10-year warranty or 6,000 cycles, whichever comes first."],
     "10 years or 6,000 cycles, whichever comes first."),
    ("How long does net metering approval take?", FAQ,
     ["Approval usually takes 30 to 60 days."], "Usually 30 to 60 days."),
    ("When will the Cebu warehouse open?", NOTES,
     ["We will open a small warehouse in Cebu by October"], "By October."),
    ("What is the dress code for the Christmas party?", None, [], ""),
    ("How many parking slots does the Manila office have?", None, [], ""),
]
# A question "written" from a passage, waiting to be checked: it shows how review works.
DRAFT_CASE = ("How should I clean my solar panels in the dry season?", FAQ,
              ["In the dry months, rinse them with plain water early in the morning or late in the afternoon, "
               "when the panels are cool."],
              "Rinse them with plain water early or late in the day, when they are cool.")
# The sample runs: (kind, mode, k, made this many hours ago). Compare opens on the two newest:
# words search, then hybrid, so it shows what searching by meaning too adds.
TEST_RUNS = [("answer", "hybrid", 5, 30), ("retrieval", "keyword", 5, 26), ("retrieval", "hybrid", 5, 20)]


def fill_evals(s, me, moment):
    """The sample test set and three real runs of it (practice embedder, answers and judge: free)."""
    app = current_app._get_current_object()
    titles = {document.title: document.id for document in s.query(Document).filter_by(user_id=me.id)}
    test_set = TestSet(user_id=me.id, name=TEST_SET, sample=True, created_at=moment - timedelta(days=2))
    s.add(test_set)
    s.flush()
    for question, title, quotes, expected in TEST_CASES:
        evals.add_case(s, me, test_set, question, "\n".join(quotes), expected, title is None,
                       titles[title] if title else None)
    question, title, quotes, expected = DRAFT_CASE
    evals.add_case(s, me, test_set, question, "\n".join(quotes), expected, False, titles[title],
                   source="generated", status="draft")
    main = indexing.main_set(s, app, me)
    writer = llm.FakeClaude()
    for kind, mode, k, hours in TEST_RUNS:
        run = evals.new_run(s, app, me, test_set, kind, main, mode, k, False, sample=True,
                            moment=moment - timedelta(hours=hours))
        run.practice, run.model = True, ""
        evals.execute(s, app, run.id, client=writer, commit=False)
        run.finished_at = run.updated_at = run.created_at
        for result in run.results:
            result.took_ms = 0
    s.flush()
