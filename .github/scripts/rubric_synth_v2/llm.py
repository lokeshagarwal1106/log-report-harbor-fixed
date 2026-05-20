"""
LLM wrapper for rubric_synth.

Providers (env `RUBRIC_SYNTH_PROVIDER`, default `anthropic`):
  anthropic    anthropic SDK, ANTHROPIC_API_KEY
  openrouter   openai SDK,    OPENROUTER_API_KEY

Override model with env `RUBRIC_SYNTH_MODEL`.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass


PROVIDER = os.environ.get("RUBRIC_SYNTH_PROVIDER", "anthropic").lower()

DEFAULT_MODELS = {
    "anthropic":  "claude-sonnet-4-6",
    "openrouter": "anthropic/claude-sonnet-4.5",
}


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int


def _model() -> str:
    return os.environ.get("RUBRIC_SYNTH_MODEL") or DEFAULT_MODELS[PROVIDER]


def call(prompt: str, max_tokens: int = 4096) -> LLMResponse:
    if PROVIDER == "anthropic":
        return _anthropic(prompt, max_tokens)
    if PROVIDER == "openrouter":
        return _openrouter(prompt, max_tokens)
    raise RuntimeError(
        f"RUBRIC_SYNTH_PROVIDER={PROVIDER!r} not in {{'anthropic','openrouter'}}"
    )


def _anthropic(prompt: str, max_tokens: int) -> LLMResponse:
    import anthropic

    msg = anthropic.Anthropic().messages.create(
        model=_model(),
        max_tokens=max_tokens,
        temperature=0.0,
        messages=[{"role": "user", "content": prompt}],
    )

    text = "".join(
        b.text for b in msg.content
        if getattr(b, "type", None) == "text"
    )

    return LLMResponse(
        text=text,
        model=msg.model,
        input_tokens=msg.usage.input_tokens,
        output_tokens=msg.usage.output_tokens,
    )


def _openrouter(prompt: str, max_tokens: int) -> LLMResponse:
    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ["OPENROUTER_API_KEY"],
        base_url="https://openrouter.ai/api/v1",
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


def parse_json(text: str) -> dict | list:
    """Extract JSON from an LLM response. Tries plain, then ```fences```, then brace-walk."""

    # 1. Plain JSON.
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass

    # 2. ```json ... ``` fence.
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))

    # 3. Walk braces from the first `{` to find a balanced object.
    start = text.find("{")
    if start < 0:
        raise ValueError(f"no JSON object in: {text[:300]}")

    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == "{") - (text[i] == "}")
        if depth == 0:
            return json.loads(text[start:i + 1])

    raise ValueError(f"unbalanced braces in: {text[:300]}")
