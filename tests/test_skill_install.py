"""Exercise skill installation and upgrade on a real temporary filesystem."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from billy.install import install_skill


class SkillInstallTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.environment = patch.dict(os.environ, {"HOME": self.home.name})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_upgrade_replaces_whole_skill_and_preserves_backup(self):
        for agent, directory in (("codex", ".codex"), ("claude", ".claude")):
            with self.subTest(agent=agent):
                target = Path(self.home.name) / directory / "skills/billy"
                target.mkdir(parents=True)
                (target / "SKILL.md").write_text("old customized instructions")
                (target / "scripts").mkdir()
                (target / "scripts/obsolete.py").write_text("old implementation")
                legacy = target.parent / "codex-chrome"
                legacy.mkdir()
                (legacy / "SKILL.md").write_text("separate legacy skill")
                failed = subprocess.run(
                    [sys.executable, "-m", "billy", "skill", "install", "--agent", agent],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(failed.returncode, 1)
                self.assertEqual((target / "SKILL.md").read_text(), "old customized instructions")
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "billy",
                        "skill",
                        "install",
                        "--agent",
                        agent,
                        "--upgrade",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                saved = json.loads(result.stdout)["result"]
                backup = Path(saved["backup"])
                self.assertNotIn(target.parent, backup.parents)
                self.assertEqual((backup / "SKILL.md").read_text(), "old customized instructions")
                self.assertTrue((backup / "scripts/obsolete.py").is_file())
                self.assertFalse((target / "scripts").exists())
                self.assertIn("# Billy", (target / "SKILL.md").read_text())
                self.assertTrue((target / "references/tools.md").is_file())
                self.assertEqual((legacy / "SKILL.md").read_text(), "separate legacy skill")

    def test_upgrade_also_supports_first_install_and_refuses_symlinks(self):
        result = install_skill("codex", upgrade=True)
        target = Path(result["path"])
        self.assertTrue((target / "SKILL.md").is_file())
        self.assertNotIn("backup", result)
        link = Path(self.home.name) / ".claude/skills/billy"
        link.parent.mkdir(parents=True)
        link.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            install_skill("claude", upgrade=True)
        self.assertTrue(link.is_symlink())
        self.assertTrue((target / "SKILL.md").is_file())

    def test_failed_copy_leaves_installed_skill_untouched(self):
        target = Path(install_skill("codex")["path"])
        (target / "custom.txt").write_text("keep this")
        with (
            patch("shutil.copytree", side_effect=OSError("copy failed")),
            self.assertRaisesRegex(OSError, "copy failed"),
        ):
            install_skill("codex", upgrade=True)
        self.assertEqual((target / "custom.txt").read_text(), "keep this")
        self.assertFalse((target.parent.parent / "skill-backups").exists())
        self.assertEqual(list(target.parent.parent.glob(".billy-install-*")), [])

    def test_failed_replacement_restores_old_skill(self):
        target = Path(install_skill("codex")["path"])
        (target / "custom.txt").write_text("keep this")
        rename = Path.rename

        def fail_new_install(path, destination):
            if path.name == "skill" and Path(destination) == target:
                raise OSError("simulated rename failure")
            return rename(path, destination)

        with (
            patch.object(Path, "rename", fail_new_install),
            self.assertRaisesRegex(OSError, "simulated"),
        ):
            install_skill("codex", upgrade=True)
        self.assertEqual((target / "custom.txt").read_text(), "keep this")
        self.assertTrue((target / "SKILL.md").is_file())
