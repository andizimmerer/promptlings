---
name: customize
description: Customize the appearance and name of the user's Promptling (colors, eye style, hats, glasses, scarves). Use when the user wants to rename their creature or change how it looks, e.g. "make my promptling purple with a top hat".
---

# Promptlings: customize appearance

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

Tool output is often collapsed in the UI, so **copy any sprite or table the user should see into your reply**, inside a fenced code block so emoji pixels stay aligned.

## Translate the request into flags

Run `promptlings customize --help` to confirm the flags, then map the user's words:

- name: `--name "Blaze"`
- colors (hex like `#8e5cd9` or a named color: red, orange, yellow, gold, green, teal, cyan, blue, navy, purple, violet, pink, magenta, brown, tan, white, silver, gray, black, mint, lavender, peach, crimson): `--primary` (main body), `--secondary` (belly/markings), `--accent` (details), `--eyes-color`
- eye style: `--eyes round|sleepy|sparkle|fierce`
- accessories (one per slot; a new one replaces the old): head `tophat beanie wizard_hat party_hat bow`, face `glasses sunglasses monocle`, neck `scarf bowtie bandana`. Add with `--add X`, remove with `--remove X` (repeatable).
- start over: `--reset`

Pick the closest supported option for vague wishes ("spooky" → black primary, fierce eyes) and say what you chose. Mutations such as spiky tails, wings, crystal armor and crowns cannot be bought; they are earned by unlocking skills (see the **skill-tree** skill).

## Then

Run the command, then `promptlings show --format emoji` and paste the result.
