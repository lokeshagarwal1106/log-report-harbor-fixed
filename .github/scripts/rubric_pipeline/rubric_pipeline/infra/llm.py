"""LLM wrapper with anthropic/openrouter providers, 180s timeout, exp backoff on 429/529/overload, and a prompt-cache variant for grading."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from ..models import LLMResponse, CachedResponse  # noqa: F401  (re-exported)


PROVIDER = os.environ.get("RUBRIC_SYNTH_PROVIDER", "anthropic").lower()

DEFAULT_MODELS = {
    "anthropic":  "claude-sonnet-4-6",
    "openrouter": "anthropic/claude-sonnet-4.5",
}

MAX_RETRIES = 6
BASE_DELAY = 30
REQUEST_TIMEOUT_SECONDS = 180.0


def _load_dotenv() -> None:
    """Read .env at the repo root if present. Explicit env exports win."""
    # rubric_pipeline/infra/llm.py -> rubric_pipeline/infra -> rubric_pipeline
    #   -> <repo>/rubric_pipeline -> <repo>
    env_path = Path(__file__).resolve().parents[3] / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and not os.environ.get(key):
            os.environ[key] = value


_load_dotenv()


def _model() -> str:
    return os.environ.get("RUBRIC_SYNTH_MODEL") or DEFAULT_MODELS[PROVIDER]


def _is_retryable(exc: Exception) -> tuple[bool, str]:
    """(retry?, reason) for an exception from the LLM call."""
    err_str = str(exc)
    status = getattr(exc, "status_code", None)
    is_timeout = (
        "timeout" in err_str.lower()
        or "timed out" in err_str.lower()
        or exc.__class__.__name__.endswith("TimeoutError")
    )
    if is_timeout:
        return True, "timeout"
    if status in (429, 529):
        return True, f"http_{status}"
    if "overloaded" in err_str.lower() or "529" in err_str:
        return True, "overloaded"
    return False, ""


def _backoff_sleep(reason: str, attempt: int) -> None:
    # Timeouts get a short nudge (server likely fine); rate-limit / overload
    # gets exponential backoff so we don't hammer a struggling endpoint.
    delay = 5 if reason == "timeout" else BASE_DELAY * (2 ** attempt)
    print(f"[llm] {reason} (attempt {attempt+1}/{MAX_RETRIES}), "
          f"sleeping {delay}s ...", flush=True)
    time.sleep(delay)


def _with_retry(call):
    """Run `call()` with the project's retry policy. Returns whatever `call` returns."""
    for attempt in range(MAX_RETRIES):
        try:
            return call()
        except Exception as exc:
            retry, reason = _is_retryable(exc)
            if retry and attempt < MAX_RETRIES - 1:
                _backoff_sleep(reason, attempt)
                continue
            raise


def call(prompt: str, max_tokens: int = 4096) -> LLMResponse:
    """Single-prompt call (used by all textual stages)."""
    def _do() -> LLMResponse:
        if PROVIDER == "anthropic":
            return _anthropic(prompt, max_tokens)
        if PROVIDER == "openrouter":
            return _openrouter(prompt, max_tokens)
        raise RuntimeError(
            f"RUBRIC_SYNTH_PROVIDER={PROVIDER!r} not in {{'anthropic','openrouter'}}"
        )
    return _with_retry(_do)


def _anthropic(prompt: str, max_tokens: int) -> LLMResponse:
    import anthropic
    client = anthropic.Anthropic(timeout=REQUEST_TIMEOUT_SECONDS)
    msg = client.messages.create(
        model=_model(),
        max_tokens=max_tokens,
        temperature=0.0,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
    usage = msg.usage
    return LLMResponse(
        text=text,
        model=msg.model,
        input_tokens=getattr(usage, "input_tokens", 0),
        output_tokens=getattr(usage, "output_tokens", 0),
        cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
    )


def _openrouter(prompt: str, max_tokens: int) -> LLMResponse:
    from openai import OpenAI
    client = OpenAI(
        api_key=os.environ["OPENROUTER_API_KEY"],
        base_url="https://openrouter.ai/api/v1",
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    resp = client.chat.completions.create(
        model=_model(),
        max_tokens=max_tokens,
        temperature=0.0,
        messages=[{"role": "user", "content": prompt}],
    )
    usage = resp.usage
    return LLMResponse(
        text=resp.choices[0].message.content or "",
        model=resp.model,
        input_tokens=usage.prompt_tokens if usage else 0,
        output_tokens=usage.completion_tokens if usage else 0,
    )


def call_with_cache(
    *,
    model: str | None = None,
    system: str,
    trajectory: str,
    batch: str,
    max_tokens: int = 4096,
    thinking_budget: int = 0,
) -> LLMResponse:
    """Anthropic call with two cache_control blocks.

    Block 1: system prompt (invariant across every grading call ever).
    Block 2: trajectory text (invariant across all batches of one trajectory).
    The `batch` text (specific criteria for this call) is NOT cached.

    `thinking_budget >= 1024` enables extended thinking, which empirically
    suppresses safety-filter refusals on borderline content. When enabled,
    temperature is forced to 1.0 per Anthropic SDK requirements.
    """
    import anthropic
    client = anthropic.Anthropic(timeout=REQUEST_TIMEOUT_SECONDS)
    # Mirror call()'s resolution: explicit kwarg > RUBRIC_SYNTH_MODEL env > anthropic default.
    model_id = model or _model()

    system_blocks = [{
        "type": "text",
        "text": system,
        "cache_control": {"type": "ephemeral"},
    }]
    user_content = [
        {
            "type": "text",
            "text": "# Trajectory\n\n" + trajectory,
            "cache_control": {"type": "ephemeral"},
        },
        {"type": "text", "text": batch},
    ]

    kwargs: dict = {
        "model": model_id,
        "max_tokens": max_tokens,
        "system": system_blocks,
        "messages": [{"role": "user", "content": user_content}],
    }
    if thinking_budget >= 1024:
        kwargs["max_tokens"] = max(max_tokens, thinking_budget + 4096)
        kwargs["temperature"] = 1.0
        kwargs["thinking"] = {"type": "enabled", "budget_tokens": thinking_budget}
    else:
        kwargs["temperature"] = 0.0

    msg = _with_retry(lambda: client.messages.create(**kwargs))

    text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
    usage = msg.usage
    return LLMResponse(
        text=text,
        model=msg.model,
        input_tokens=getattr(usage, "input_tokens", 0),
        output_tokens=getattr(usage, "output_tokens", 0),
        cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
    )


def parse_json(text: str) -> dict | list:
    """Extract JSON from an LLM response: plain, then ```fences```, then brace-walk."""
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass

    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))

    start = text.find("{")
    if start < 0:
        raise ValueError(f"no JSON object in: {text[:300]}")

    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == "{") - (text[i] == "}")
        if depth == 0:
            return json.loads(text[start:i + 1])

    raise ValueError(f"unbalanced braces in: {text[:300]}")
