---
name: onboarding
description: First-run setup of the user's Promptling. Pick a starter, name it, describe its look in free text, paint details, then seal it. Use when the hook context says PROMPTLINGS ONBOARDING, after a reset, or when the user has no Promptling yet.
user-invocable: false
---

# Promptlings: onboarding

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

Tool output is often collapsed in the UI, so **copy any sprite or table the user should see into your reply**, inside a fenced code block so emoji pixels stay aligned.

The look is chosen **once**. After `promptlings seal` it is final, and only `promptlings reset` (the **reset** skill) starts over. Keep the whole flow quick and playful (a minute or two), then get back to what the user originally asked.

## 1. Pick a starter

Run `promptlings species --emoji`. In Claude Code, ask with AskUserQuestion. It allows at most 4 options per question, so split the starters across two questions: Emberkit, Pebblop and Drizzlet, plus "Show the others"; then Mossnap, Sparkowl and Gustail. Put each starter's emoji sprite in the option `preview` and its element and one-liner in the description. Elsewhere, paste the sprites in a code block and ask in chat.

Always allow "Not now" (just continue with the user's request; it will be offered again next session). If they never want it, run `promptlings onboarding --never`.

Element cheat sheet: ember > bloom/gale, tide > ember/stone, bloom > tide/stone, stone > ember/volt, volt > tide/gale (but hopeless against stone), gale > bloom/tide.

## 2. Name it

Suggest three fitting names; the user can type their own. Then run `promptlings hatch <species> --name "<name>"`.

## 3. Describe the look (free text)

Ask how it should look in their own words. Offer "Keep the default look" and "Surprise me" too; for "Surprise me", invent a short description yourself. Pass the words through verbatim:

```
promptlings customize "<description>"
```

The CLI maps what it can onto presets (colors per body part, eye style, accessories, a name) and prints what it applied and what is **not covered by presets**. Explicit flags can be added in the same call and take precedence: `--primary` / `--secondary` / `--accent` / `--eyes-color` (hex or a color name), `--eyes round|sleepy|sparkle|fierce`, `--add` / `--remove` (`tophat beanie wizard_hat party_hat bow glasses sunglasses monocle scarf bowtie bandana`, one per slot).

### Paint what presets can't express

For uncovered details (a scar, freckles, a mustache, stripes, a heart on the belly…):

1. Run `promptlings show --format grid` to get the 32×32 sprite with coordinates and a color legend.
2. Apply pixels: `promptlings customize --paint "x,y=#rrggbb x1-x2,y1-y2=#rrggbb x,y=none"` (`none` erases a pixel). `--clear-paint` starts over.
3. Keep it readable: at most 256 pixels, contrasting colors, and keep the silhouette intact. Check the grid again and fix mistakes.

Mutations (spiky tails, wings, crystal armor, crowns) can't be painted on as real abilities. They are earned through the skill tree.

## 4. Lock it in

Show it with `promptlings show --format emoji` in a code block and ask "Lock it in?" with the options **Lock it in** or **Change something**. Repeat step 3 until they're happy, then run `promptlings seal`. Briefly mention that it levels up from their token usage (`/promptlings:skill-tree`) and can fight coworkers (`/promptlings:arena`).
