#!/usr/bin/env python3
"""Install Promptlings for Codex without the plugin system.

The Codex VS Code extension does not load plugins, but it does read user skills
and hooks. This script:

* links each skill into ``~/.agents/skills/``,
* links the launcher to ``~/.local/bin/promptlings``,
* registers a SessionStart hook in ``$CODEX_HOME/hooks.json``.

Run it again to repair the install, or with ``--uninstall`` to remove everything.
Codex asks you to trust new hooks once (``/hooks`` in the CLI).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def skills_dir() -> Path:
    return Path.home() / ".agents" / "skills"


def bin_link() -> Path:
    return Path.home() / ".local" / "bin" / "promptlings"


def _link(target: Path, link: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        if link.is_symlink() and link.resolve() == target.resolve():
            return
        if not link.is_symlink():
            raise SystemExit(f"refusing to replace non-symlink {link}")
        link.unlink()
    link.symlink_to(target)
    print(f"linked {link} -> {target}")


def _unlink(target: Path, link: Path) -> None:
    if link.is_symlink() and link.resolve() == target.resolve():
        link.unlink()
        print(f"removed {link}")


def _load_hooks(path: Path) -> dict:
    if not path.exists():
        return {"hooks": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _is_ours(command: str) -> bool:
    return "promptlings" in command and "hook session-start" in command


def _without_ours(groups: list) -> list:
    kept = []
    for group in groups:
        handlers = [h for h in group.get("hooks", []) if not _is_ours(h.get("command", ""))]
        if handlers:
            kept.append({**group, "hooks": handlers})
    return kept


def set_hook(install: bool) -> None:
    path = codex_home() / "hooks.json"
    data = _load_hooks(path)
    events = data.setdefault("hooks", {})
    groups = _without_ours(events.get("SessionStart", []))
    if install:
        groups.append({
            "matcher": "startup|resume",
            "hooks": [{
                "type": "command",
                "command": f'"{ROOT / "bin" / "promptlings"}" hook session-start --format text',
                "statusMessage": "Waking up your Promptling",
                "timeout": 10,
            }],
        })
    if groups:
        events["SessionStart"] = groups
    else:
        events.pop("SessionStart", None)
    _write_json(path, data)
    print(f"{'registered' if install else 'removed'} SessionStart hook in {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--no-hook", action="store_true", help="skip the SessionStart hook")
    args = parser.parse_args()

    skills = sorted(p for p in (ROOT / "skills").iterdir() if (p / "SKILL.md").exists())
    for skill in skills:
        link = skills_dir() / f"promptlings-{skill.name}"
        (_unlink if args.uninstall else _link)(skill, link)
    launcher = ROOT / "bin" / "promptlings"
    (_unlink if args.uninstall else _link)(launcher, bin_link())
    if args.uninstall or not args.no_hook:
        set_hook(install=not args.uninstall)
    if not args.uninstall:
        print("\nDone. Restart Codex, run /hooks once to trust the hook, then ask: \"show my promptling\".")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
