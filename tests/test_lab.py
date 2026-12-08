"""The Retrieval Lab (lab.py, views/lab.py): one question searched up to three ways side by side,
and other indexes to compare with the main one."""
from types import SimpleNamespace

from page_turner import db, lab
from page_turner.models import Chunk, ChunkSet

from .conftest import browser, make_user, post, text, words
from .test_chats import library  # noqa: F401 (a fixture)


def place(document_id, start, end):
    return document_id, start, end


def test_the_same_place_means_the_same_document_and_half_the_shorter():
    assert lab.same_place(place(1, 0, 100), place(1, 50, 150))         # 50 of 100
    assert not lab.same_place(place(1, 0, 100), place(1, 60, 160))     # 40 of 100
    assert lab.same_place(place(1, 0, 400), place(1, 100, 150))        # all of the short one
    assert not lab.same_place(place(1, 0, 100), place(2, 0, 100))      # another document
    assert not lab.same_place(place(1, 0, 100), place(1, 100, 200))    # touching is not overlapping


def column_with(letter, *places):
    hits = [SimpleNamespace(rank=n, chunk=SimpleNamespace(document_id=d, start_char=a, end_char=b))
            for n, (d, a, b) in enumerate(places, start=1)]
    return lab.Column(letter, None, result=SimpleNamespace(hits=hits))


def test_agreement_counts_the_passages_both_columns_found():
    a = column_with("A", (1, 0, 100), (1, 200, 300), (2, 0, 50))
    b = column_with("B", (1, 10, 110), (2, 0, 50))
    for column in (a, b):
        for hit in column.result.hits:
            column.also[hit.rank] = [o.letter for o in (a, b) if o is not column
                                     and any(lab.same_place(lab.place_of(hit), lab.place_of(x)) for x in o.result.hits)]
    assert a.also == {1: ["B"], 2: [], 3: ["B"]}
    assert lab.agreement([a, b]) == [("A", "B", 2, 3)]


def test_compare_searches_each_column_its_own_way(app, library):
    client, _ = library
    response = client.get("/lab/compare", query_string={
        "q": "red light fault", "a_mode": "vector", "a_k": "3", "b_mode": "keyword", "b_k": "5", "c_set": "off"})
    assert response.status_code == 200
    page = words(response)
    assert "Meaning · top 3" in page and "Words · top 5" in page
    assert "A and B share" in page and "Battery Guide" in page
    assert 'aria-label="Column C"' not in text(response)


def test_building_a_lab_index_cuts_and_embeds_every_document(app, library):
    client, user_id = library
    response = post(client, "/lab/indexes", {"name": "Small windows", "strategy": "fixed", "size": "100",
                                             "overlap": "25", "model": "practice-256"})
    assert response.status_code == 302
    with app.app_context():
        s = db.session()
        found = s.query(ChunkSet).filter_by(user_id=user_id, is_main=False).one()
        chunks = s.query(Chunk).filter_by(chunk_set_id=found.id).all()
        assert found.name == "Small windows" and found.strategy == "fixed" and found.size == 100
        assert chunks and all(chunk.embedding is not None for chunk in chunks)
        lab_id = found.id
    page = words(client.get("/lab/indexes"))
    assert "Small windows" in page and "Fixed windows, 100 tokens, 25 overlap" in page and "Ready:" in page
    compared = words(client.get("/lab/compare", query_string={"q": "red light", "c_set": str(lab_id)}))
    assert "Small windows" in compared and ("Also in" in compared or "Only C" in compared)
    # A new document goes into the Lab index too.
    post(client, "/documents/new", {"action": "paste", "title": "Notes",
                                    "text": "# Notes\n\n" + "The new office opens in March in Cebu City, near the port. " * 4})
    with app.app_context():
        assert db.session().query(Chunk).filter_by(chunk_set_id=lab_id).count() > len(chunks)


def test_lab_indexes_are_limited_and_the_main_one_stays(app, library):
    client, user_id = library
    for n in range(lab.LAB_INDEXES):
        post(client, "/lab/indexes", {"name": f"Index {n}", "strategy": "sentence", "size": "150", "overlap": "0",
                                      "model": "practice-256"})
    response = post(client, "/lab/indexes", {"name": "One more", "strategy": "fixed", "size": "100",
                                             "model": "practice-256"}, follow_redirects=True)
    assert "You can keep 3 Lab indexes" in text(response)
    with app.app_context():
        s = db.session()
        main = s.query(ChunkSet).filter_by(user_id=user_id, is_main=True).one().id
        other = s.query(ChunkSet).filter_by(user_id=user_id, is_main=False).first().id
    response = post(client, f"/lab/indexes/{main}/delete", follow_redirects=True)
    assert "The main index can't be deleted" in text(response)
    post(client, f"/lab/indexes/{other}/delete")
    with app.app_context():
        assert db.session().query(ChunkSet).filter_by(user_id=user_id).count() == lab.LAB_INDEXES


def test_lab_indexes_are_private(app, library):
    client, user_id = library
    post(client, "/lab/indexes", {"name": "Mine", "strategy": "fixed", "size": "100", "model": "practice-256"})
    with app.app_context():
        mine = db.session().query(ChunkSet).filter_by(user_id=user_id, is_main=False).one().id
    other = browser(app, make_user(app, "other", "Other Person"))
    assert post(other, f"/lab/indexes/{mine}/delete").status_code == 404
    # Another person's index id in the address falls back to their own main index.
    page = text(other.get("/lab/compare", query_string={"q": "red light", "a_set": str(mine)}))
    assert "Mine" not in page


def test_with_no_documents_the_lab_says_to_add_some(app, user):
    client, _ = user
    assert "Nothing to Compare Yet" in text(client.get("/lab/compare"))
