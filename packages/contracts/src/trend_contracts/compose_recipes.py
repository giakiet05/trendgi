"""Named compose recipes shared by the processor and the server (plan v0.8 section 3.19, ADR-0035).

A recipe decides which cleaned content parts of a document are joined into the text Processing embeds,
how many characters each part and the whole text may take, and an optional similarity gate for
transcript and OCR. Cleaning itself is fixed by the preprocessing version; recipes only choose and cut.
The list lives in `compose_recipes.json` next to this module; the server keeps a byte-identical copy.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from types import MappingProxyType

RECIPES_FILE = "compose_recipes.json"
PART_NAMES = ("title", "text", "transcript", "ocr", "tags")
GATEABLE_PARTS = frozenset({"transcript", "ocr"})


@dataclass(frozen=True)
class Gate:
    """Similarity gate for long, noisy parts.

    Attributes:
        parts: Parts the gate applies to (`transcript`, `ocr`).
        tau: Minimum cosine between the part and the rest of the document.
        min_head_chars: Below this many characters of the rest, the part is kept without checking.
    """

    parts: tuple[str, ...]
    tau: float
    min_head_chars: int


@dataclass(frozen=True)
class ComposeRecipe:
    """How one run composes its embedding text from document parts.

    Attributes:
        name: Recipe name used in run parameters, e.g. `v3`.
        label: Human-readable description.
        parts: Included parts in output order.
        part_chars: Character cap per part; absent means no cap.
        total_chars: Character budget of the whole text; None means none.
        gate: Optional similarity gate.
    """

    name: str
    label: str
    parts: tuple[str, ...]
    part_chars: Mapping[str, int]
    total_chars: int | None
    gate: Gate | None = None


@dataclass(frozen=True)
class ComposeRecipes:
    """The recipe catalogue.

    Attributes:
        default: Name of the recipe used when a run selects none.
        recipes: Recipes by name.
    """

    default: str
    recipes: Mapping[str, ComposeRecipe]

    def get(self, name: str | None) -> ComposeRecipe:
        """Return a recipe by name, or the default for None or an empty name.

        Raises:
            KeyError: The name is not in the catalogue.
        """

        key = name or self.default
        if key not in self.recipes:
            raise KeyError(f"unknown compose recipe {key!r}; known: {', '.join(sorted(self.recipes))}")
        return self.recipes[key]


def parse_recipes(document: Mapping[str, object]) -> ComposeRecipes:
    """Validate and build a catalogue from its JSON document.

    Args:
        document: Parsed `compose_recipes.json`.

    Returns:
        The catalogue.

    Raises:
        ValueError: A recipe names an unknown part, an invalid cap or gate, or the default is undefined.
    """

    recipes: dict[str, ComposeRecipe] = {}
    for name, raw in dict(document.get("recipes") or {}).items():
        parts = tuple(raw["parts"])
        if not parts or any(part not in PART_NAMES for part in parts) or len(set(parts)) != len(parts):
            raise ValueError(f"compose recipe {name!r} has invalid parts {parts}")
        caps = {part: int(value) for part, value in dict(raw.get("part_chars") or {}).items()}
        if any(part not in parts or value < 1 for part, value in caps.items()):
            raise ValueError(f"compose recipe {name!r} has invalid part_chars {caps}")
        total = raw.get("total_chars")
        if total is not None and int(total) < 1:
            raise ValueError(f"compose recipe {name!r} has invalid total_chars {total}")
        gate = None
        if raw.get("gate"):
            gate_parts = tuple(raw["gate"]["parts"])
            tau = float(raw["gate"]["tau"])
            if not gate_parts or not set(gate_parts) <= GATEABLE_PARTS or not -1 <= tau <= 1:
                raise ValueError(f"compose recipe {name!r} has an invalid gate")
            gate = Gate(gate_parts, tau, int(raw["gate"].get("min_head_chars", 0)))
        recipes[name] = ComposeRecipe(name, str(raw.get("label") or name), parts, MappingProxyType(caps),
                                      None if total is None else int(total), gate)
    default = str(document.get("default") or "")
    if default not in recipes:
        raise ValueError(f"compose recipes: default {default!r} is not defined")
    return ComposeRecipes(default, MappingProxyType(recipes))


@cache
def load_recipes() -> ComposeRecipes:
    """Return the shipped catalogue (read once).

    Raises:
        ValueError: The shipped file is invalid (a build defect).
    """

    text = resources.files("trend_contracts").joinpath(RECIPES_FILE).read_text(encoding="utf-8")
    return parse_recipes(json.loads(text))
