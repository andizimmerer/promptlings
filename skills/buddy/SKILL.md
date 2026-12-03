---
name: buddy
description: Show the user's Promptling (pixel-art companion that grows with token usage), its level, stats, token usage per model and next skill unlocks, or open the Promptlings app (GUI, also on a phone). Use when the user asks about their Promptling, buddy, pet, creature, token usage progress, the app, or says "show my promptling".
---

# Promptlings: show your buddy

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

**Art:** in Claude Code, a Promptlings hook draws the creature in color when you run plain `promptlings show` (and after `promptlings learn <skill>`), so never paste sprites yourself. `hatch`, `customize` and `seal` draw nothing: after a series of changes, run `promptlings show` once so the user sees only the finished look. In other agents, paste the output of `promptlings show --format emoji` inside a fenced code block. Tables and text output are often collapsed in the UI, so copy what matters into your reply.

## Steps

1. Run `promptlings status`. If no creature has hatched yet, run the **onboarding** skill.
2. Run `promptlings show` (the hook displays it in color).
3. Summarize: name, species and element, level, record, and the 1–3 closest skill unlocks with their progress (which model, which metric, how far).
4. If the user asks about raw usage, run `promptlings usage` (add `--days N` for a window).
5. Offer `promptlings show --format html` for a crisp card (it prints a file path the user can open in a browser).

## The app

If the user wants "the app", a GUI, to see it on their phone, to paint or to browse battles, run `promptlings gui` (it returns immediately and keeps running in the background). In Claude Code's terminal the hook shows the user the link and a QR code, so don't paste them again. In an IDE chat panel (VS Code) or any agent without hooks, give the link as a markdown link and copy the QR code from the output into a ```text code block. In IDE panels, prefer the app for showing the creature at all, since pixel art doesn't render there. It picks how a phone can reach it automatically (cloud dev box, Tailscale, local Wi-Fi or a temporary tunnel) and stops itself after 30 idle minutes.

Keep it playful and short. Never invent numbers; only report what the CLI printed.
