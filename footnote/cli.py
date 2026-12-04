"""Commands for the owner's computer.

    flask --app footnote try-voyage      one real Voyage call, to see embeddings work

`try-voyage` embeds three sample passages and one question with the real Voyage
model, then prints how close the question is to each passage (the cosine). The
passage that answers the question should be clearly the closest, though it shares
few words with it. Costs a tiny part of a cent (usually free: Voyage gives every
account its first 200 million tokens). The cost is written to the ledger.
"""
import click
from flask import current_app
from flask.cli import with_appcontext

from . import budget, db, embeddings, pricing
from .dates import utcnow

PASSAGES = [
    "Regular employees earn 15 days of vacation leave a year, added at 1.25 days per month.",
    "During a brownout, the battery switches the backup circuits to battery power in less than 20 milliseconds.",
    "Claim expenses in the Araw app within 30 days of spending; claims after 30 days are not paid.",
]
QUESTION = "How much time off do I get each year?"


@click.command("try-voyage")
@click.option("--model", default=None, help="voyage-4 (default), voyage-4-lite or voyage-4-large")
@with_appcontext
def try_voyage_command(model):
    """Embed three passages and a question with the real Voyage, and show how close they are."""
    app = current_app._get_current_object()
    if not embeddings.has_voyage(app):
        raise click.ClickException("There is no VOYAGE_API_KEY. Put VOYAGE_API_KEY=... in the .env file "
                                   "(a key from https://dashboard.voyageai.com), then try again.")
    model = model or app.config.get("VOYAGE_MODEL") or pricing.DEFAULT_EMBED_MODEL
    if model not in pricing.EMBED_MODELS:
        raise click.ClickException(f"Choose one of: {', '.join(pricing.EMBED_MODELS)}.")
    s = db.session()
    moment = utcnow()
    try:
        budget.check_cap(s, app, moment)
        embedder = embeddings.VoyageEmbedder(app.config["VOYAGE_API_KEY"], model)
        passages = embedder.embed(PASSAGES, "document")
        question = embedder.embed([QUESTION], "query")
    except budget.OverBudget as stop:
        raise click.ClickException(str(stop))
    except embeddings.EmbedError as problem:
        raise click.ClickException(problem.message)
    tokens = passages.tokens + question.tokens
    cost = pricing.voyage_cost_micros(model, tokens)
    budget.record(s, None, "voyage", "try", cost, moment)
    s.commit()
    click.echo(f"Model: {model}. Each vector has {passages.vectors.shape[1]} numbers. "
               f"The first five of the question's: {[round(float(x), 3) for x in question.vectors[0][:5]]}")
    click.echo(f'Question: "{QUESTION}"')
    scores = [(embeddings.cosine(question.vectors[0], vector), text) for vector, text in zip(passages.vectors, PASSAGES)]
    for score, text in sorted(scores, reverse=True):
        click.echo(f"  {score:.3f}  {text}")
    click.echo(f"Tokens: {tokens}. Cost: {pricing.dollars(cost)} (written to the spending ledger).")


def init_app(app):
    app.cli.add_command(try_voyage_command)
