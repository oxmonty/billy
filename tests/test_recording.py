"""Private recording artifacts and optional real browser MP4 exports."""

import base64
import copy
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

from billy.config import load_config
from billy.recording import resolve_recording_settings, save_recording


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.original_home = str(Path.home())
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        environment = patch.dict(os.environ, {"HOME": self.home.name})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("BILLY_RECORDING_DIR", None)
        os.environ.pop("BILLY_RECORDING_EXPIRY_DAYS", None)
        self.config = load_config()
        self.recording = {
            "recordingId": "example",
            "tabId": 1,
            "state": "stopped",
            "durationMs": 1000,
            "truncated": False,
            "frames": [
                {
                    "mimeType": "image/jpeg",
                    "timestamp": 0,
                    "data": base64.b64encode(b"\xff\xd8\xfffixture").decode(),
                }
            ],
        }

    def test_player_is_private_self_contained_and_never_overwrites(self):
        self.recording["reason"] = "</script><script>alert('untrusted')</script>"
        with patch("billy.recording.time.time", return_value=1700000000):
            result = save_recording(self.recording, self.config)
        path = Path(result["player"]["path"])
        self.assertEqual(path.name, "player.html")
        self.assertEqual(path.parent.name, result["runId"])
        self.assertEqual(path.parent.parent, (Path(self.home.name) / ".billy/tmp/run").resolve())
        self.assertEqual(result["expiresAt"], 1700000000 + 3 * 86400)
        self.assertEqual(result["runDirectory"], str(path.parent))
        manifest_path = path.with_name("manifest.json")
        manifest = json.loads(manifest_path.read_text())
        self.assertEqual(manifest["expiresAt"], result["expiresAt"])
        self.assertEqual(manifest["runId"], result["runId"])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(manifest_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(path.parent.parent.stat().st_mode), 0o700)
        self.assertEqual(result["frameCount"], 1)
        self.assertNotIn("frames", result)
        html = path.read_text()
        self.assertNotIn("untrusted", html)
        self.assertNotIn("__BILLY_RECORDING__", html)
        self.assertIn("Export MP4", html)
        payload = html.split('<script id="recording" type="application/json">')[1].split(
            "</script>"
        )[0]
        self.assertEqual(json.loads(payload)["frames"][0]["timestamp"], 0)
        with self.assertRaisesRegex(ValueError, "--recording-dir"):
            save_recording(self.recording, self.config, path)
        self.assertEqual(path.read_text(), html)

    def test_invalid_or_oversized_recordings_are_rejected_before_write(self):
        for key, value in (
            ("durationMs", True),
            ("durationMs", float("nan")),
            ("durationMs", 60001),
            ("durationMs", 10**1000),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                save_recording({**self.recording, key: value}, self.config)
        for key, value in (
            ("timestamp", -1),
            ("timestamp", 1001),
            ("timestamp", True),
            ("timestamp", float("inf")),
            ("mimeType", "image/svg+xml"),
            ("data", "</script>"),
            ("data", "AAAA"),
            ("data", "A" * 250004),
        ):
            value_recording = copy.deepcopy(self.recording)
            value_recording["frames"][0][key] = value
            with self.subTest(key=key, value=str(value)[:30]), self.assertRaises(ValueError):
                save_recording(value_recording, self.config)
        frame = self.recording["frames"][0]
        for frames in (
            [frame] * 601,
            [{**frame, "timestamp": 500}, frame],
            [{**frame, "data": base64.b64encode(b"\xff\xd8\xff" + b"0" * 180000).decode()}] * 7,
        ):
            with self.assertRaises(ValueError):
                save_recording({**self.recording, "frames": frames}, self.config)
        self.assertFalse((Path(self.home.name) / ".billy").exists())

    def test_settings_precedence_and_validation_without_writes(self):
        env_root = Path(self.home.name) / "environment"
        cli_root = Path(self.home.name) / "command"
        with patch.dict(
            os.environ, {"BILLY_RECORDING_DIR": str(env_root), "BILLY_RECORDING_EXPIRY_DAYS": "7"}
        ):
            self.assertEqual(resolve_recording_settings(), (env_root.resolve(), 7))
            self.assertFalse(env_root.exists())
            self.assertEqual(resolve_recording_settings(cli_root, 0.5), (cli_root.resolve(), 0.5))
            with patch("billy.recording.time.time", return_value=1700000000):
                environment = save_recording(self.recording, self.config)
                command = save_recording(
                    self.recording, self.config, directory=cli_root, expiry_days=0.5
                )
            self.assertEqual(Path(environment["runDirectory"]).parent, env_root.resolve())
            self.assertEqual(environment["expiresAt"], 1700000000 + 7 * 86400)
            self.assertEqual(Path(command["runDirectory"]).parent, cli_root.resolve())
            self.assertEqual(command["expiresAt"], 1700000000 + 0.5 * 86400)
        for value in ("", "bad", "nan", "inf", 0, 1e-20, -1, 366, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                resolve_recording_settings(expiry_days=value)
        with patch.dict(os.environ, {"BILLY_RECORDING_EXPIRY_DAYS": "bad"}):
            with self.assertRaises(ValueError):
                resolve_recording_settings()
            self.assertEqual(resolve_recording_settings(expiry_days=3)[1], 3)
        with self.assertRaises(ValueError):
            resolve_recording_settings(directory="")

    def test_cleanup_uses_saved_expiry_and_preserves_unmarked_entries_and_symlink_targets(self):
        with patch("billy.recording.time.time", return_value=1700000000):
            expired = save_recording(self.recording, self.config, expiry_days=0.5)
            active = save_recording(self.recording, self.config, expiry_days=7)
        root = Path(expired["runDirectory"]).parent
        unrelated = root / uuid.uuid4().hex
        unrelated.mkdir(mode=0o700)
        (unrelated / "notes.txt").write_text("keep")
        outside = Path(self.home.name) / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        (root / uuid.uuid4().hex).symlink_to(outside, target_is_directory=True)
        (Path(expired["runDirectory"]) / "linked").symlink_to(outside, target_is_directory=True)
        with patch("billy.recording.time.time", return_value=1700000000 + 86400):
            fresh = save_recording(self.recording, self.config, expiry_days=0.25)
        self.assertFalse(Path(expired["runDirectory"]).exists())
        self.assertTrue(Path(active["runDirectory"]).is_dir())
        self.assertTrue(Path(fresh["runDirectory"]).is_dir())
        self.assertEqual((unrelated / "notes.txt").read_text(), "keep")
        self.assertEqual((outside / "keep.txt").read_text(), "keep")

    def test_invalid_manifests_are_never_used_for_cleanup(self):
        with patch("billy.recording.time.time", return_value=1700000000):
            template = save_recording(self.recording, self.config, expiry_days=0.5)
        root = Path(template["runDirectory"]).parent
        original = json.loads((Path(template["runDirectory"]) / "manifest.json").read_text())
        preserved = []
        for overrides in (
            {"format": "unrelated"},
            {"runId": "../../outside"},
            {"expiresAt": float("nan")},
            {"createdAt": "yesterday"},
            {"version": True},
        ):
            run_id = uuid.uuid4().hex
            directory = root / run_id
            directory.mkdir(mode=0o700)
            path = directory / "manifest.json"
            path.write_text(json.dumps({**original, "runId": run_id, **overrides}))
            path.chmod(0o600)
            preserved.append(directory)
        with patch("billy.recording.time.time", return_value=1700000000 + 86400):
            save_recording(self.recording, self.config)
        self.assertTrue(all(path.is_dir() for path in preserved))

    def test_symlink_roots_and_insecure_directories_are_rejected(self):
        outside = Path(self.home.name) / "outside"
        outside.mkdir(mode=0o700)
        link = Path(self.home.name) / "linked"
        link.symlink_to(outside, target_is_directory=True)
        for path in (link, link / "child"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "symlink"):
                save_recording(self.recording, self.config, directory=path)
        self.assertEqual(list(outside.iterdir()), [])
        outside.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "0700"):
            save_recording(self.recording, self.config, directory=outside)

    def test_failed_write_removes_partial_run_and_storage_limit_preserves_existing_runs(self):
        from billy import recording

        write = recording._write_file

        def fail_manifest(directory_fd, name, data):
            if name == "manifest.json":
                raise OSError("disk full")
            return write(directory_fd, name, data)

        with (
            patch("billy.recording._write_file", side_effect=fail_manifest),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            save_recording(self.recording, self.config)
        root = (Path(self.home.name) / ".billy/tmp/run").resolve()
        self.assertEqual([path for path in root.iterdir() if path.is_dir()], [])
        self.config.artifacts.max_storage_mb = 1
        first = save_recording(self.recording, self.config)
        extra = Path(first["runDirectory"]) / "extra.bin"
        extra.write_bytes(b"0" * (1024 * 1024))
        with self.assertRaisesRegex(ValueError, "storage limit"):
            save_recording(self.recording, self.config)
        self.assertTrue(Path(first["runDirectory"]).is_dir())
        self.assertEqual(len([path for path in root.iterdir() if path.is_dir()]), 1)

    def test_fifo_lock_fails_without_hanging_or_creating_a_run(self):
        root = Path(self.home.name) / ".billy/tmp/run"
        root.mkdir(mode=0o700, parents=True)
        os.mkfifo(root / ".lock", 0o600)
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json,sys; from billy.recording import save_recording; from billy.config import load_config; save_recording(json.load(sys.stdin),load_config())",
            ],
            input=json.dumps(self.recording),
            capture_output=True,
            text=True,
            timeout=3,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([path for path in root.iterdir() if path.is_dir()], [])

    @unittest.skipUnless(os.environ.get("BILLY_BROWSER_TESTS") == "1", "optional real browser test")
    def test_real_player_playback_seek_and_mp4_export(self):
        from playwright.sync_api import sync_playwright

        with patch.dict(os.environ, {"HOME": self.original_home}), sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 160, "height": 120})
            frames = []
            for timestamp, color in ((0, "red"), (400, "blue")):
                page.set_content(f"<style>body{{margin:0;background:{color}}}</style>")
                frames.append(
                    {
                        "mimeType": "image/jpeg",
                        "timestamp": timestamp,
                        "data": base64.b64encode(page.screenshot(type="jpeg")).decode(),
                    }
                )
            self.recording.update(frames=frames, durationMs=1000)
            with patch.dict(os.environ, {"HOME": self.home.name}):
                result = save_recording(self.recording, self.config)
            page.goto(Path(result["player"]["path"]).as_uri())
            page.wait_for_function(
                "() => document.querySelector('#message').textContent === 'Ready.'"
            )
            self.assertEqual(
                page.locator("#screen").evaluate("el => [el.width, el.height]"), [160, 120]
            )
            page.evaluate(
                """() => {
                    const decode = Image.prototype.decode;
                    Image.prototype.decode = function() {
                        Image.prototype.decode = decode;
                        return decode.call(this).then(() => new Promise(resolve => window.releaseDecode = resolve));
                    };
                }"""
            )
            page.locator("#seek").evaluate(
                "el => { el.value=600; el.dispatchEvent(new Event('input')); }"
            )
            page.wait_for_function("() => typeof window.releaseDecode === 'function'")
            page.locator("#seek").evaluate(
                "el => { el.value=0; el.dispatchEvent(new Event('input')); }"
            )
            page.evaluate(
                """async () => {
                    window.releaseDecode();
                    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                }"""
            )
            self.assertGreater(
                page.locator("#screen").evaluate(
                    "el => el.getContext('2d').getImageData(1,1,1,1).data[0]"
                ),
                200,
            )
            page.locator("#seek").evaluate(
                "el => { el.value=600; el.dispatchEvent(new Event('input')); }"
            )
            page.wait_for_function(
                "() => document.querySelector('#screen').getContext('2d').getImageData(1,1,1,1).data[2] > 200"
            )
            page.locator("#play").click()
            page.wait_for_function(
                "() => document.querySelector('#play').textContent === 'Play' && Number(document.querySelector('#seek').value) === 1000"
            )
            with page.expect_download(timeout=10000) as download:
                page.locator("#export").click()
            path = Path(self.home.name) / "recording.mp4"
            download.value.save_as(path)
            data = path.read_bytes()
            self.assertEqual(data[4:8], b"ftyp")
            self.assertEqual(download.value.suggested_filename, "billy-recording.mp4")
            self.assertGreater(len(data), 1000)
            metadata = page.evaluate(
                """async data => {
                    const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
                    const url = URL.createObjectURL(new Blob([bytes], {type:'video/mp4'}));
                    const video = document.createElement('video'); video.src = url;
                    await new Promise((resolve,reject) => { video.onloadedmetadata=resolve; video.onerror=reject; });
                    const result = [video.videoWidth,video.videoHeight,video.duration];
                    URL.revokeObjectURL(url); return result;
                }""",
                base64.b64encode(data).decode(),
            )
            self.assertEqual(metadata[:2], [160, 120])
            self.assertAlmostEqual(metadata[2], 1, delta=0.2)
            page.add_init_script("MediaRecorder.isTypeSupported = () => false")
            page.reload()
            page.wait_for_function(
                "() => document.querySelector('#message').textContent.includes('cannot export MP4')"
            )
            self.assertTrue(page.locator("#export").is_disabled())
            self.assertFalse(page.locator("#play").is_disabled())
            browser.close()
