"""Model families used by skill requirements.

A family is a list of case-insensitive glob patterns matched against model ids
as they appear in Claude Code / Codex logs. One model may belong to several
families (e.g. claude-opus-5-5 is in "opus", "claude" and "any").
"""

from __future__ import annotations

from fnmatch import fnmatchcase

FAMILIES: dict[str, tuple[str, ...]] = {
    "opus": ("claude-opus-*", "*opus*"),
    "sonnet": ("claude-sonnet-*", "*sonnet*"),
    "haiku": ("claude-haiku-*", "*haiku*"),
    "fable": ("claude-fable-*", "*fable*"),
    "claude": ("claude-*",),
    "codex": ("*codex*",),
    "openai": ("gpt-*", "o[0-9]*", "codex-*", "*codex*"),
    "any": ("*",),
}

FAMILY_LABELS = {
    "opus": "Claude Opus", "sonnet": "Claude Sonnet", "haiku": "Claude Haiku",
    "fable": "Claude Fable", "claude": "any Claude model", "codex": "Codex models",
    "openai": "OpenAI / Codex models", "any": "any model",
}

# Log entries for these pseudo-models are ignored entirely.
IGNORED_MODELS = {"<synthetic>", "", None}


def in_family(model: str, family: str) -> bool:
    m = (model or "").lower()
    return any(fnmatchcase(m, pat) for pat in FAMILIES[family])
