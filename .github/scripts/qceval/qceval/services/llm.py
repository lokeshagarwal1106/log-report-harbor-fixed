"""LLM service: complete() plus a judge() that runs N samples and takes consensus.

Provider-agnostic. The model decides the provider: claude* -> Anthropic, everything
else -> OpenAI (the default). Keys are read from the environment or a .env file found
by walking up from the cwd. Defaults: model gpt-5.6-terra (override with QCEVAL_LLM_MODEL or
--model), samples 3 (QCEVAL_LLM_SAMPLES).
"""
from __future__ import annotations

import base64
import json
import os
import re
import statistics
import time
from dataclasses import dataclass
from pathlib import Path


class DocumentRejectedError(Exception):
    """The provider returned a 4xx naming an attached document/file (a malformed or
    unreadable PDF). Distinguishable so callers turn it into a check failure instead
    of a retry storm; never retried and never routed to the fallback model."""

    def __init__(self, message: str, *, name: str = ""):
        super().__init__(message)
        self.name = name


# Substrings that mark a retryable transient API failure.
_TRANSIENT = ("rate limit", "ratelimit", "429", "overloaded", "overload", "529",
              "timeout", "timed out", "connection", "temporar", "500", "502", "503",
              "service unavailable", "apiconnection", "apitimeout", "internal server")


def _is_transient(exc: Exception) -> bool:
    s = f"{type(exc).__name__} {exc}".lower()
    return any(t in s for t in _TRANSIENT)


def _as_document_rejection(exc: Exception, documents: list[dict] | None) -> DocumentRejectedError | None:
    """Map a provider 4xx that mentions the attached document/file to
    DocumentRejectedError. Only fires when documents were attached; 429 stays
    transient. Returns None when the error is not about the attachments."""
    if not documents:
        return None
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int) or not (400 <= status < 500) or status == 429:
        return None
    s = str(exc).lower()
    # An OVERSIZED request that carried attachments is about the attachments, whatever the
    # wording: a `request_too_large` / 413 names no document, so it used to escape this map,
    # raise as a generic error, and ERROR the whole layer -- a hard block on a task whose
    # only sin is a big PDF. It is an environment limit, not a task defect: route it here so
    # it lands as NEEDS_REVIEW.
    oversize = status == 413 or any(w in s for w in (
        "request_too_large", "too large", "exceeds the maximum", "size limit"))
    if not oversize and not any(w in s for w in ("document", "file", "pdf", "attachment")):
        return None
    named = [d["name"] for d in documents if str(d.get("name", "")).lower() in s]
    name = named[0] if named else "; ".join(str(d.get("name", "")) for d in documents)
    return DocumentRejectedError(
        f"provider rejected an attached document (HTTP {status}): {exc}", name=name)

DEFAULT_MODEL = "gpt-5.6-terra"

# One number for both providers. Anthropic REQUIRES max_tokens; OpenAI defaults to the
# model maximum when unset — that asymmetry hid a 4000-token cap that truncated Sonnet's
# multi-dimension judgments mid-JSON while GPT ran uncapped. The largest measured
# judgment (instruction_quality, 19 dims) is ~3,600 tokens of text; the extra headroom
# is for OpenAI, where max_completion_tokens also counts hidden REASONING tokens — a
# reasoning-heavy sample spends its budget before writing the JSON. A ceiling costs
# nothing unless hit.
MAX_COMPLETION_TOKENS = 32_000

# Retry policy lives in ONE place: _complete_retry (exponential backoff on transient
# errors). Both SDKs default to 2 internal retries, which silently compounded with ours;
# pinning 0 makes the outer loop the only loop, identically for both providers.
SDK_INTERNAL_RETRIES = 0

# Temperature is deliberately unset on both paths (provider defaults): judge() takes a
# 3-sample consensus, which wants sample variance, not determinism.


def _load_dotenv() -> None:
    """Load KEY=VALUE pairs from the nearest .env (cwd upward) into os.environ,
    without overwriting variables already set."""
    here = Path.cwd()
    for d in (here, *here.parents):
        env = d / ".env"
        if env.is_file():
            for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                os.environ.setdefault(k, v)
            return


def _provider_for(model: str) -> str:
    if os.environ.get("QCEVAL_LLM_PROVIDER"):
        return os.environ["QCEVAL_LLM_PROVIDER"]
    return "anthropic" if model.lower().startswith("claude") else "openai"


@dataclass(frozen=True)
class DimensionScore:
    id: str
    score: int | None    # 1..10, or None when the judge did not score it usably
    rationale: str = ""
    samples: tuple[int, ...] = ()   # per-sample scores behind a consensus value


def parse_dimensions(raw: str) -> list[DimensionScore]:
    """Parse a judge response into dimension scores. Tolerant: extracts the first JSON
    object, accepts {"dimensions": [{"id","score","rationale"}, ...]} or a flat
    {"dim_id": score, ...} mapping."""
    obj = _first_json(raw)
    if obj is None:
        raise ValueError("no JSON object in judge response")
    out: list[DimensionScore] = []
    if isinstance(obj, dict) and isinstance(obj.get("dimensions"), list):
        for d in obj["dimensions"]:
            sc = _clamp(d.get("score"))
            if sc is None:
                continue  # unscorable value: let the quorum logic see a gap, not a 1
            out.append(DimensionScore(
                id=str(d.get("id", "")),
                score=sc,
                rationale=str(d.get("rationale", d.get("reason", ""))),
            ))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (int, float)):
                sc = _clamp(v)
                if sc is not None:
                    out.append(DimensionScore(id=str(k), score=sc))
    if not out:
        raise ValueError("no dimensions parsed from judge response")
    return out


def consensus(samples: list[list[DimensionScore]]) -> list[DimensionScore]:
    """Median score per dimension across N samples, requiring a quorum.

    The rationale MUST come from a sample that actually scored near the median.
    Taking "the first sample with any text" pairs the median score with an unrelated
    sample's reasoning: with scores [9, 1, 1] that reported a score of 1 under the
    9-sample's rationale ("no defect found"), which reads as the judge contradicting
    itself and rejecting a clean task. The judge never contradicted itself — the
    aggregation did. We also carry the per-sample spread so a {1,1,9} verdict is
    visibly different from a solid {1,1,1} one (and so a REJECT that hinged on judge
    disagreement can be diagnosed after the fact).

    A dimension too few samples scored is NOT failed closed at 1: judge noncompliance
    is not evidence that the task is bad. It is surfaced as an unscored dimension
    (score None) and the caller decides — see helpers.llm_judge.
    """
    n = len(samples)
    quorum = (n // 2) + 1
    by_id: dict[str, list[DimensionScore]] = {}
    for sample in samples:
        for d in sample:
            by_id.setdefault(d.id, []).append(d)
    out: list[DimensionScore] = []
    for did, ds in by_id.items():
        spread = sorted(d.score for d in ds)
        if len(ds) < quorum:
            out.append(DimensionScore(
                id=did, score=None,
                rationale=f"judge did not reliably score this dimension "
                          f"({len(ds)}/{n} samples); scores seen: {spread}"))
            continue
        med = int(round(statistics.median(d.score for d in ds)))
        # rationale from the sample nearest the median, never an outlier's
        closest = min(ds, key=lambda d: (abs(d.score - med), not d.rationale))
        out.append(DimensionScore(id=did, score=med,
                                  rationale=(closest.rationale or "").strip(),
                                  samples=tuple(spread)))
    return out


def _clamp(v):
    """Clamp a judge-reported score into 1-10. An unparseable value ("8/10", "PASS",
    "N/A") returns None — it is NOT coerced to 1. Coercing it to the floor turned a
    formatting slip into the worst possible score, and on a critical dimension that
    silently REJECTED the task."""
    try:
        return max(1, min(10, int(round(float(v)))))
    except (TypeError, ValueError):
        return None


def _first_json(text: str):
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


class LlmService:
    def __init__(self, model: str | None = None, *, n_samples: int | None = None,
                 fallback_model: str | None = None, max_retries: int | None = None,
                 timeout: float | None = None):
        _load_dotenv()
        self.model = model or os.environ.get("QCEVAL_LLM_MODEL") or DEFAULT_MODEL
        self.provider = _provider_for(self.model)
        self.n_samples = n_samples or int(os.environ.get("QCEVAL_LLM_SAMPLES", "3"))
        # fallback used when the primary model fails outright (e.g. unknown model, or
        # all retries exhausted). claude*/gpt* both work.
        self.fallback_model = fallback_model or os.environ.get("QCEVAL_LLM_FALLBACK") or None
        self.max_retries = max_retries if max_retries is not None else int(
            os.environ.get("QCEVAL_LLM_RETRIES", "5"))
        # 600s, not 120: Sonnet generates a 19-dimension judgment noticeably slower
        # than GPT, and the PDF-attaching judges add input-processing time on top.
        # A timeout is transient to _complete_retry, so a too-tight limit doesn't
        # just fail — it kills slow-but-succeeding calls and retries them into the
        # same wall, burning up to 5 attempts per sample. The explicit client
        # timeout also keeps the Anthropic SDK happy about a 32k max_tokens
        # non-streaming request.
        self.timeout = timeout if timeout is not None else float(
            os.environ.get("QCEVAL_LLM_TIMEOUT", "600"))
        self._clients: dict[str, object] = {}

    @staticmethod
    def available(model: str | None = None) -> bool:
        """True only if the resolved provider's key and SDK are present."""
        _load_dotenv()
        model = model or os.environ.get("QCEVAL_LLM_MODEL") or DEFAULT_MODEL
        provider = _provider_for(model)
        sdk, key = ("anthropic", "ANTHROPIC_API_KEY") if provider == "anthropic" \
            else ("openai", "OPENAI_API_KEY")
        if not os.environ.get(key):
            return False
        try:
            __import__(sdk)
        except ModuleNotFoundError:
            return False
        return True

    def _client(self, provider: str):
        if provider in self._clients:
            return self._clients[provider]
        if provider == "anthropic":
            import anthropic
            key = os.environ.get("ANTHROPIC_API_KEY")
            if not key:
                raise RuntimeError("ANTHROPIC_API_KEY unset")
            c = anthropic.Anthropic(api_key=key, timeout=self.timeout,
                                    max_retries=SDK_INTERNAL_RETRIES)
        else:
            from openai import OpenAI
            key = os.environ.get("OPENAI_API_KEY")
            if not key:
                raise RuntimeError("OPENAI_API_KEY unset")
            c = OpenAI(api_key=key, timeout=self.timeout,
                       max_retries=SDK_INTERNAL_RETRIES)
        self._clients[provider] = c
        return c

    @staticmethod
    def _anthropic_user_content(user: str, documents: list[dict] | None):
        """documents=None keeps today's plain-string content byte-identical."""
        if not documents:
            return user
        blocks: list[dict] = [
            {"type": "document",
             # title mirrors the openai path's filename: judges are told filenames are
             # hints, so both providers must see the same ones
             "title": str(d.get("name", "document.pdf")),
             "source": {"type": "base64",
                        "media_type": d.get("media_type", "application/pdf"),
                        "data": base64.b64encode(d["data"]).decode("ascii")}}
            for d in documents
        ]
        blocks.append({"type": "text", "text": user})
        return blocks

    @staticmethod
    def _openai_user_content(user: str, documents: list[dict] | None):
        """documents=None keeps today's plain-string content byte-identical."""
        if not documents:
            return user
        parts: list[dict] = [
            {"type": "file",
             "file": {"filename": str(d.get("name", "document.pdf")),
                      "file_data": (f"data:{d.get('media_type', 'application/pdf')};base64,"
                                    + base64.b64encode(d["data"]).decode("ascii"))}}
            for d in documents
        ]
        parts.append({"type": "text", "text": user})
        return parts

    def _call(self, model: str, system: str, user: str,
              documents: list[dict] | None = None) -> str:
        provider = _provider_for(model)
        client = self._client(provider)
        try:
            if provider == "anthropic":
                resp = client.messages.create(
                    model=model, max_tokens=MAX_COMPLETION_TOKENS, system=system,
                    messages=[{"role": "user",
                               "content": self._anthropic_user_content(user, documents)}])
                return "".join(getattr(b, "text", "") for b in resp.content)
            resp = client.chat.completions.create(
                model=model,
                max_completion_tokens=MAX_COMPLETION_TOKENS,
                messages=[{"role": "system", "content": system},
                          {"role": "user",
                           "content": self._openai_user_content(user, documents)}])
            return resp.choices[0].message.content or ""
        except Exception as exc:
            rej = _as_document_rejection(exc, documents)
            if rej is not None:
                raise rej from exc
            raise

    def _complete_retry(self, model: str, system: str, user: str,
                        documents: list[dict] | None = None) -> str:
        """One completion, with exponential backoff on transient API errors."""
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self._call(model, system, user, documents)
            except DocumentRejectedError:
                raise  # a 4xx about the attachment: retrying cannot help
            except Exception as exc:
                last = exc
                if attempt < self.max_retries and _is_transient(exc):
                    time.sleep(min(2 ** (attempt + 1), 60))  # 2,4,8,16,32,60s
                    continue
                raise
        raise last  # pragma: no cover

    def _judge_with(self, model: str, system: str, user: str,
                    documents: list[dict] | None = None) -> list[DimensionScore]:
        samples: list[list[DimensionScore]] = []
        for _ in range(self.n_samples):
            try:
                samples.append(parse_dimensions(
                    self._complete_retry(model, system, user, documents)))
            except ValueError:
                continue  # unparseable sample is dropped; the other samples cover it
        if not samples:
            raise ValueError("no parseable judge samples")
        return consensus(samples)

    def judge(self, system: str, user: str,
              documents: list[dict] | None = None) -> list[DimensionScore]:
        """documents: optional [{"name", "media_type", "data": bytes}, ...] attached
        provider-natively ahead of the user text. None leaves the request payload
        byte-identical to the text-only path."""
        try:
            return self._judge_with(self.model, system, user, documents)
        except DocumentRejectedError:
            raise  # the attachment is bad; the fallback model would reject it too
        except Exception:
            if self.fallback_model and self.fallback_model != self.model:
                return self._judge_with(self.fallback_model, system, user, documents)
            raise
