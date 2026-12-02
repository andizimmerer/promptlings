---
name: customize
description: Customize the appearance and name of the user's Promptling (colors, eye style, hats, glasses, scarves). Use when the user wants to rename their creature or change how it looks, e.g. "make my promptling purple with a top hat".
---

# Promptlings: customize appearance

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

Tool output is often collapsed in the UI, so **copy any sprite or table the user should see into your reply**, inside a fenced code block so emoji pixels stay aligned.

## 1. Pass the user's words through as-is

Any description is accepted. Run:

```
promptlings customize "<the user's description, verbatim>"
```

The CLI saves the description (coworkers see it on the arena card) and maps whatever it can onto presets: colors per body part, eye style, accessories, and a name ("named Sir Puff"). It prints what it applied and which details are **not covered by presets**.

You can add explicit flags in the same call when you know better than the parser; flags win:
`--name`, `--primary` / `--secondary` / `--accent` / `--eyes-color` (hex or a color name), `--eyes round|sleepy|sparkle|fierce`, `--add` / `--remove` with an accessory (`tophat beanie wizard_hat party_hat bow glasses sunglasses monocle scarf bowtie bandana`, one per slot), `--reset`.

## 2. Paint what presets can't express

For uncovered details (a scar, freckles, a mustache, stripes, a heart on the belly, a missing ear…):

1. Run `promptlings show --format grid`. It prints the 32×32 sprite with x/y coordinates and a color legend.
2. Design the change as pixels and apply it:
   `promptlings customize --paint "x,y=#rrggbb x1-x2,y1-y2=#rrggbb x,y=none"`
   (`none` erases a pixel). Paint accumulates across calls; `--clear-paint` starts over.
3. Keep it small and readable at 32×32: at most 256 pixels in total, choose colors that contrast with the body, and don't destroy the silhouette. Check the result with the grid again and fix mistakes.

If something truly can't be drawn at this size, say so and offer the closest version.

Mutations such as spiky tails, wings, crystal armor and crowns can't be painted on as real abilities. They are earned by unlocking skills (see the **skill-tree** skill).

## 3. Show it

Run `promptlings show --format emoji` and paste the result in a code block.
