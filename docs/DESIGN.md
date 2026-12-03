# Promptlings design (v0)

## Runtime
- Python ≥ 3.9, standard library only for the core. Pillow is optional (GIF export only).
- One shared state dir (`$PROMPTLINGS_HOME`, default `~/.promptlings/`) holds `state.json` (creature), `ledger.json` (usage), `arena.json` (arena) and `battles/`, so Claude Code and Codex share the same creature.
- `bin/promptlings` is a shell shim that runs `python3 -m promptlings` with `src/` on `PYTHONPATH`.

## Token usage scanning
- **Claude Code:** `~/.claude/projects/**/*.jsonl` assistant lines with `message.usage` and `message.model`.
  One message is logged once per content block, so dedupe on `(message.id, requestId)`. Skip `<synthetic>` models.
  Raw `input_tokens` is tiny because of caching, so use **input = input + cache_creation + cache_read**.
- **Codex:** `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`, `token_count` events (`last_token_usage`), with the model from `turn_context`. Check the exact fields before implementing.
- Totals go into a ledger of **daily buckets** `{date: {model: {input, output, cache_read, messages}}}`, with a byte offset per file.
  Claude Code deletes old logs, so the ledger must keep the totals itself.
- What counts: tokens from the hatch date onward, plus a one-time "nest egg" of the 14 days before hatching.
- Token goals **earn** skills automatically; the user **learns** them by choice (`promptlings learn`, the app's skill
  tree, or by telling the agent). Learning a skill is what opens the next tier of its branch. Levels stay automatic.

## Elements (type chart)
ember, tide, bloom, stone, volt, gale, plus the rare *glitch* element (×1.25 against everything).
Super effective ×1.6, resisted ×0.6, hopeless ×0.25 (for example, ember vs stone: "Fire Breath barely warms its granite hide").
- ember > bloom, gale; weak to tide, stone
- tide > ember, stone; weak to bloom, volt
- bloom > tide, stone; weak to ember, gale
- stone > ember, volt; weak to tide, bloom
- volt > tide, gale; ×0.25 against stone (grounded)
- gale > bloom, tide; weak to stone, volt

## Starters (original designs, 32×32 pixel sprites)
Emberkit (ember fox cub), Pebblop (stone armadillo), Drizzlet (tide axolotl), Mossnap (bloom turtle),
Sparkowl (volt owl), Gustail (gale ferret with a cloud tail).
Customization: name, primary/secondary/accent/eye colors, accessories (top hat, crown, beanie, wizard hat, glasses, scarf, bow tie).
The agent skill turns natural-language requests ("make it purple with a top hat") into `promptlings customize ...` flags.

## Skill tree
Each species has 3 branches × 3 tiers plus a capstone (10 nodes in total). Every node has: element, kind (attack/buff/heal/passive),
power, accuracy, effect (burn, stun, shield, drain, root, soak, dodge), prerequisite nodes, an optional **cosmetic mutation**
(spiky tail, flame mane, crystal armor, wings, leaf cape, lightning horns, bubble shell, halo), and **requirements**.
A requirement is a list of alternatives, so Claude-only and Codex-only users can both progress: `[{family, metric, threshold}, ...]`.
Model families are glob lists, e.g. opus=`claude-opus-*`, sonnet, haiku, gpt-codex=`gpt-*codex*`, gpt=`gpt-5*`, any=`*`.
A few exotic nodes require one specific family (for example, a Haiku-only quest).
Thresholds come from real usage (a heavy user produces ~90k output and ~9M input tokens per day):

| tier | output | input |
|---|---|---|
| T1 | 50k | 5M |
| T2 | 250k | 30M |
| T3 | 1M | 120M |
| capstone | 4M | 500M |

Level comes from weighted XP (`output + input/50`). Battle loadout: up to 4 active skills.

## Arena (coworkers, not public)
A pluggable transport: a **private team git repo** (access is controlled by the company's git host) or a **shared folder**.
Layout: `trainers/<handle>.json`, `challenges/<id>.json`, `responses/<id>.json`, `battles/<id>.json`.
- Public card (fuzzy, so challenging is a gamble): species, element, visible cosmetics (which hint at unlocked skills), level *band*,
  W/L record, skill count, and a ±20% "power rumor".
- Commit–reveal: the challenge holds only `sha256(snapshot+salt)`. The defender sees only the fuzzy card, accepts, and reveals their own snapshot.
  The challenger must then reveal a snapshot that matches the commitment, or forfeit after a timeout.
  The seed is `sha256(salt_a+salt_b+id)`, so the battle is deterministic and both sides can verify the result. This is an honor system among coworkers.
- Result: winner form +1, loser form −1, clamped to [−5, +10], each point = ±2% stats. Win streaks earn a crown cosmetic.
- Practice battles against wild creatures (`promptlings wild`) never change form.

## Battle engine and "video"
Turn-based and deterministic (`random.Random(seed)`). Speed decides turn order. The AI picks skills weighted by type effectiveness.
A battle lasts at most 20 rounds, then the higher HP% wins. Output is an event log with flavor commentary.
Replay: a self-contained HTML canvas animation with element particle effects, HP bars, damage numbers and a commentary ticker,
plus a **"Download video" button** (canvas `captureStream` + `MediaRecorder` gives .webm, no ffmpeg needed). Optional GIF export via Pillow.

## Rendering creatures
ANSI half-block truecolor for real terminals, an emoji-square grid for agent chat output (works in Claude Code and Codex markdown),
and an SVG/HTML card.

## CLI
`status, species, hatch, customize, show, tree, usage, scan, loadout, wild, arena {setup,sync,list,scout,inbox,history},
challenge, accept, decline, replay, hook session-start, statusline`.

## Packaging
- Claude Code: `.claude-plugin/plugin.json` + `marketplace.json` (the repo is its own marketplace), `commands/`, `skills/promptlings/SKILL.md`,
  `hooks/hooks.json` (SessionStart: scan usage, announce new unlocks and incoming challenges).
- Codex (CLI + VS Code share `~/.codex`): an install script links the same SKILL.md (and prompts, if supported) into the Codex skill dirs.
  Check the current Codex extension points before implementing.

## Work split (planned)
1. Content/data: elements, species, skill trees (manager). 2. Usage + state + CLI. 3. Battle + arena.
4. Rendering (sprites, ANSI/emoji/SVG, HTML replay). 5. Packaging, docs, tests.

## Verified Claude Code plugin facts (code.claude.com docs)
- `plugin.json` requires only `name`. `marketplace.json` requires `name`, `owner.name`, and `plugins[{name, source:"./"}]`. Validate with `claude plugin validate .`.
- Plugin `bin/` is put on the Bash tool's PATH, so ship `bin/promptlings` and skills can call `promptlings ...` directly. `${CLAUDE_PLUGIN_ROOT}` is substituted in skill and command bodies.
- Prefer `skills/<name>/SKILL.md` over `commands/`. Both are namespaced as `/promptlings:<name>`. Inline `` !`cmd` `` works in skills.
- `hooks/hooks.json` is `{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"...","timeout":10}]}]}}`. SessionStart stdout goes into Claude's context. `systemMessage` is shown to the user, but that still needs checking.
- Plugins can't contribute a statusline, so document a user `statusLine` setting that calls `promptlings statusline`.
