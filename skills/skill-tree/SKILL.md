---
name: skill-tree
description: Show the Promptling skill tree, which skills are unlocked or ready to learn, learn the ones the user picks, what token goals on which models unlock the next ones, and manage the battle loadout. Use when the user asks about skills, abilities, unlocks, achievements, or their battle moves.
---

# Promptlings: skill tree

## Running the CLI

Everything goes through the `promptlings` command, which needs only Python 3. If `promptlings` is not on PATH, run the launcher at `bin/promptlings` in the plugin root (two directories above this SKILL.md, also available as `${CLAUDE_PLUGIN_ROOT}/bin/promptlings` in Claude Code).

**Art:** in Claude Code, a Promptlings hook draws the creature in color when you run plain `promptlings show` (and after `promptlings learn <skill>`), so never paste sprites yourself. `hatch`, `customize` and `seal` draw nothing: after a series of changes, run `promptlings show` once so the user sees only the finished look. In other agents, paste the output of `promptlings show --format emoji` inside a fenced code block. Tables and text output are often collapsed in the UI, so copy what matters into your reply.

## Steps

1. Run `promptlings tree` and paste it. Each species has three branches plus a capstone and one secret skill:
   - **Power**: output tokens on Claude Opus *or* OpenAI/Codex models
   - **Endurance**: input tokens on Claude Sonnet *or* OpenAI/Codex models
   - **Mastery**: messages and active days on any model
   - **Capstone**: needs two branches finished plus a huge total
   - **Secret**: a glitch-element skill with an unusual requirement (shown as a hint)
2. Skills are **earned** automatically from token goals but **learned** only when the user picks them. `promptlings learn` lists the earned ones (★ READY in the tree). Let the user choose (with your ask-the-user tool if you have one), then run `promptlings learn <id>`. Never learn skills on your own: picking them is part of the fun. Learning a skill can unlock the next tier of its branch.
3. Point out the closest unlock and what kind of work gets there (e.g. "about 120k more Opus output tokens").
4. Some skills add **mutations** to the sprite (spiky tail, wings, crystal armor…). Mention them; they are visible to coworkers in the arena, which hints at what the creature can do.
5. Battle loadout: up to 4 active skills. Show it with `promptlings loadout`, set it with `promptlings loadout <id> <id> …`. Advise on type matchups if the user is preparing for a specific opponent.

Progress counts tokens from 14 days before hatching onwards. Never suggest wasting tokens just to unlock skills.
