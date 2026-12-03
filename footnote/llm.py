"""Talking to Claude: one request in, one Reply out, and every way it can go wrong.

The request (Claude.ask), for answers that must have a SHAPE (a rewritten
search query, a generated test question, a judge's verdict):

- `client.beta.messages.create(...)` with the official `anthropic` SDK. The
  beta endpoint is for the **refusal fallback**: if a safety check stops the
  chosen model (`stop_reason == "refusal"`), the API itself can hand the
  request to another model (`fallbacks="default"`, beta
  `server-side-fallback-2026-07-01`). Haiku has no fallback.
- `output_config.format` is the JSON schema of the answer's Pydantic class,
  made with `anthropic.transform_schema()`: **structured outputs**, so the
  answer is always JSON of that shape.
- `output_config.effort` is set out loud ("medium" is Opus 5.5's own default).
  Thinking is adaptive and always on with these models; it isn't set here.

Answers WITH CITATIONS can't use structured outputs (the API refuses the
two together), so the chat answer has its own streaming call (stage 5).

Every failure becomes an LLMError with a plain message for the page and a
`code` for the Lab. The SDK's errors are caught from the most specific to the
least (an auth error is also a status error, which is also an API error), so
each one gets the right words.

FakeClaude has the same methods. It answers in tests (always), and in
**practice mode** when no ANTHROPIC_API_KEY is set, so the whole app can be
tried for free.
"""
import json
from dataclasses import dataclass, field
from functools import lru_cache

from . import pricing

MAX_TOKENS = 16_000
EFFORT = "medium"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
TIMEOUT_SECONDS = 300


@dataclass
class Reply:
    text: str                    # the JSON answer
    content: list                # the answer's content blocks, to send back unchanged in a repair turn
    stop_reason: str
    model: str                   # the model that actually answered (a fallback may have stepped in)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    fallback_used: bool = False

    def cost_micros(self):
        return pricing.cost_micros(self.model, self.input_tokens, self.output_tokens, self.cache_read, self.cache_write)


class LLMError(Exception):
    """Claude couldn't give an answer. `message` is for people; `code` for the Quality Lab."""

    def __init__(self, code, message, retry=False, reply=None):
        super().__init__(message)
        self.code, self.message, self.retry, self.reply = code, message, retry, reply


@lru_cache(maxsize=16)
def json_schema(shape):
    """The JSON schema the API enforces, from a Pydantic class (made once per class)."""
    import anthropic
    return anthropic.transform_schema(shape)


def output_config(shape, effort=EFFORT):
    return {"effort": effort, "format": {"type": "json_schema", "schema": json_schema(shape)}}


def text_of(content):
    """The answer's text: the text blocks, joined (thinking blocks have none to show)."""
    return "".join(block.get("text", "") for block in content if block.get("type") == "text")


class Claude:
    practice = False

    def __init__(self, api_key):
        import anthropic
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=2)

    def count_tokens(self, model, system, messages, shape):
        """What the request would cost in input tokens, asked before sending it (free)."""
        try:
            return self.client.messages.count_tokens(model=model, system=system, messages=messages,
                                                     output_config=output_config(shape)).input_tokens
        except self._anthropic.APIError as error:
            raise self._translate(error) from error

    def ask(self, model, system, messages, shape, effort=EFFORT):
        extra = {}
        if pricing.model(model).fallback:
            extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        try:
            response = self.client.beta.messages.create(
                model=model, max_tokens=MAX_TOKENS, system=system, messages=messages,
                output_config=output_config(shape, effort), **extra)
        except self._anthropic.APIError as error:
            raise self._translate(error) from error
        content = [block.to_dict() for block in response.content
                   if block.type in ("text", "thinking", "redacted_thinking")]
        usage = response.usage
        reply = Reply(
            text=text_of(content), content=content, stop_reason=response.stop_reason or "", model=response.model or model,
            input_tokens=usage.input_tokens or 0, output_tokens=usage.output_tokens or 0,
            cache_read=getattr(usage, "cache_read_input_tokens", 0) or 0,
            cache_write=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            fallback_used=any(getattr(entry, "type", "") == "fallback_message"
                              for entry in (getattr(usage, "iterations", None) or [])))
        return check_stop(reply, getattr(response, "stop_details", None))

    def _translate(self, error):
        a = self._anthropic
        # Most specific first: AuthenticationError is an APIStatusError, which is an APIError.
        if isinstance(error, a.AuthenticationError):
            return LLMError("auth", "Claude refused the API key. Check ANTHROPIC_API_KEY.")
        if isinstance(error, a.PermissionDeniedError):
            return LLMError("permission", "This API key can't use that model. The admin can choose another one.")
        if isinstance(error, a.RateLimitError):
            return LLMError("rate_limit", "Claude is getting too many requests from this site. Try again in a minute.", retry=True)
        if isinstance(error, (a.RequestTooLargeError, a.ContentTooLargeError)):
            return LLMError("too_large", "This request is too big for Claude. Ask about fewer documents and try again.")
        if isinstance(error, a.BadRequestError):
            detail = str(getattr(error, "message", "") or error).rstrip(".")
            return LLMError("bad_request", f"Claude couldn't take this request ({detail}).")
        if isinstance(error, a.APIStatusError):
            if error.status_code in (500, 502, 503, 504, 529):
                return LLMError("overloaded", "Claude is very busy right now. Try again in a few minutes.", retry=True)
            return LLMError("api", f"Claude answered with an error ({error.status_code}).")
        if isinstance(error, a.APITimeoutError):
            return LLMError("timeout", "Claude took too long to answer. Try again.", retry=True)
        if isinstance(error, a.APIConnectionError):
            return LLMError("connection", "We couldn't reach Claude. Check the internet connection and try again.", retry=True)
        return LLMError("api", "Something went wrong talking to Claude.")


def check_stop(reply, stop_details=None):
    """Why the answer ended, read BEFORE its content is used."""
    if reply.stop_reason == "refusal":
        category = getattr(stop_details, "category", None) if stop_details is not None else None
        raise LLMError("refusal", "Claude declined to answer this"
                       + (f" (its safety check: {category})." if category else "."), reply=reply)
    if reply.stop_reason == "max_tokens":
        raise LLMError("max_tokens", "Claude's answer was cut off because it was too long. Try a shorter question.",
                       reply=reply)
    return reply


@dataclass
class FakeClaude:
    """Answers without the internet. `script` is a list of answers, used in order: a dict (sent as
    JSON), a str (sent as it is, broken JSON included), an LLMError (raised), a (stop_reason, text)
    tuple, or a function of (messages, shape). When the script runs out, the last answer repeats.
    No script: an empty answer (later stages add practice answers made from the documents' own words)."""
    script: list | None = None
    practice: bool = True
    calls: list = field(default_factory=list)
    tokens_per_char: float = 0.25

    def count_tokens(self, model, system, messages, shape):
        return int((len(json.dumps(system)) + len(json.dumps(messages))) * self.tokens_per_char)

    def ask(self, model, system, messages, shape, effort=EFFORT):
        self.calls.append({"model": model, "system": system, "messages": messages, "shape": shape, "effort": effort})
        if self.script is None:
            answer = {}
        else:
            answer = self.script[min(len(self.calls), len(self.script)) - 1]
        if isinstance(answer, LLMError):
            raise answer
        if callable(answer):
            answer = answer(messages, shape)
        stop_reason = "end_turn"
        if isinstance(answer, tuple):  # (stop_reason, text): a cut-off or refused answer
            stop_reason, answer = answer
        text = answer if isinstance(answer, str) else json.dumps(answer)
        reply = Reply(text=text, content=[{"type": "text", "text": text}], stop_reason=stop_reason, model=model,
                      input_tokens=self.count_tokens(model, system, messages, shape), output_tokens=len(text) // 4)
        return check_stop(reply)


def client_for(app):
    """The real Claude when there is a key, else the practice stand-in. Made once per app.
    Tests put their own FakeClaude on app.extensions["claude"] first."""
    if "claude" not in app.extensions:
        key = app.config.get("ANTHROPIC_API_KEY")
        app.extensions["claude"] = Claude(key) if key else FakeClaude()
    return app.extensions["claude"]


def is_practice(app):
    """True when answers are the free practice ones (no API key): no money, no limits."""
    return client_for(app).practice


def current_model(s):
    """The Claude model the admin chose (Admin page), or the default."""
    from .models import Setting
    row = s.get(Setting, "model")
    return pricing.model(row.value).id if row is not None else pricing.DEFAULT_MODEL
