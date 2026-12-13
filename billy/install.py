#!/usr/bin/env python3
"""Preview or install a per-user Google Chrome native host registration."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile

NAME = "com.oxmonty.codex_chrome"


def atomic_write(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            os.fchmod(stream.fileno(), mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extension-id",
        default="fgahhfdnbefbjglmhnhpfmcdejppbehh",
        help="32-character ID from chrome://extensions",
    )
    parser.add_argument(
        "--host-path",
        type=Path,
        default=None,
        help="Path to this project host.py; keep its sibling protocol.py",
    )
    parser.add_argument(
        "--install", action="store_true", help="Write files; default only prints concrete preview"
    )
    parser.add_argument(
        "--upgrade", action="store_true", help="Replace a verified Billy registration"
    )
    parser.add_argument(
        "--config", type=Path, help="Configuration file loaded when Chrome launches the host"
    )
    options = parser.parse_args(argv)
    if options.config:
        from .config import load_config

        options.config = options.config.expanduser().resolve()
        load_config(options.config)
    if not re.fullmatch("[a-p]{32}", options.extension_id):
        parser.error("extension-id must contain exactly 32 lowercase a-p characters")
    if sys.platform == "darwin":
        directory = Path.home() / "Library/Application Support/Google/Chrome/NativeMessagingHosts"
    elif sys.platform.startswith("linux"):
        directory = Path.home() / ".config/google-chrome/NativeMessagingHosts"
    else:
        parser.error("Only macOS and Linux are supported")
    host = options.host_path.expanduser().resolve() if options.host_path else None
    if host and (not host.is_file() or not host.with_name("protocol.py").is_file()):
        parser.error("host-path and its sibling protocol.py must exist")
    launcher = Path.home() / ".local/share/codex-chrome/launch-host"
    script = (
        "#!/bin/sh\nexec "
        + shlex.quote(sys.executable)
        + " "
        + (shlex.quote(str(host)) if host else "-m billy.host")
        + (" --config " + shlex.quote(str(options.config)) if options.config else "")
        + ' "$@"\n'
    )
    manifest = {
        "name": NAME,
        "description": "Billy native bridge",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{options.extension_id}/"],
    }
    manifest_path = directory / f"{NAME}.json"
    manifest_text = json.dumps(manifest, indent=2) + "\n"
    print(
        json.dumps(
            {
                "install": options.install,
                "files": [
                    {"path": str(launcher), "mode": "0700", "content": script},
                    {"path": str(manifest_path), "mode": "0600", "content": manifest_text},
                ],
            },
            indent=2,
        )
    )
    if options.install:
        if options.upgrade:
            uninstall(False)
        for path, content in ((launcher, script), (manifest_path, manifest_text)):
            if path.is_symlink() or (
                path.exists() and path.read_text() != content and not options.upgrade
            ):
                parser.error(
                    f"Refusing to overwrite a different registration: {path}. Review and remove it explicitly before reinstalling."
                )
        atomic_write(launcher, script, 0o700)
        atomic_write(manifest_path, manifest_text, 0o600)


def registration_paths():
    if sys.platform == "darwin":
        directory = Path.home() / "Library/Application Support/Google/Chrome/NativeMessagingHosts"
    elif sys.platform.startswith("linux"):
        directory = Path.home() / ".config/google-chrome/NativeMessagingHosts"
    else:
        raise ValueError("Only macOS and Linux are supported")
    return directory / f"{NAME}.json", Path.home() / ".local/share/codex-chrome/launch-host"


def uninstall(apply=False):
    manifest, launcher = registration_paths()
    if manifest.is_symlink() or launcher.is_symlink():
        raise ValueError("Refusing to remove symlinked registration")
    if manifest.exists():
        value = json.loads(manifest.read_text())
        if value.get("name") != NAME or value.get("path") != str(launcher):
            raise ValueError("Registration does not belong to Billy")
    if launcher.exists() and not any(
        marker in launcher.read_text()
        for marker in ("-m billy.host", "/billy/scripts/host.py", "/codex-chrome/scripts/host.py")
    ):
        raise ValueError("Launcher does not belong to Billy")
    files = [str(path) for path in (manifest, launcher) if path.exists()]
    if apply:
        for path in files:
            Path(path).unlink()
    return {"uninstall": apply, "files": files}


def install_skill(agent, upgrade=False):
    import fcntl
    import shutil

    if agent not in ("codex", "claude"):
        raise ValueError("Agent must be codex or claude")
    source = Path(__file__).with_name("skill")
    if not source.exists():
        source = Path(__file__).resolve().parents[1] / "skills/billy"
    if not (source / "SKILL.md").is_file():
        raise ValueError("Bundled Billy skill is missing SKILL.md")
    agent_dir = Path.home() / (".codex" if agent == "codex" else ".claude")
    target = agent_dir / "skills/billy"
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    with (agent_dir / ".billy-skill-install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.is_symlink():
            raise ValueError(f"Refusing to replace a symlinked skill: {target}")
        if target.exists() and (not upgrade or not target.is_dir()):
            raise ValueError(
                f"Skill already exists; use --upgrade to back up and replace it: {target}"
            )
        with tempfile.TemporaryDirectory(prefix=".billy-install-", dir=agent_dir) as temporary:
            staged = Path(temporary) / "skill"
            shutil.copytree(source, staged, ignore=shutil.ignore_patterns("scripts", "__pycache__"))
            if target.exists():
                # Backups stay outside skills/ so agents cannot discover duplicate instructions.
                backups = agent_dir / "skill-backups"
                if backups.is_symlink():
                    raise ValueError(f"Refusing to use a symlinked backup directory: {backups}")
                backups.mkdir(mode=0o700, exist_ok=True)
                backup = Path(tempfile.mkdtemp(prefix="billy-", dir=backups)) / "billy"
                target.rename(backup)
            try:
                staged.rename(target)
            except BaseException:
                if backup is not None:
                    try:
                        backup.rename(target)
                    except OSError as failure:
                        raise OSError(
                            f"Skill upgrade failed; original skill is preserved at {backup}"
                        ) from failure
                raise
    result = {"agent": agent, "path": str(target)}
    if backup is not None:
        result["backup"] = str(backup)
    return result


if __name__ == "__main__":
    main()
