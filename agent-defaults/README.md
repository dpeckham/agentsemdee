# Personal agent defaults

Run from a private terminal with agents and background providers closed. Use Python 3.13 or newer. The script resolves the current account's home directory on Windows, macOS and Linux.

Preview, setup and restore list recognized running agents and their process IDs before confirmation. This advisory check uses executable names and can miss scripts running under a generic interpreter. Close the listed apps yourself before confirming.

```sh
python3 scripts/setup-agents.py --dry-run
python3 scripts/setup-agents.py
python3 scripts/setup-agents.py --check
python3 scripts/setup-agents.py --restore
```

The default command lists the proposed moves and asks once. It moves existing entries into the same relative paths under `$HOME/Agent Files Backup`. The private manifest records file checksums, permissions and link destinations. Links move as links. The script stops for a linked parent directory, a conflicting backup or a detected custom configuration root. Keep the backup private because configuration files may contain credentials.

## Scope

| Location | Personal files moved when present |
| --- | --- |
| Home and `.agents` | Global AGENTS, AGENTS.override, CLAUDE and GEMINI Markdown files, shared skills, rules and workflows |
| `.claude` | Instructions, settings, keybindings, rules, hooks, skills, agents, commands, plugins, output styles, workflows, agent memory and each project's memory folder |
| `.codex` | Instructions, config, hooks, rules, agents, user skills, memory folders and memory SQLite files with their journals |
| `.gemini` | GEMINI instructions, Antigravity CLI settings, hooks, plugin and MCP config, Antigravity skills, knowledge, rules and workflows |
| `.config/opencode` and `.opencode` | Global instructions, JSON and JSONC settings, TUI configuration, agents, commands, plugins, skills and tools |
| `.pi/agent` | Instructions, system prompts, settings, models, keybindings, extensions, prompts, themes and skills |
| T3 Code | Uses the underlying provider defaults. Keeps application preferences, connections, providers, MCP configuration and thread history. |

Only [Claude settings](claude/settings.json) and [Codex config](codex/config.toml) are installed. They turn off Claude auto memory and Codex memory generation and recall. Other providers use their own defaults. Project files, separate login stores, sessions and bundled Codex skills stay in place. The script does not erase remote data or prevent explicit access to history.

## Verification and recovery

Repeat runs verify the backup receipt and memory switches. Apps may create new files after launch. Verification checks the two memory settings and leaves later preferences alone.

Use `--restore` to reverse the moves, including after an interrupted installation. Close the agents first. If an app has recreated a moved path or changed a replacement file, move the newer version aside before retrying. Restore verifies the originals, returns them to their former paths and archives the spent manifest under the home directory. Filesystem moves require the source and backup to be on the same volume.
