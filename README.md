# Promptlings

Pixel-art companion creatures for **Claude Code** and **Codex** (CLI and VS Code) that grow with your token usage.

- **Hatch** one of six original starters and make it yours: name, colors, eyes, hats, glasses, scarves.
- **Level up** from the tokens you already spend. Promptlings reads the session logs Claude Code and Codex write locally.
- **Unlock skills** by hitting token goals on specific models (e.g. *Fire Breath*: 50k output tokens on Claude Opus or an OpenAI/Codex model). Some skills change your creature's look: spiky tails, wings, crystal armor…
- **Challenge coworkers.** You only see a fuzzy card of their creature (a level range, a ±20% power rumor), so every fight is a gamble. Type matchups matter: Fire Breath barely warms a stone creature. Winners get a little stronger, losers a little weaker, and both sides get an animated battle replay.

Everything runs locally with Python 3.9+ and no dependencies. Pillow is optional, for GIF export only.

## Install

Your creature lives in `~/.promptlings/`, which every agent shares. Install Promptlings in each tool you use and you get **the same creature everywhere**, fed by the tokens of all of them.

### Claude Code (terminal)

```
/plugin marketplace add andizimmerer/promptlings
/plugin install promptlings@promptlings
```

Restart Claude Code. The plugin adds:

- slash commands `/promptlings:buddy`, `/promptlings:hatch`, `/promptlings:customize`, `/promptlings:skill-tree`, `/promptlings:arena`
- a `promptlings` command for Claude's shell
- hooks that tell you about new skills and challenges

### Codex CLI and the Codex VS Code extension

The VS Code extension doesn't load plugins, so use the installer. It works for both the CLI and VS Code, because they share `~/.codex`:

```sh
git clone https://github.com/andizimmerer/promptlings.git ~/promptlings
python3 ~/promptlings/scripts/install_codex.py
```

This links the skills into `~/.agents/skills/`, puts `promptlings` in `~/.local/bin/`, and registers two hooks in `~/.codex/hooks.json`. Then restart Codex and run `/hooks` once to trust the hooks. Invoke a skill with `$buddy`, `$arena`, … or just ask ("show my promptling").

To update, `git pull` in the clone. To remove everything: `python3 ~/promptlings/scripts/install_codex.py --uninstall`.

> Codex CLI users can also install it as a plugin (`codex plugin marketplace add andizimmerer/promptlings`, then `/plugins`). The installer above is the option that also covers VS Code.

### Plain terminal

`~/promptlings/bin/promptlings` (or `promptlings` once the Codex installer has linked it) is the full CLI. Try `promptlings --help`.

## Get started

Ask your agent "show me the Promptlings starters", or run:

```sh
promptlings species                    # the six starters
promptlings hatch emberkit --name Blaze
promptlings customize --primary purple --add tophat --eyes sparkle
promptlings show                       # your creature in the terminal
promptlings tree                       # skill tree with progress per model
promptlings wild                       # practice battle, no stakes
```

Your creature starts with a 14-day "nest egg" of recent usage, so it doesn't hatch at level 1.

## Play with your coworkers

The arena is a meeting point your team already controls. Nothing is published to the internet, and access is whatever your git host or file share allows.

**1. One person creates the arena.** Make an **empty private repo**, e.g. `yourco/promptlings-arena` on GitHub, GitLab or Bitbucket, and give your teammates access.

**2. Everyone connects once.** Use your own handle:

```sh
promptlings arena setup --git git@github.com:yourco/promptlings-arena.git --handle andi
```

Or tell your agent: *"set up the Promptlings arena with git@github.com:yourco/promptlings-arena.git"*. It uses your normal git credentials.

*No git? Use any shared folder instead:* `promptlings arena setup --dir /path/to/team-share/promptlings-arena`.

**3. Play.** After setup everything syncs **automatically** in the background, every 5 minutes while you work (`--sync-interval SECONDS` changes this).

- *"Who's in the arena?"* runs `promptlings arena list` and `promptlings arena scout <handle>`.
- *"Challenge mira"* runs `promptlings challenge mira -m "your rock is mid"`.
- When someone challenges you, your agent pops up a question: **Accept / Decline / Decide later**.
- When the fight resolves, both of you are told the result and get a replay: `promptlings replay <id> --open`. It plays in the browser and has a "Download video" button.

### How a challenge stays fair (and a gamble)

1. Your card in the arena is deliberately fuzzy. It shows the species, element, visible mutations, a level range, your record, and a power rumor that can be off by ±20%.
2. When you challenge someone, your exact creature is sealed with a hash (commit–reveal). You can't swap in a stronger one later.
3. The defender decides by looking only at your fuzzy card. Accepting reveals their creature.
4. Your Promptling then reveals yours automatically. Anyone can check it against the hash, and the battle is computed the same way on both machines.
5. Win: form +1 (+2% stats, up to +10). Lose: form −1 (down to −5). Three wins in a row earn a crown; a loss earns a bandage.

Unanswered challenges expire after 7 days. A challenger who never reveals forfeits after 3 days. Token counts come from each person's own machine, so this is a game for coworkers who trust each other, not an anti-cheat system.

## How it works with each agent

| | Claude Code | Codex CLI | Codex in VS Code |
|---|---|---|---|
| Install | plugin (`/plugin install`) | `install_codex.py` (or plugin) | `install_codex.py` |
| Commands | `/promptlings:<skill>` or plain language | `$<skill>` or plain language | `$<skill>` or plain language |
| Token usage read from | `~/.claude/projects/` | `~/.codex/sessions/` | `~/.codex/sessions/` |
| New-skill and challenge notices | SessionStart + UserPromptSubmit hooks | same hooks (trust them via `/hooks`) | same hooks |
| Challenge popup | native question dialog | the agent asks in chat | the agent asks in chat |
| Creature and arena state | `~/.promptlings/` (shared) | `~/.promptlings/` (shared) | `~/.promptlings/` (shared) |

Promptlings scans **all** local logs every time, whichever agent is running. Opus tokens spent in Claude Code and Codex tokens spent in VS Code all feed the same creature. The scan is incremental and takes milliseconds. Counts survive Claude Code deleting old logs, because totals are kept in `~/.promptlings/ledger.json`.

Optional status line for Claude Code, in `~/.claude/settings.json`:

```json
{ "statusLine": { "type": "command", "command": "~/promptlings/bin/promptlings statusline" } }
```

## Development

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

- `docs/DESIGN.md`: game design and decisions.
- `docs/CONTRACTS.md`: internal module interfaces.
- `src/promptlings/content.py`: species, skill trees and unlock thresholds.

## License

MIT
