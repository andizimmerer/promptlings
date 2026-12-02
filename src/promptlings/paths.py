"""Filesystem locations, all overridable through environment variables."""

from __future__ import annotations

import os
from pathlib import Path


def home() -> Path:
    """Promptlings state dir: ``$PROMPTLINGS_HOME`` or ``~/.promptlings``."""
    env = os.environ.get("PROMPTLINGS_HOME")
    return Path(env).expanduser() if env else Path.home() / ".promptlings"


def claude_projects_dir() -> Path:
    """Claude Code transcripts: ``$CLAUDE_CONFIG_DIR/projects`` or ``~/.claude/projects``."""
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    base = Path(env).expanduser() if env else Path.home() / ".claude"
    return base / "projects"


def codex_home() -> Path:
    """Codex home: ``$CODEX_HOME`` or ``~/.codex``."""
    env = os.environ.get("CODEX_HOME")
    return Path(env).expanduser() if env else Path.home() / ".codex"


def codex_sessions_dir() -> Path:
    """Live Codex rollouts: ``<codex_home>/sessions``."""
    return codex_home() / "sessions"


def codex_archived_dir() -> Path:
    """Archived Codex rollouts: ``<codex_home>/archived_sessions``."""
    return codex_home() / "archived_sessions"
