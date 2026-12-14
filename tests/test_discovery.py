"""Host discovery and terminal selection over real Unix sockets."""

import json
import os
from pathlib import Path
import pty
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from billy.client import discover
from billy.protocol import encode_frame, read_frame


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.home.cleanup)
        self.env = dict(os.environ, HOME=self.home.name)
        self.run = Path(self.home.name) / ".local/share/codex-chrome/run"
        self.run.mkdir(parents=True, mode=0o700)
        self.listeners = []
        self.calls = []

    def host(self, name, live=True, response=None):
        path = self.run / name
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(path))
        path.chmod(0o600)
        self.addCleanup(listener.close)
        if live:
            listener.listen(8)
            listener.settimeout(0.1)
            stop = threading.Event()

            def serve():
                while not stop.is_set():
                    try:
                        conn, _ = listener.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        return
                    with conn:
                        try:
                            payload = read_frame(conn.recv)
                            self.calls.append((name, payload))
                            conn.sendall(
                                encode_frame(
                                    response or {"result": {"host": name, "protocolVersion": 1}}
                                )
                            )
                        except (EOFError, OSError):
                            pass

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            self.addCleanup(lambda: (stop.set(), thread.join(timeout=1)))
        else:
            listener.close()
        return path

    def test_stale_socket_is_ignored_without_removing_live_or_stale_files(self):
        stale = self.host("old.sock", live=False)
        live = self.host("live.sock")
        with patch.dict(os.environ, self.env):
            self.assertEqual(discover(), live)
        self.assertTrue(stale.exists())
        self.assertTrue(live.exists())
        self.assertEqual(self.calls, [])

    def test_terminal_choice_keeps_stdout_json_and_selects_requested_host(self):
        first = self.host("first.sock")
        second = self.host("second.sock")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        process = subprocess.Popen(
            [sys.executable, "-m", "billy", "status", "--timeout", "5"],
            env=self.env,
            stdin=slave,
            stderr=slave,
            stdout=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        prompt = b""
        deadline = time.monotonic() + 3
        while b"Select host" not in prompt and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                prompt += os.read(master, 4096)
            if process.poll() is not None:
                break
        self.assertIn(b"Select host", prompt)
        self.assertIn(str(first).encode(), prompt)
        self.assertIn(str(second).encode(), prompt)
        os.write(master, b"2\n")
        output, _ = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0, output)
        self.assertEqual(json.loads(output)["result"]["host"], "second.sock")
        self.assertEqual([name for name, _ in self.calls], ["second.sock"])

    def test_terminal_selection_respects_request_deadline(self):
        self.host("first.sock")
        self.host("second.sock")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        result = subprocess.run(
            [sys.executable, "-m", "billy", "status", "--timeout", "0.2"],
            env=self.env,
            stdin=slave,
            stderr=slave,
            stdout=subprocess.PIPE,
            timeout=5,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "REQUEST_TIMEOUT")
        self.assertEqual(self.calls, [])

    def test_explicit_socket_never_falls_back_to_another_host(self):
        stale = self.host("old.sock", live=False)
        self.host("live.sock")
        result = subprocess.run(
            [sys.executable, "-m", "billy", "status", "--socket", str(stale), "--timeout", "0.2"],
            env=self.env,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "HOST_UNAVAILABLE")
        self.assertEqual(self.calls, [])

    def test_legacy_host_reports_upgrade_instructions(self):
        self.host("legacy.sock", response={"error": {"message": "Unknown or unsupported tool"}})
        result = subprocess.run(
            [sys.executable, "-m", "billy", "status"],
            env=self.env,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 1)
        failure = json.loads(result.stdout)["error"]
        self.assertEqual(failure["code"], "PROTOCOL_MISMATCH")
        self.assertIn("billy install --upgrade --apply", failure["message"])
        self.assertIn("reload", failure["message"].lower())

    def test_cli_rejects_old_tool_names_without_sending(self):
        self.host("live.sock")
        result = subprocess.run(
            [sys.executable, "-m", "billy", "call", "tabs_context"],
            env=self.env,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "UNKNOWN_TOOL")
        self.assertEqual(self.calls, [])

    def test_noninteractive_multiple_hosts_never_prompts(self):
        self.host("first.sock")
        self.host("second.sock")
        result = subprocess.run(
            [sys.executable, "-m", "billy", "status"],
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("--socket", json.loads(result.stdout)["error"]["message"])
        self.assertEqual(result.stderr, b"")
        self.assertEqual(self.calls, [])
