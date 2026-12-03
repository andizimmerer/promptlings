---
name: reset
description: Release the user's Promptling and start over with a new starter, name and look. Use when the user wants to reset, restart, replace or re-hatch their Promptling, or change its (otherwise final) appearance.
---

# Promptlings: reset

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

**Art:** in Claude Code, a Promptlings hook draws the creature in color when you run plain `promptlings show` (and after `promptlings learn <skill>`), so never paste sprites yourself. `hatch`, `customize` and `seal` draw nothing: after a series of changes, run `promptlings show` once so the user sees only the finished look. In other agents, paste the output of `promptlings show --format emoji` inside a fenced code block. Tables and text output are often collapsed in the UI, so copy what matters into your reply.

1. Run `promptlings status` and tell the user what they'd lose: level and learned skills (they come back as upgrades to pick again, since token usage is recounted from the new hatch date with a 14-day nest egg), the battle record and form. Their token history and arena settings are kept.
2. Ask for confirmation (in Claude Code with AskUserQuestion: "Release <name>" / "Keep <name>"). Never reset without an explicit yes.
3. On yes, run `promptlings reset --yes`, then run the **onboarding** skill right away to hatch the new Promptling.
