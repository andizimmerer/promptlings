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

- slash commands `/promptlings:buddy`, `/promptlings:skill-tree`, `/promptlings:arena` and `/promptlings:reset`
- a `promptlings` command for Claude's shell
- hooks that tell you about new skills and challenges

**Updating:** run `/plugin`, open **Installed**, select promptlings and choose **Update now**, then `/reload-plugins` (or restart). From a shell: `claude plugin update promptlings@promptlings`. For automatic updates, open `/plugin` → **Marketplaces** → promptlings and turn on auto-update. It is off by default for third-party marketplaces.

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

Promptlings works on its own, too. Make the command available in every shell:

- **Claude Code plugin users:** ask Claude to run `promptlings link`, or type `! promptlings link`.
- **Codex installer users:** it's already linked.
- **From a clone:** `~/promptlings/bin/promptlings link`.

Then just type **`promptlings`**:

- **No creature yet:** a guided hatching wizard. Pick from a colored gallery, name it, describe its look, lock it in.
- **Otherwise:** your creature in colored pixel blocks, with its level, next unlock and what to try next.

```sh
promptlings                 # your creature (or hatch one, guided)
promptlings learn           # pick upgrades your tokens earned
promptlings tree            # skill tree and next unlocks
promptlings wild            # practice battle
promptlings fight mira      # challenge a coworker
promptlings inbox           # accept / decline challenges with one key
promptlings reset           # start over (asks first)
```

## Get started

There is nothing to set up by hand. The **first time you start a session** after installing, your agent hatches your Promptling with you:

1. **Pick a starter** from the six, shown with sprite previews.
2. **Name it.**
3. **Describe its look in your own words**: *"lavender with a red lightning scar, sleepy eyes and a tiny top hat"*. Presets cover colors, eyes and accessories. Anything else (scars, freckles, a mustache…) gets painted onto the sprite pixel by pixel: by the agent in a chat, and in the app or the terminal wizard by your local Claude Code or Codex CLI (`claude -p` with a small model and no tools, or `codex exec`). That takes a few seconds and uses a few tokens. `PROMPTLINGS_PAINTER=claude|codex|off` picks the painter, and `promptlings doctor --paint` shows which one was found and tries it. The Codex binary bundled with the VS Code extension is found too.
4. **Lock it in.** From then on it looks the way it looks.
5. **Pick your first upgrades.** Your last 14 days of prompting count, so you usually start with a few skills *earned*. Nothing is learned automatically: you choose which to learn, one at a time.

Say "Not now" and you'll be asked again next session. Changed your mind later? **`/promptlings:reset`** (or "reset my promptling") releases it and starts onboarding again. Your token history is kept, and a fresh creature starts with a 14-day "nest egg" of recent usage, so it rarely hatches at level 1 and usually has a few upgrades waiting.

After that, just ask: *"show my promptling"*, *"what can I learn?"*, *"what's my next unlock?"*, *"fight a wild one"*. Or use the terminal: just type `promptlings` (see above).

## The app

Ask your agent to *"open my promptling app"*, or run **`promptlings gui`**. It's a little game app in your browser:

- **Home:** your creature, animated, with level, stats and record.
- **Onboarding:** pick a starter, name it, design its look with a live preview and a pixel-paint editor.
- **Skills:** the skill tree as a graph, with your battle loadout.
- **Usage:** charts of your token usage.
- **Arena:** challenge coworkers, accept or decline with one click.
- **Battles:** animated replays of past fights.

**It works from anywhere without settings.** `promptlings gui` returns immediately, keeps the app running in the background, and works out how your phone can reach it. It prints a QR code to scan (in Claude Code it appears right in the chat):

| You're on | It uses |
|---|---|
| a laptop / desktop | your browser, plus a QR code for phones on the same Wi-Fi |
| GitHub Codespaces / Gitpod | their private forwarded HTTPS address |
| a cloud machine with Tailscale | the private Tailscale address |
| any other cloud machine | a temporary HTTPS tunnel (protected by a secret token in the link) |

It stops by itself after 30 idle minutes (`promptlings gui --stop` stops it now). `promptlings gui --share local` keeps it on this machine only.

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
| Hatching and art | colored pixel art in the chat | colored pixel art in the chat | in the Promptlings app: the agent replies with a link and a QR code |

**In VS Code chat panels** (the Codex extension, or the Claude Code extension) pixel art doesn't show, so Promptlings moves everything visual into the app. At the start of the first session it starts the app in the background and shows its link and a QR code. On your first message the agent opens the hatching screen in your browser and repeats the link and QR code. The app itself always has a crisp QR code too: on the hatching screen, and behind the 📱 button. Upgrade and challenge notices come as a line in the agent's reply.

Nothing showing up? Ask the agent to run **`promptlings doctor`**: it prints what Promptlings detected (terminal or IDE, and why). `PROMPTLINGS_SURFACE=ide` or `=terminal` overrides the guess, and saying *"hatch my promptling"* always works.
| Creature and arena state | `~/.promptlings/` (shared) | `~/.promptlings/` (shared) | `~/.promptlings/` (shared) |

Promptlings scans **all** local logs every time, whichever agent is running. Opus tokens spent in Claude Code and Codex tokens spent in VS Code all feed the same creature. The scan is incremental and takes milliseconds. Counts survive Claude Code deleting old logs, because totals are kept in `~/.promptlings/ledger.json`.

Hook notices (the hatching egg and a once-a-day hello from your creature) use 24-bit ANSI colors. If your terminal shows raw escape codes instead, set `PROMPTLINGS_HOOK_COLOR=0` (`NO_COLOR` works too).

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
