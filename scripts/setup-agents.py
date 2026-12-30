#!/usr/bin/env python3
"""Back up personal agent configuration and install minimal memory defaults."""
import argparse
import csv
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

DEFAULTS = Path(__file__).resolve().parents[1] / "agent-defaults"
BACKUP = "Agent Files Backup"
TEMPLATES = {
    ".claude/settings.json": "claude/settings.json",
    ".codex/config.toml": "codex/config.toml",
}
# Only user customizations. Keep provider logins, sessions, T3 state and bundled skills.
LOCATIONS = {
    "": "AGENTS.md AGENTS.override.md CLAUDE.md GEMINI.md",
    ".agents": "skills rules workflows",
    ".claude": ("CLAUDE.md settings.json settings.local.json keybindings.json rules hooks skills "
                "agents commands plugins output-styles workflows agent-memory"),
    ".codex": ("AGENTS.md AGENTS.override.md config.toml hooks.json rules agents memories memories_v2 "
               "herdr-agent-state.sh"),
    ".gemini": "GEMINI.md",
    ".gemini/config": "config.json hooks.json mcp_config.json",
    ".gemini/antigravity": "skills knowledge rules workflows",
    ".gemini/antigravity-cli": "settings.json",
    ".config/opencode": ("AGENTS.md opencode.json opencode.jsonc tui.json tui.jsonc agents commands "
                         "plugins skills tools herdr-tui-session.js"),
    ".opencode": "agents commands plugins skills tools",
    ".pi/agent": ("AGENTS.md AGENTS.override.md CLAUDE.md SYSTEM.md APPEND_SYSTEM.md settings.json "
                  "models.json keybindings.json extensions prompts themes skills"),
}


PROCESS_NAMES = {
    "Claude Code": ("claude", "claude-code", "claude-agent-acp"),
    "Codex": ("codex", "codex-code-mode-host", "codex-app-server"),
    "Antigravity": ("agy", "antigravity", "antigravity-cli", "antigravity-acp"),
    "OpenCode": ("opencode", "opencode-cli", "opencode desktop"),
    "Pi": ("pi", "pi-coding-agent"),
    "T3 Code": ("t3", "t3code", "t3-code", "t3 code", "t3-resource-monitor", "t3-server"),
}


def process_list():
    windows = os.name == "nt"
    command = (["tasklist.exe", "/FO", "CSV", "/NH"] if windows else
               ["ps", "-ww", "-U", str(os.getuid()), "-o", "pid=,comm="])
    output = subprocess.run(command, capture_output=True, text=True, errors="replace",
                            timeout=10, check=True).stdout
    if windows:
        for row in csv.reader(output.splitlines()):
            if len(row) >= 2 and row[1].isdigit():
                yield int(row[1]), row[0]
    else:
        for line in output.splitlines():
            pid, executable = line.split(None, 1)
            yield int(pid), executable


def warn_running_agents():
    print("Close agent apps and background providers before continuing.")
    found = {}
    try:
        processes = list(process_list())
    except (OSError, subprocess.SubprocessError, ValueError, csv.Error):
        processes = []
    if not processes:
        print("Process check unavailable. Check running apps manually.")
        return
    for pid, executable in processes:
        name = Path(executable).name.casefold().removesuffix(".exe")
        name = re.sub(r" helper(?: \([^)]+\))?$", "", name)
        name = name.removesuffix(" (beta)")
        for agent, names in PROCESS_NAMES.items():
            if name in names:
                found.setdefault(agent, []).append(pid)
                break
    if not found:
        print("No recognized agent processes detected.")
    for agent, pids in sorted(found.items()):
        print(f"  {agent} running (PID: {', '.join(map(str, sorted(pids)))})")


def linked(path):
    return path.is_symlink() or path.is_junction()


def check_parents(root, path):
    for parent in path.relative_to(root).parents:
        if linked(root / parent):
            raise ValueError(f"Linked parent requires manual review: {root / parent}")


def discover(home):
    paths = set()
    for folder, names in LOCATIONS.items():
        for name in names.split():
            path = home / folder / name
            check_parents(home, path)
            if os.path.lexists(path):
                paths.add(path)
    for folder in (".claude/projects", ".codex", ".codex/skills"):
        root = home / folder
        check_parents(home, root / "entry")
        if not root.is_dir():
            continue
        for entry in root.iterdir():
            if folder == ".claude/projects":
                if linked(entry):
                    continue
                entry = entry / "memory"
                if not os.path.lexists(entry):
                    continue
            elif folder == ".codex/skills" and entry.name == ".system":
                continue
            elif folder == ".codex" and not entry.match("memories_*.sqlite*"):
                continue
            paths.add(entry)
    return sorted(paths)


def describe(path):
    info = path.lstat()
    if linked(path):
        return {"link": os.readlink(path)}
    if stat.S_ISREG(info.st_mode):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"mode": stat.S_IMODE(info.st_mode), "sha256": digest}
    if stat.S_ISDIR(info.st_mode):
        return {"mode": stat.S_IMODE(info.st_mode),
                "children": {p.name: describe(p) for p in sorted(path.iterdir())}}
    raise ValueError(f"Unsupported special file: {path}")


def write_new(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def save_manifest(folder, manifest):
    with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
    os.replace(stream.name, folder / "manifest.json")


def verify(home):
    for name in TEMPLATES:
        path = home / name
        check_parents(home, path)
        if linked(path) or not path.is_file():
            raise ValueError(f"Missing or linked configuration: {path}")
    claude = json.loads((home / ".claude/settings.json").read_bytes())
    codex = tomllib.loads((home / ".codex/config.toml").read_text(encoding="utf-8"))
    memory = codex.get("memories")
    if not isinstance(claude, dict) or claude.get("autoMemoryEnabled") is not False:
        raise ValueError("Claude auto memory is not disabled.")
    if not isinstance(memory, dict) or any(memory.get(k) is not False
                                           for k in ("generate_memories", "use_memories")):
        raise ValueError("Codex memory generation or recall is not disabled.")


def restore(home, folder, manifest):
    # Validate every destination before changing any. Support interrupted installs and restores.
    originals = manifest["originals"]
    installed = manifest["installed"]
    if set(installed) != set(TEMPLATES):
        raise ValueError("Unrecognized backup manifest.")
    move_back = []
    remove = []
    for name in set(originals) | set(installed):
        relative = Path(name)
        if relative.anchor or ".." in relative.parts or not relative.parts or relative.parts[0] == BACKUP:
            raise ValueError("Invalid backup path.")
        path, copy = home / relative, folder / relative
        check_parents(home, path)
        check_parents(folder, copy)
        if name in originals:
            if not os.path.lexists(copy):
                if not os.path.lexists(path) or describe(path) != originals[name]:
                    raise ValueError(f"Missing backup: {copy}")
                continue
            if describe(copy) != originals[name]:
                raise ValueError(f"Backup changed: {copy}")
            move_back.append((copy, path))
        if os.path.lexists(path):
            if name not in installed or linked(path) or not path.is_file() or describe(path)["sha256"] != installed[name]:
                raise ValueError(f"Move the newer file aside before restoring: {path}")
            remove.append(path)
    for path in remove:
        path.unlink()
    for copy, path in move_back:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        copy.rename(path)
    manifest["status"] = "restored"
    save_manifest(folder, manifest)
    archive = Path(tempfile.mkdtemp(dir=home, prefix="Agent Files Backup - restored "))
    folder.rename(archive / BACKUP)


def install(home, paths):
    # Unix permits moving live SQLite files. Check for active users before backup.
    if os.name == "posix":
        import fcntl

        for path in paths:
            if path.parent != home / ".codex" or not path.match("memories_*.sqlite*") or linked(path):
                continue
            with path.open("r+b") as stream:
                try:
                    fcntl.lockf(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError("Codex memory is in use. Close Codex and retry.") from None
    folder = home / BACKUP
    templates = {name: (DEFAULTS / template).read_bytes() for name, template in TEMPLATES.items()}
    originals = {p.relative_to(home).as_posix(): describe(p) for p in paths}
    manifest = {"status": "pending", "originals": originals,
                "installed": {name: hashlib.sha256(data).hexdigest() for name, data in templates.items()}}
    folder.mkdir(mode=0o700)
    save_manifest(folder, manifest)
    try:
        if discover(home) != paths:
            raise ValueError("Agent files changed during setup. Close the agents and retry.")
        for name, expected in originals.items():
            source, dest = home / name, folder / name
            if describe(source) != expected:
                raise ValueError(f"Changed during backup: {source}")
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            source.rename(dest)
        for name, data in templates.items():
            check_parents(home, home / name)
            write_new(home / name, data)
        verify(home)
        manifest["status"] = "installed"
        save_manifest(folder, manifest)
    except (OSError, ValueError, KeyboardInterrupt):
        restore(home, folder, manifest)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview without changing files")
    mode.add_argument("--check", action="store_true", help="verify an existing installation")
    mode.add_argument("--restore", action="store_true", help="restore the original files")
    args = parser.parse_args()
    home = Path.home().resolve()
    folder = home / BACKUP
    for variable, default in (("CLAUDE_CONFIG_DIR", ".claude"), ("CODEX_HOME", ".codex"),
                              ("XDG_CONFIG_HOME", ".config"), ("PI_CODING_AGENT_DIR", ".pi/agent"),
                              ("OPENCODE_CONFIG_DIR", ".config/opencode")):
        if os.getenv(variable) and Path(os.environ[variable]).absolute() != home / default:
            raise ValueError(f"Custom {variable} requires manual review.")
    if os.getenv("OPENCODE_CONFIG"):
        raise ValueError("Custom OPENCODE_CONFIG requires manual review.")
    if os.path.lexists(folder):
        receipt = folder / "manifest.json"
        if linked(folder) or linked(receipt) or not receipt.is_file():
            raise ValueError(f"Existing backup directory requires manual review: {folder}")
        manifest = json.loads(receipt.read_bytes())
        if args.restore:
            warn_running_agents()
            if input("Restore original agent files? [y/N] ").strip().lower() == "y":
                restore(home, folder, manifest)
                print("Restored original agent files.")
            return
        if manifest["status"] != "installed":
            raise ValueError("Incomplete setup. Close agents and run with --restore.")
        verify(home)
        print("Agent defaults already installed. Claude and Codex memory settings verified.")
        return
    if args.check or args.restore:
        raise ValueError("No agent setup backup found.")
    paths = discover(home)
    print(f"Move {len(paths)} existing locations into {folder}:")
    for path in paths:
        print(" ", ascii(path.relative_to(home).as_posix()))
    print("Install", " and ".join(TEMPLATES))
    warn_running_agents()
    if args.dry_run:
        return
    if input("Back up agent files and install defaults? [y/N] ").strip().lower() != "y":
        sys.exit("Setup deferred. No changes made.")
    install(home, paths)
    print(f"Installed and verified agent defaults. Backup: {folder}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, EOFError, KeyboardInterrupt) as exc:
        sys.exit(f"Agent setup stopped: {exc}")
