from __future__ import annotations

import re
from functools import cached_property

_DIMENSION_HEADING = re.compile(
    r"^##\s+([A-Z]+[0-9]+)\s+([A-Za-z0-9_]+)\b(?P<tail>.*)$",
    re.MULTILINE,
)


def dimension_contract_from_prompt(
    prompt_text: str,
) -> tuple[tuple[str, ...], frozenset[str]]:
    dimension_ids: list[str] = []
    critical_dimensions: set[str] = set()
    for match in _DIMENSION_HEADING.finditer(prompt_text):
        dimension_id = f"{match.group(1)}_{match.group(2)}"
        dimension_ids.append(dimension_id)
        if "[CRITICAL]" in match.group("tail"):
            critical_dimensions.add(dimension_id)
    if not dimension_ids:
        raise ValueError("prompt contains no rubric dimension headings")
    return tuple(dimension_ids), frozenset(critical_dimensions)


class PromptDimensionContractMixin:
    @cached_property
    def _dimension_contract(self) -> tuple[tuple[str, ...], frozenset[str]]:
        return dimension_contract_from_prompt(self.load_system_prompt())

    @property
    def dimension_ids(self) -> tuple[str, ...]:
        return self._dimension_contract[0]

    @property
    def critical_dimensions(self) -> frozenset[str]:
        return self._dimension_contract[1]
