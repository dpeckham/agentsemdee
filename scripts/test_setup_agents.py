import importlib.util
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("setup_agents", Path(__file__).with_name("setup-agents.py"))
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class AgentDefaults(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.backup = self.home / setup.BACKUP
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.processes = self.enterContext(patch.object(setup, "process_list", return_value=[]))

    def put(self, name, value="original"):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    def invoke(self, *args, answer="y"):
        with patch("sys.argv", ["setup-agents.py", *args]), patch("builtins.input", return_value=answer):
            setup.main()

    def test_install_verify_repeat_restore(self):
        originals = [
            ".agents/skills/example/SKILL.md", ".claude/projects/a/memory/nested/note.md",
            ".claude/settings.json", ".codex/config.toml", ".codex/skills/mine/SKILL.md",
            ".codex/memories_1.sqlite", ".codex/memories_1.sqlite-wal", ".codex/memories_1.sqlite-shm",
            ".gemini/config/hooks.json", ".gemini/antigravity-cli/settings.json",
            ".config/opencode/plugins/p.js", ".opencode/agents/a.md", ".pi/agent/extensions/example.ts",
        ]
        retained = [".codex/auth.json", ".codex/skills/.system/tool/SKILL.md", ".claude.json",
                    ".claude/projects/a/history.jsonl", ".pi/agent/auth.json", ".t3/userdata/settings.json",
                    ".t3/userdata/statev2.sqlite", ".local/share/opencode/auth.json", "work/AGENTS.md"]
        for name in originals + retained:
            self.put(name)
        self.invoke("--dry-run")
        with self.assertRaises(SystemExit):
            self.invoke(answer="n")
        self.assertFalse(self.backup.exists())
        self.invoke()
        self.invoke("--check")
        for name in originals:
            self.assertEqual((self.backup / name).read_text(), "original")
            if name not in setup.TEMPLATES:
                self.assertFalse((self.home / name).exists())
        for name in retained:
            self.assertEqual((self.home / name).read_text(), "original")
        receipt = (self.backup / "manifest.json").read_bytes()
        self.invoke()
        self.assertEqual((self.backup / "manifest.json").read_bytes(), receipt)
        self.invoke("--restore")
        for name in originals:
            self.assertEqual((self.home / name).read_text(), "original")

    def test_process_warning_in_preview_and_restore(self):
        self.processes.return_value = [(1, "/bin/codex"), (2, "Claude.exe"),
                                       (3, "T3 Code (Beta) Helper (Renderer)"), (4, "agy"),
                                       (5, "opencode"), (6, "pi"), (7, "pilot"), (8, "codex")]
        self.invoke("--dry-run")
        warning = self.output.getvalue()
        for label in setup.PROCESS_NAMES:
            self.assertIn(label + " running", warning)
        self.assertIn("Codex running (PID: 1, 8)", warning)
        self.assertNotIn("pilot", warning)
        self.invoke()
        self.invoke("--restore", answer="n")
        self.assertEqual(self.output.getvalue().count("Codex running"), 3)
        self.assertTrue(self.backup.exists())

    def test_unavailable_process_check(self):
        self.processes.side_effect = OSError("missing")
        self.invoke("--dry-run")
        self.assertIn("Check running apps manually", self.output.getvalue())

    def test_fresh_home_and_newer_changes(self):
        self.invoke()
        self.invoke("--check")
        self.put(".claude/settings.json", '{"autoMemoryEnabled": true}')
        with self.assertRaises(ValueError):
            self.invoke("--check")
        with self.assertRaises(ValueError):
            self.invoke("--restore")
        self.assertTrue((self.home / ".codex/config.toml").exists())

    def test_rollback_on_failed_write(self):
        original = self.put(".codex/config.toml")
        with patch.object(setup, "write_new", side_effect=OSError("write failed")), self.assertRaises(OSError):
            self.invoke()
        self.assertEqual(original.read_text(), "original")
        self.invoke()
        self.invoke("--check")

    def test_existing_backup_is_protected(self):
        old = self.put(setup.BACKUP + "/other")
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertEqual(old.read_text(), "original")

    @unittest.skipIf(os.name == "nt", "Symlinks may require extra privileges")
    def test_symlink_chain_moves_without_editing_target(self):
        target = self.put("dotfiles/instructions")
        for name, dest in [(".claude/CLAUDE.md", target), (".codex/AGENTS.md", "../.claude/CLAUDE.md")]:
            path = self.home / name
            path.parent.mkdir()
            path.symlink_to(dest)
        self.invoke()
        self.assertTrue((self.backup / ".codex/AGENTS.md").is_symlink())
        self.assertEqual(target.read_text(), "original")
        self.invoke("--restore")
        self.assertEqual((self.home / ".codex/AGENTS.md").resolve(), target)
