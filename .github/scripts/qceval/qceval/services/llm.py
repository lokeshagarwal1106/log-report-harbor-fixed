"""LLM service: complete() plus a judge() that runs N samples and takes consensus.

Provider-agnostic. The model decides the provider: claude* -> Anthropic, everything
else -> OpenAI (the default). Keys are read from the environment or a .env file found
by walking up from the cwd. Defaults: model gpt-5.4 (override with QCEVAL_LLM_MODEL or
--model), samples 3 (QCEVAL_LLM_SAMPLES).
"""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from dataclasses import dataclass
from pathlib import Path

# Substrings that mark a retryable transient API failure.
_TRANSIENT = ("rate limit", "ratelimit", "429", "overloaded", "overload", "529",
              "timeout", "timed out", "connection", "temporar", "500", "502", "503",
              "service unavailable", "apiconnection", "apitimeout", "internal server")


def _is_transient(exc: Exception) -> bool:
    s = f"{type(exc).__name__} {exc}".lower()
    return any(t in s for t in _TRANSIENT)

DEFAULT_MODEL = "gpt-5.4"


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
    score: int          # 1..10
    rationale: str = ""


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
            out.append(DimensionScore(
                id=str(d.get("id", "")),
                score=_clamp(d.get("score", 0)),
                rationale=str(d.get("rationale", d.get("reason", ""))),
            ))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (int, float)):
                out.append(DimensionScore(id=str(k), score=_clamp(v)))
    if not out:
        raise ValueError("no dimensions parsed from judge response")
    return out


def consensus(samples: list[list[DimensionScore]]) -> list[DimensionScore]:
    """Median score per dimension across N samples, requiring a quorum.

    A dimension scored by fewer than ceil(N/2) samples is failed closed (score 1):
    the judge was inconsistent about it, so we don't trust a single outlier.
    """
    n = len(samples)
    quorum = (n // 2) + 1
    by_id: dict[str, list[DimensionScore]] = {}
    for sample in samples:
        for d in sample:
            by_id.setdefault(d.id, []).append(d)
    out: list[DimensionScore] = []
    for did, ds in by_id.items():
        if len(ds) < quorum:
            out.append(DimensionScore(
                id=did, score=1,
                rationale=f"no quorum ({len(ds)}/{n} samples scored it); fail-closed"))
            continue
        med = int(round(statistics.median(d.score for d in ds)))
        rationale = next((d.rationale for d in ds if d.rationale), "")
        out.append(DimensionScore(id=did, score=med, rationale=rationale))
    return out


def _clamp(v) -> int:
    try:
        return max(1, min(10, int(round(float(v)))))
    except Exception:
        return 1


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
        self.timeout = timeout if timeout is not None else float(
            os.environ.get("QCEVAL_LLM_TIMEOUT", "120"))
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
            c = anthropic.Anthropic(api_key=key, timeout=self.timeout)
        else:
            from openai import OpenAI
            key = os.environ.get("OPENAI_API_KEY")
            if not key:
                raise RuntimeError("OPENAI_API_KEY unset")
            c = OpenAI(api_key=key, timeout=self.timeout)
        self._clients[provider] = c
        return c

    def _call(self, model: str, system: str, user: str) -> str:
        provider = _provider_for(model)
        client = self._client(provider)
        if provider == "anthropic":
            resp = client.messages.create(
                model=model, max_tokens=4000, system=system,
                messages=[{"role": "user", "content": user}])
            return "".join(getattr(b, "text", "") for b in resp.content)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}])
        return resp.choices[0].message.content or ""

    def _complete_retry(self, model: str, system: str, user: str) -> str:
        """One completion, with exponential backoff on transient API errors."""
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self._call(model, system, user)
            except Exception as exc:
                last = exc
                if attempt < self.max_retries and _is_transient(exc):
                    time.sleep(min(2 ** (attempt + 1), 60))  # 2,4,8,16,32,60s
                    continue
                raise
        raise last  # pragma: no cover

    def _judge_with(self, model: str, system: str, user: str) -> list[DimensionScore]:
        samples: list[list[DimensionScore]] = []
        for _ in range(self.n_samples):
            try:
                samples.append(parse_dimensions(self._complete_retry(model, system, user)))
            except ValueError:
                continue  # unparseable sample is dropped; the other samples cover it
        if not samples:
            raise ValueError("no parseable judge samples")
        return consensus(samples)

    def judge(self, system: str, user: str) -> list[DimensionScore]:
        try:
            return self._judge_with(self.model, system, user)
        except Exception:
            if self.fallback_model and self.fallback_model != self.model:
                return self._judge_with(self.fallback_model, system, user)
            raise
