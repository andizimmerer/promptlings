---
name: buddy
description: Show the user's Promptling (pixel-art companion that grows with token usage), its level, stats, token usage per model and next skill unlocks. Use when the user asks about their Promptling, buddy, pet, creature, token usage progress, or says "show my promptling".
---

# Promptlings: show your buddy

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

Tool output is often collapsed in the UI, so **copy any sprite or table the user should see into your reply**, inside a fenced code block so emoji pixels stay aligned.

## Steps

1. Run `promptlings status`. If it says no creature has hatched yet, switch to the **hatch** skill.
2. Run `promptlings show --format emoji` and paste the sprite.
3. Summarize: name, species and element, level, record, and the 1–3 closest skill unlocks with their progress (which model, which metric, how far).
4. If the user asks about raw usage, run `promptlings usage` (add `--days N` for a window).
5. Offer `promptlings show --format html` for a crisp card (it prints a file path the user can open in a browser).

Keep it playful and short. Never invent numbers; only report what the CLI printed.
