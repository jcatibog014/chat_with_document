"""Embeddings (embeddings.py): the practice embedder, and the Voyage one with a fake Voyage."""
from types import SimpleNamespace

import numpy as np
import pytest

from page_turner import embeddings, pricing


class FakeResult:
    def __init__(self, embeddings_, total_tokens):
        self.embeddings, self.total_tokens = embeddings_, total_tokens


class FakeVoyage:
    """Stands in for voyageai.Client: answers with practice vectors, counts words as tokens."""

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def embed(self, texts, model=None, input_type=None, output_dimension=None, truncation=True):
        self.calls.append({"n": len(texts), "model": model, "input_type": input_type, "dims": output_dimension})
        if self.fail:
            raise self.fail
        practice = embeddings.PracticeEmbedder()
        vectors = practice.embed(texts).vectors
        padded = np.zeros((len(texts), output_dimension), np.float32)
        padded[:, :vectors.shape[1]] = vectors * 3  # not of length 1: the embedder must normalise
        return FakeResult(padded.tolist(), sum(len(text.split()) for text in texts))

    def rerank(self, query, documents, model=None, top_k=None, truncation=True):
        """Like voyageai's rerank: results best first, each with the passage's index. It scores
        with the practice reranker, and counts (question words x passages) + the passages' words."""
        from page_turner import reranking
        self.calls.append({"rerank": len(documents), "model": model, "query": query})
        if self.fail:
            raise self.fail
        scores = reranking.PracticeReranker().rerank(query, documents).scores
        order = sorted(range(len(documents)), key=lambda i: -scores[i])
        results = [SimpleNamespace(index=i, document=documents[i], relevance_score=scores[i]) for i in order]
        tokens = len(query.split()) * len(documents) + sum(len(text.split()) for text in documents)
        return SimpleNamespace(results=results, total_tokens=tokens)


@pytest.fixture
def fake_voyage(monkeypatch):
    fake = FakeVoyage()
    monkeypatch.setattr(embeddings, "voyage_client", lambda api_key: fake)
    return fake


# ---------- The practice embedder ----------

def test_practice_vectors_have_length_one_and_never_change():
    first = embeddings.PracticeEmbedder().embed(["Vacation leave is 15 days.", "Brownout backup"]).vectors
    again = embeddings.PracticeEmbedder().embed(["Vacation leave is 15 days.", "Brownout backup"]).vectors
    assert first.shape == (2, 256) and first.dtype == np.float32
    assert np.allclose(np.linalg.norm(first, axis=1), 1)
    assert np.array_equal(first, again)


def test_practice_search_finds_shared_words_and_word_parts():
    practice = embeddings.PracticeEmbedder()
    passages = ["Regular employees earn 15 days of vacation leave a year.",
                "The battery switches to backup power in under 20 milliseconds during a brownout.",
                "Claim expenses in the app within 30 days."]
    vectors = practice.embed(passages).vectors
    question = practice.embed(["How many vacations do employees get?"], "query").vectors[0]
    scores = [embeddings.cosine(question, vector) for vector in vectors]
    assert scores.index(max(scores)) == 0


def test_stems_and_features():
    assert [embeddings.stem(w) for w in ("leaves", "leave", "leaving", "policies", "charged", "charge", "is")] == \
        ["leav", "leav", "leav", "policy", "charg", "charg", "is"]
    found = embeddings.features("The leave")
    assert "w:the" not in found and found["w:leav"] == 1 and found["t:#le"] == 1


def test_vectors_go_to_bytes_and_back():
    vector = np.array([0.5, -0.25, 0.125], np.float32)
    assert np.array_equal(embeddings.from_blob(embeddings.to_blob(vector)), vector)
    assert len(embeddings.to_blob(np.zeros(1024))) == 4096


def test_cosine():
    assert embeddings.cosine([1, 0], [1, 0]) == pytest.approx(1)
    assert embeddings.cosine([1, 0], [0, 1]) == pytest.approx(0)
    assert embeddings.cosine([1, 0], [-1, 0]) == pytest.approx(-1)
    assert embeddings.cosine([0, 0], [1, 0]) == 0


# ---------- Voyage ----------

def test_voyage_embeds_in_batches_and_counts_tokens(fake_voyage):
    voyage = embeddings.VoyageEmbedder("key", "voyage-4-lite")
    texts = [f"Passage number {n} about leave." for n in range(300)]
    result = voyage.embed(texts, "document")
    assert [call["n"] for call in fake_voyage.calls] == [128, 128, 44]
    assert {call["model"] for call in fake_voyage.calls} == {"voyage-4-lite"}
    assert {call["input_type"] for call in fake_voyage.calls} == {"document"}
    assert {call["dims"] for call in fake_voyage.calls} == {1024}
    assert result.vectors.shape == (300, 1024)
    assert np.allclose(np.linalg.norm(result.vectors, axis=1), 1)
    assert result.tokens == 300 * 5


def test_big_texts_make_smaller_batches():
    texts = ["word " * 30_000] * 5  # about 30,000 tokens each
    assert [len(batch) for batch in embeddings.batches(texts)] == [3, 2]


def test_an_unknown_voyage_model_is_refused():
    with pytest.raises(embeddings.EmbedError, match="doesn't know"):
        embeddings.VoyageEmbedder("key", "voyage-99")


@pytest.mark.parametrize("error_name, words, retry", [
    ("AuthenticationError", "refused the API key", False),
    ("RateLimitError", "busy", True),
    ("APIConnectionError", "couldn't be reached", True),
    ("InvalidRequestError", "couldn't take that request", False),
])
def test_voyage_errors_become_plain_words(monkeypatch, error_name, words, retry):
    from voyageai import error as voyage_errors
    fake = FakeVoyage(fail=getattr(voyage_errors, error_name)("details"))
    monkeypatch.setattr(embeddings, "voyage_client", lambda api_key: fake)
    with pytest.raises(embeddings.EmbedError, match=words) as caught:
        embeddings.VoyageEmbedder("key").embed(["text"])
    assert caught.value.retry is retry


def test_voyage_prices():
    assert pricing.voyage_cost_micros("voyage-4", 1_000_000) == 60_000          # $0.06
    assert pricing.voyage_cost_micros("voyage-4-lite", 1_000) == 20             # $0.00002
    assert pricing.voyage_cost_micros("voyage-4-large", 1) == 1                 # rounded up
    assert pricing.voyage_cost_micros(embeddings.PRACTICE_MODEL, 1_000_000) == 0


# ---------- Which embedder ----------

def test_the_default_model(app):
    from page_turner.models import User
    person, demo = User(is_demo=False), User(is_demo=True)
    assert embeddings.default_model(app, person) == embeddings.PRACTICE_MODEL  # no key in tests
    app.config["VOYAGE_API_KEY"] = "key"
    assert embeddings.default_model(app, person) == "voyage-4"
    assert embeddings.default_model(app, demo) == embeddings.PRACTICE_MODEL
    assert [model for model, _, _ in embeddings.choices(app, person)] == [
        embeddings.PRACTICE_MODEL, "voyage-4", "voyage-4-lite", "voyage-4-large"]
    assert [model for model, _, _ in embeddings.choices(app, demo)] == [embeddings.PRACTICE_MODEL]


def test_a_voyage_index_without_a_key_says_so(app):
    with pytest.raises(embeddings.EmbedError, match="no VOYAGE_API_KEY"):
        embeddings.embedder_for(app, "voyage-4")
