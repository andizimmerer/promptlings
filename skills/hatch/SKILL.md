---
name: hatch
description: Hatch (choose) a new Promptling starter creature and name it. Use when the user wants to start Promptlings, pick or switch their starter animal, or has no creature yet.
---

# Promptlings: hatch a starter

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

Tool output is often collapsed in the UI, so **copy any sprite or table the user should see into your reply**, inside a fenced code block so emoji pixels stay aligned.

## Steps

1. Run `promptlings species` and present the six starters (name, element, one-line personality, base stats). Paste a sprite preview for each one the user is curious about: `promptlings show --species <id> --format emoji`.
2. Explain the elements briefly: ember > bloom/gale, tide > ember/stone, bloom > tide/stone, stone > ember/volt/gale, volt > tide/gale (but useless against stone), gale > bloom.
3. Ask which starter they want and what to name it (suggest 2–3 fitting names if they have none).
4. Run `promptlings hatch <species> --name "<name>"`. If a creature already exists, the CLI refuses. Only add `--force` after the user explicitly confirms they want to release their current creature (its progress cannot be recovered).
5. Show the new creature (`promptlings show --format emoji`) and mention they can customize it with the **customize** skill.
