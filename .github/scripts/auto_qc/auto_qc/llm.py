from __future__ import annotations

import os
from pathlib import Path

DEFAULT_MODEL = os.environ.get("AUTO_QC_MODEL", "gpt-5.5")
DEFAULT_EFFORT = os.environ.get("AUTO_QC_EFFORT", "high")
DEFAULT_TIMEOUT_SEC = float(os.environ.get("AUTO_QC_TIMEOUT_SEC", "300"))

_VALID_EFFORTS = frozenset({"low", "medium", "high"})

def _load_dotenv() -> None:
    """Walk up from this file looking for .env; also try CWD/.env. Does not override env."""
    candidates = [Path.cwd() / ".env"]
    for parent in Path(__file__).resolve().parents:
        candidates.append(parent / ".env")
        if (parent / ".git").exists():
            break
    for candidate in candidates:
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
        return

_load_dotenv()

def _build_user_content(user: str, images: list[dict] | None) -> str | list[dict]:
    if not images:
        return user
    from .vision import image_detail
    detail = image_detail()
    parts: list[dict] = [{"type": "text", "text": user}]
    for img in images:
        parts.append({"type": "text", "text": f"\n=== IMAGE: {img['label']} ==="})
        parts.append({"type": "image_url", "image_url": {"url": img["url"], "detail": detail}})
    return parts

def _build_kwargs(*, system, user, model, effort, max_tokens, images) -> dict:
    kwargs: dict = {
        "model": model or DEFAULT_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": _build_user_content(user, images)},
        ],
        "max_completion_tokens": max_tokens,
    }
    eff = effort if effort is not None else DEFAULT_EFFORT
    if eff is not None:
        if eff not in _VALID_EFFORTS:
            raise ValueError(f"unknown reasoning effort {eff!r}; choose one of {sorted(_VALID_EFFORTS)}")
        kwargs["reasoning_effort"] = eff
    return kwargs

_COMPRESS_SYSTEM = (
    "You compress LLM judge feedback for a code-review UI. Output ONLY the compressed "
    "feedback, no preamble. Hard rules: (1) keep every concrete issue and every actionable "
    "recommendation; (2) drop summary sentences, restatements, hedges, and meta-commentary; "
    "(3) preserve numeric values, file paths, identifiers, and any quoted snippets verbatim; "
    "(4) stay under the requested character limit; (5) write in plain prose, no markdown headers."
)


def _compress_user_msg(text: str, max_chars: int) -> str:
    return (
        f"Compress this feedback to <= {max_chars} characters. "
        f"Drop only restatement and filler — keep every concrete issue, "
        f"file path, value, and recommendation.\n\n"
        f"FEEDBACK:\n{text}"
    )


def _compress_finalize(out: str, text: str, max_chars: int) -> str:
    """Shared post-process for both sync and async compress paths."""
    suffix_truncated = " […truncated]"
    suffix_overshoot = " […]"
    out = (out or "").strip()
    if not out:
        return text[: max_chars - len(suffix_truncated)] + suffix_truncated
    if len(out) > max_chars:
        out = out[: max_chars - len(suffix_overshoot)].rstrip() + suffix_overshoot
    return out


def _compress_token_budget(max_chars: int) -> int:
    """Headroom for reasoning models: reasoning tokens are consumed before the
    output, so a too-tight cap produces empty output. ~4 chars per token
    English plus 1024 tokens reasoning slack."""
    return max(2048, (max_chars // 3) + 1024)


def compress_rationale(text: str, max_chars: int = 1200) -> str:
    """SYNC compress. Return text unchanged when short, else LLM-compress to
    <= max_chars while preserving every concrete issue + actionable
    recommendation. Falls back to truncation when LLM call fails.

    For async contexts (LlmJudgeLayer.run_async) use compress_rationale_async
    instead — this sync version blocks the event loop."""
    if not text or len(text) <= max_chars:
        return text
    try:
        out = complete(system=_COMPRESS_SYSTEM, user=_compress_user_msg(text, max_chars),
                       max_tokens=_compress_token_budget(max_chars), effort="low")
    except Exception:
        out = ""
    return _compress_finalize(out, text, max_chars)


async def compress_rationale_async(text: str, max_chars: int = 1200) -> str:
    """Async-safe compress: same contract as compress_rationale but does not
    block the event loop. Use from any awaited code path (LlmJudgeLayer.run_async)."""
    if not text or len(text) <= max_chars:
        return text
    try:
        out = await complete_async(
            system=_COMPRESS_SYSTEM, user=_compress_user_msg(text, max_chars),
            max_tokens=_compress_token_budget(max_chars), effort="low",
        )
    except Exception:
        out = ""
    return _compress_finalize(out, text, max_chars)


def complete(
    *,
    system: str,
    user: str,
    model: str | None = None,
    effort: str | None = None,
    max_tokens: int = 24576,
    timeout: float | None = None,
    images: list[dict] | None = None,
) -> str:
    from openai import OpenAI

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")
    client = OpenAI(api_key=api_key, timeout=timeout or DEFAULT_TIMEOUT_SEC)
    resp = client.chat.completions.create(
        **_build_kwargs(system=system, user=user, model=model, effort=effort,
                        max_tokens=max_tokens, images=images)
    )
    return resp.choices[0].message.content or ""

async def complete_async(
    *,
    system: str,
    user: str,
    model: str | None = None,
    effort: str | None = None,
    max_tokens: int = 24576,
    timeout: float | None = None,
    images: list[dict] | None = None,
) -> str:
    from openai import AsyncOpenAI

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")
    client = AsyncOpenAI(api_key=api_key, timeout=timeout or DEFAULT_TIMEOUT_SEC)
    resp = await client.chat.completions.create(
        **_build_kwargs(system=system, user=user, model=model, effort=effort,
                        max_tokens=max_tokens, images=images)
    )
    return resp.choices[0].message.content or ""
