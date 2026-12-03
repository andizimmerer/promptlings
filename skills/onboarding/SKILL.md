---
name: onboarding
description: First-run setup of the user's Promptling. Pick a starter, name it, describe its look in free text, paint details, then seal it. Use when the hook context says PROMPTLINGS ONBOARDING, after a reset, or when the user has no Promptling yet.
user-invocable: false
---

# Promptlings: onboarding

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

**Art:** in Claude Code, a Promptlings hook draws the creature in color when you run plain `promptlings show` (and after `promptlings learn <skill>`), so never paste sprites yourself. `hatch`, `customize` and `seal` draw nothing: after a series of changes, run `promptlings show` once so the user sees only the finished look. In other agents, paste the output of `promptlings show --format emoji` inside a fenced code block. Tables and text output are often collapsed in the UI, so copy what matters into your reply.

**In an IDE chat panel** (VS Code extensions of Codex or Claude Code), where pixel art can't show, or when the hook context says "IDE": don't run the steps below in chat. Run `promptlings gui` (it opens the app at the hatching screen in the browser and prints a link and a QR code), then reply with one short sentence, the link as a markdown link, and the QR code copied exactly into a ```text code block for phones. The app handles picking, naming, the look and the first upgrades.

The look is chosen **once**. After `promptlings seal` it is final, and only `promptlings reset` (the **reset** skill) starts over. Keep the whole flow quick and playful (a minute or two), then get back to what the user originally asked.

## 1. Pick a starter

In Claude Code the prompt hook has already shown all six starters as colored art the moment the user wrote their first message, so **ask right away**, with no preamble and no reading first. Use AskUserQuestion, which allows at most 4 options: three starters plus "Show the other 3", then the other three. Put the element and a few words in each description, and **no previews or art** (they are slow to write and the user already sees the colors). In other agents, paste `promptlings species --emoji` in a code block and ask in chat.

The starters: Emberkit (ember fox cub), Pebblop (stone armadillo), Drizzlet (tide axolotl), Mossnap (bloom turtle), Sparkowl (volt owlet), Gustail (gale ferret on a cloud).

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

When all `customize` / paint calls are done, run plain `promptlings show` **once**: the hook draws the finished look in color (elsewhere: paste `promptlings show --format emoji` in a code block). Don't show intermediate steps. Ask "Lock it in?" with the options **Lock it in** or **Change something**. Repeat step 3 until they're happy, then run `promptlings seal`.

## 5. First upgrades (the user chooses)

Tokens from the 14 days before hatching count, so `seal` often reports skills that are already **earned but not learned**. Learning them is the user's reward, so never pick for them: ask which one to learn first (options: the ready skills with their kind and a few words, plus "Later"), run `promptlings learn <id>`, and say the rest wait in `promptlings learn` or the app's skill tree. Briefly mention that it levels up from their token usage (`/promptlings:skill-tree`) and can fight coworkers (`/promptlings:arena`).
