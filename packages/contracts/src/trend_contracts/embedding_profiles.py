"""Named embedding profiles shared by the processor and the server (plan v0.8 section 3.18).

A profile pins everything that changes the vectors of an encoder: model, revision, instruction prompt and
token limit. Runs select a profile by name, so a model is never typed by hand and a series never mixes
encoders. The list lives in `embedding_profiles.json` next to this module; the server keeps a byte-identical
copy for its configuration form.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from types import MappingProxyType

PROFILES_FILE = "embedding_profiles.json"


@dataclass(frozen=True)
class EmbeddingProfile:
    """One selectable encoder configuration.

    Attributes:
        name: Profile name used in run parameters, e.g. `e5-large`.
        label: Human-readable model name shown in the dashboard.
        model: Hugging Face model ID.
        revision: Pinned model commit hash.
        prompt: Instruction prefix; empty for models that need none.
        max_seq_length: Token limit applied by the encoder.
        trust_remote_code: Whether the model needs custom code from its repository; does not change vectors.
    """

    name: str
    label: str
    model: str
    revision: str
    prompt: str
    max_seq_length: int
    trust_remote_code: bool = False


@dataclass(frozen=True)
class EmbeddingProfiles:
    """The profile catalogue.

    Attributes:
        default: Name of the profile used when a run selects none.
        profiles: Profiles by name.
    """

    default: str
    profiles: Mapping[str, EmbeddingProfile]

    def get(self, name: str | None) -> EmbeddingProfile:
        """Return a profile by name, or the default profile for None or an empty name.

        Args:
            name: Profile name from run parameters.

        Returns:
            The profile.

        Raises:
            KeyError: The name is not in the catalogue.
        """

        key = name or self.default
        if key not in self.profiles:
            raise KeyError(f"unknown embedding profile {key!r}; known: {', '.join(sorted(self.profiles))}")
        return self.profiles[key]


def parse_profiles(document: Mapping[str, object]) -> EmbeddingProfiles:
    """Validate and build a catalogue from its JSON document.

    Args:
        document: Parsed `embedding_profiles.json`.

    Returns:
        The catalogue.

    Raises:
        ValueError: A field is missing or invalid, or the default profile does not exist.
    """

    raw = document.get("profiles")
    if not isinstance(raw, Mapping) or not raw:
        raise ValueError("embedding profiles: `profiles` must be a non-empty object")
    profiles = {}
    for name, entry in raw.items():
        if not isinstance(entry, Mapping):
            raise ValueError(f"embedding profile {name!r} must be an object")
        for key in ("label", "model", "revision"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                raise ValueError(f"embedding profile {name!r}: `{key}` must be a non-empty string")
        prompt, limit, remote = entry.get("prompt", ""), entry.get("max_seq_length"), entry.get("trust_remote_code", False)
        if not isinstance(prompt, str):
            raise ValueError(f"embedding profile {name!r}: `prompt` must be a string")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError(f"embedding profile {name!r}: `max_seq_length` must be a positive integer")
        if not isinstance(remote, bool):
            raise ValueError(f"embedding profile {name!r}: `trust_remote_code` must be a boolean")
        profiles[name] = EmbeddingProfile(name=name, label=entry["label"], model=entry["model"], revision=entry["revision"],
                                          prompt=prompt, max_seq_length=limit, trust_remote_code=remote)
    default = document.get("default")
    if default not in profiles:
        raise ValueError(f"embedding profiles: default {default!r} is not a defined profile")
    return EmbeddingProfiles(default=default, profiles=MappingProxyType(profiles))


@cache
def load_profiles() -> EmbeddingProfiles:
    """Load the catalogue shipped with this package; read once per process.

    Returns:
        The catalogue.

    Raises:
        ValueError: The shipped file is invalid.
    """

    text = resources.files("trend_contracts").joinpath(PROFILES_FILE).read_text(encoding="utf-8")
    return parse_profiles(json.loads(text))
