# Internal contracts

All code is Python ≥ 3.9 (use `from __future__ import annotations`), **standard library only**.
The one exception is Pillow, which is optional and imported lazily for GIF export only.
Tests use `unittest`, so `python3 -m unittest discover -s tests` must pass. Tests never touch the real `~/.claude`, `~/.codex` or `~/.promptlings`.

## Paths (`promptlings/paths.py`)
- `home()`: `$PROMPTLINGS_HOME`, or `~/.promptlings`.
- `claude_projects_dir()`: `$CLAUDE_CONFIG_DIR/projects`, or `~/.claude/projects`.
- `codex_sessions_dir()`: `$CODEX_HOME/sessions`, or `~/.codex/sessions`.

## Content (`promptlings/content.py`, owned by the manager)
`SPECIES`, `Skill`, `Species`, `ACCESSORIES`, `EYE_STYLES`, `MUTATIONS`, `BADGES` and `NAMED_COLORS`, plus `elements.effectiveness()` and `models.in_family()`.

## Appearance dict
```json
{"species": "emberkit",
 "palette": {"primary": "#hex", "secondary": "#hex", "accent": "#hex", "eyes": "#hex"},
 "eyes": "round", "accessories": ["tophat", "scarf"],
 "mutations": ["spiky_tail"], "badges": ["champion_crown"],
 "description": "free text, max 280 chars",
 "paint": {"x,y": "#rrggbb" | null}}
```
- `paint` is a pixel overlay on the 32×32 canvas, applied after accessories and before badges. `null` erases a pixel. At most 256 entries.
- Appearances from coworkers are untrusted. Renderers ignore malformed data and never raise.

## Battle snapshot (`battle.snapshot` is built by `state`; the engine consumes it)
```json
{"trainer": "handle", "name": "Blaze", "species": "emberkit", "element": "ember", "level": 12, "form": 1,
 "stats": {"hp": 210, "atk": 98, "def": 64, "spd": 92},
 "skills": [Skill.battle_dict(), ...],   // loadout of ≤4 active (attack/buff/heal) skills
 "passives": [Skill.battle_dict(), ...], // all unlocked passives
 "appearance": {...}, "content_version": 1}
```
- Stat formula: `stat = round(base * (1 + 0.04*(level-1)) * (1 + 0.02*form))`, with HP also multiplied by 2.5.
- Level: `xp = output + input // 50` over the counted window, then `level = min(50, 1 + int((xp / 5000) ** 0.4))`.
- Form is in [-5, +10]. A win adds 1 and a loss subtracts 1.

## Battle (`promptlings/battle.py`)
`simulate(a: dict, b: dict, seed: str) -> dict` is pure and deterministic. It uses `random.Random(int(sha256(seed)))` only.
It returns:
```json
{"seed": "...", "winner": "a"|"b", "rounds": 7, "a": snapshot, "b": snapshot,
 "events": [ {"round": 1, "type": "intro|move|status|faint|end", "actor": "a"|"b"|null,
              "target": "a"|"b"|null, "skill": "id"|null, "skill_name": str|null,
              "element": str|null, "kind": str|null, "hit": bool, "damage": int, "heal": int,
              "effectiveness": float, "crit": bool, "status": str|null,   // comma-separated effects that actually landed
              "hp": {"a": int, "b": int}, "shield": {"a": int, "b": int}, "text": "commentary"} ]}
```
- Effects are documented in `content.py`. A `first_strike` key inside an *attack's* effect means it is a priority move.
- Commentary uses `elements.MATCHUP_FLAVOR`, so a fire attack against stone produces a line like "Fire Breath barely warms the granite hide… (×0.25)".

## Rendering (`promptlings/sprites.py`, `promptlings/render/`)
- `sprites.compose(appearance) -> list[list[str|None]]` returns a square grid of hex colors (or `None` for transparent). Use a 32×32 canvas so mutations and accessories fit.
- `render.ansi.render(appearance) -> str` produces truecolor half-blocks.
- `render.grid.render(appearance) -> str` draws a coordinate grid with a color legend, for agents designing paint. `render.emoji.render(appearance) -> str` produces colored emoji squares, nearest-color quantized and downsampled to ≤16 wide, for agent chat.
- `render.svg.card(appearance, info: dict) -> str` produces a standalone SVG creature card. `info` contains name, species name, level, element, record, skills.
- `render.replay.html(battle: dict) -> str` produces a self-contained animated HTML battle replay with a canvas, per-element particle effects, HP bars, damage numbers, commentary, a winner screen, and a "Download video" button (MediaRecorder to .webm).
- `render.gif.write(battle, path)` raises `RuntimeError` if Pillow is missing.
