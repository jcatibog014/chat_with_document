"""Commands for the owner's computer.

    flask --app page_turner try-voyage      one real Voyage call, to see embeddings work
    flask --app page_turner try-claude      one real Claude answer with citations

`try-claude` asks Claude one question about three short sample passages, sent the
way a chat sends them (search results, one block per sentence), streams the answer,
then prints each citation: which passage and which sentence backs which words.
About a cent with Opus; the cost is written to the ledger.

`try-voyage` embeds three sample passages and one question with the real Voyage
model, then prints how close the question is to each passage (the cosine). The
passage that answers the question should be clearly the closest, though it shares
few words with it. Costs a tiny part of a cent (usually free: Voyage gives every
account its first 200 million tokens). The cost is written to the ledger.
"""
import click
from flask import current_app
from flask.cli import with_appcontext

from . import answers, budget, db, embeddings, llm, pricing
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


SOURCES = [
    ("Sinag Solar Staff Handbook, p. 1", "Vacation Leave",
     ["Regular employees earn 15 days of vacation leave a year, added at 1.25 days per month.",
      "You may carry over up to 5 unused vacation days into the next year.",
      "Carried-over days must be used by 31 March or they are lost."]),
    ("SB-5 Home Battery User Manual, p. 2", "Charging and Backup",
     ["During a brownout, the battery switches the backup circuits to battery power in less than 20 milliseconds."]),
    ("Sinag Solar Staff Handbook, p. 3", "Expenses",
     ["Claim expenses in the Araw app within 30 days of spending.", "Claims after 30 days are not paid."]),
]
CLAUDE_QUESTION = "Can I keep unused vacation days for next year? Until when?"


@click.command("try-claude")
@click.option("--model", default=None, help="claude-opus-5-5 (default), claude-sonnet-5-5 or claude-haiku-5-5")
@with_appcontext
def try_claude_command(model):
    """Ask Claude one question about sample passages, and show its citations."""
    app = current_app._get_current_object()
    if not app.config.get("ANTHROPIC_API_KEY"):
        raise click.ClickException("There is no ANTHROPIC_API_KEY. Put ANTHROPIC_API_KEY=... in the .env file, "
                                   "then try again.")
    s = db.session()
    model = model or llm.current_model(s)
    if model not in pricing.MODELS:
        raise click.ClickException(f"Choose one of: {', '.join(pricing.MODELS)}.")
    moment = utcnow()
    results = [{"type": "search_result", "source": source, "title": title,
                "content": [{"type": "text", "text": sentence} for sentence in sentences],
                "citations": {"enabled": True}} for source, title, sentences in SOURCES]
    messages = [{"role": "user", "content": results + [{"type": "text", "text": CLAUDE_QUESTION}]}]
    click.echo(f'Question: "{CLAUDE_QUESTION}" ({pricing.MODELS[model].label})\n')
    try:
        budget.check_cap(s, app, moment)
        written = None
        for kind, value in llm.Claude(app.config["ANTHROPIC_API_KEY"]).stream_answer(
                model, answers.prompt("answer"), messages, effort=answers.chat_effort(s)):
            if kind == "text":
                click.echo(value, nl=False)
            else:
                written = value
    except budget.OverBudget as stop:
        raise click.ClickException(str(stop))
    except llm.LLMError as problem:
        raise click.ClickException(problem.message)
    click.echo("\n\nCitations:")
    for block in written.blocks:
        for found in block["citations"]:
            source = SOURCES[found["search_result_index"]]
            click.echo(f'  "{block["text"].strip()}"  <-  {source[0]}, sentence(s) '
                       f'{found["start_block_index"] + 1}-{found["end_block_index"]}: "{found["cited_text"].strip()}"')
    cost = written.cost_micros()
    budget.record(s, None, "claude", "try", cost, moment)
    s.commit()
    click.echo(f"\nTokens: {written.input_tokens} in, {written.output_tokens} out "
               f"({written.cache_read} read from the cache). Cost: {pricing.dollars(cost)} (written to the ledger).")


def init_app(app):
    app.cli.add_command(try_voyage_command)
    app.cli.add_command(try_claude_command)
