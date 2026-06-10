"""The @layer decorator and the registry.

A layer is a function with signature (ctx) -> LayerResult, decorated with @layer.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .result import LayerResult, Stage

LayerFn = Callable[["object"], LayerResult]


@dataclass(frozen=True)
class LayerDef:
    name: str
    fn: LayerFn
    stage: Stage
    phase: str
    blocking: bool
    requires: frozenset[str] = field(default_factory=frozenset)
    # If non-empty, the layer only runs for tasks whose task_type is in this set;
    # for other types it is reported NOT_APPLICABLE rather than run.
    task_types: frozenset[str] = field(default_factory=frozenset)


REGISTRY: list[LayerDef] = []
_SEEN: set[str] = set()

# A layer's phase determines its stage and the capability it needs, so a layer
# declares only phase (+ optional blocking).
_PHASE_STAGE: dict[str, Stage] = {
    "static": "pre", "llm": "pre", "docker": "pre", "harness": "pre",
    "post": "post", "corpus": "corpus",
}
_PHASE_CAP: dict[str, str] = {"llm": "llm", "docker": "docker", "harness": "harness"}


def layer(
    *,
    phase: str,
    blocking: bool = True,
    requires: set[str] | frozenset[str] | None = None,
    task_types: set[str] | frozenset[str] | None = None,
) -> Callable[[LayerFn], LayerFn]:
    """Register a layer. phase is one of static/llm/docker/harness/post/corpus.

    Stage and required capability are derived from phase. Pass requires only to
    override the rare case where a layer needs something its phase doesn't imply.
    Pass task_types to restrict the layer to tasks of those types (others are
    reported NOT_APPLICABLE).
    """
    if phase not in _PHASE_STAGE:
        raise ValueError(f"unknown phase: {phase}")
    reqs = (
        frozenset(requires) if requires is not None
        else (frozenset({_PHASE_CAP[phase]}) if phase in _PHASE_CAP else frozenset())
    )
    tts = frozenset(task_types) if task_types else frozenset()

    def deco(fn: LayerFn) -> LayerFn:
        name = fn.__name__
        if name in _SEEN:  # idempotent re-import
            return fn
        _SEEN.add(name)
        REGISTRY.append(LayerDef(
            name=name, fn=fn, stage=_PHASE_STAGE[phase],
            phase=phase, blocking=blocking, requires=reqs, task_types=tts,
        ))
        return fn

    return deco


def discover(module_paths: Iterable[str], *, ignore_missing: bool = False) -> None:
    """Import the given modules so their @layer calls register.

    The engine ships NO layers of its own. The caller composes a layer set by
    naming the modules to load (a reusable library, a project's own layers, etc.).
    """
    for path in module_paths:
        try:
            importlib.import_module(path)
        except ModuleNotFoundError:
            if not ignore_missing:
                raise


def registered() -> list[LayerDef]:
    return list(REGISTRY)


def reset() -> None:
    """Clear the registry (useful for tests that compose different layer sets)."""
    REGISTRY.clear()
    _SEEN.clear()
