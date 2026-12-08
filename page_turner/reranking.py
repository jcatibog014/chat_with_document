"""Reranking: a second, slower look at the best few passages.

Vector and keyword search score each passage ALONE: the passage's vector was made
before anyone asked anything. A RERANKER reads the question and each passage
TOGETHER, so it can see that "Can I carry over unused days?" is answered by
"You may carry over up to 5 unused vacation days" better than by a passage that
only shares the word "days". It is too slow for the whole library, so it reorders
just the top 20 that search found.

- **VoyageReranker**: Voyage's `rerank-2.5` model. Voyage counts (question tokens x
  passages) + all the passages' tokens, and we pay for that.
- **PracticeReranker**: no model, no internet. It rewards passages that contain more
  of the question's words, and more of its word PAIRS ("carry over"). A rough stand-in,
  so the page can show what reranking does without a key.

Both give each passage a score from 0 to 1.
"""
from dataclasses import dataclass

from . import embeddings, pricing

PRACTICE_RERANK = "practice-overlap"
DEFAULT_RERANK = "rerank-2.5"
CANDIDATES = 20


@dataclass
class Reranked:
    scores: list   # one per passage, in the order given
    tokens: int
    model: str


def terms(text):
    from .retrieval import terms as words_of  # here, not at the top: retrieval imports this module
    return words_of(text)


class PracticeReranker:
    model = PRACTICE_RERANK
    practice = True

    def rerank(self, query, passages):
        asked = terms(query)
        wanted, pairs = set(asked), set(zip(asked, asked[1:]))
        scores = []
        for passage in passages:
            found = terms(passage)
            have, have_pairs = set(found), set(zip(found, found[1:]))
            coverage = len(wanted & have) / len(wanted) if wanted else 0.0
            pairing = len(pairs & have_pairs) / len(pairs) if pairs else 0.0
            scores.append(round(0.7 * coverage + 0.3 * pairing, 4))
        return Reranked(scores, 0, self.model)


class VoyageReranker:
    practice = False

    def __init__(self, api_key, model=DEFAULT_RERANK):
        if model not in pricing.RERANK_MODELS:
            raise embeddings.EmbedError(f"Page Turner doesn't know the Voyage reranker {model}.")
        self.model = model
        self.client = embeddings.voyage_client(api_key)

    def rerank(self, query, passages):
        if not passages:
            return Reranked([], 0, self.model)
        try:
            result = self.client.rerank(query, passages, model=self.model, truncation=True)
        except Exception as error:
            raise embeddings.translate(error) from error
        scores = [0.0] * len(passages)
        for item in result.results:
            scores[item.index] = float(item.relevance_score)
        return Reranked(scores, result.total_tokens, self.model)


def model_for(app, user):
    """Voyage's reranker when the site has a key (not for the demo), else the practice one."""
    if embeddings.has_voyage(app) and not user.is_demo:
        model = app.config.get("VOYAGE_RERANK_MODEL") or DEFAULT_RERANK
        return model if model in pricing.RERANK_MODELS else DEFAULT_RERANK
    return PRACTICE_RERANK


def reranker_for(app, user):
    model = model_for(app, user)
    if model == PRACTICE_RERANK:
        return PracticeReranker()
    made = app.extensions.setdefault("rerankers", {})
    if model not in made:
        made[model] = VoyageReranker(app.config["VOYAGE_API_KEY"], model)
    return made[model]


def label(model):
    if model == PRACTICE_RERANK:
        return "Practice reranker"
    found = pricing.RERANK_MODELS.get(model)
    return found.label if found else model
