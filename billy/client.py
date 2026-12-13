#!/usr/bin/env python3
"""Send one tool request to a running Codex Chrome native host."""

import base64
import os
from pathlib import Path
import socket
import select
import sys
import stat
import tempfile
import time

from .protocol import PROTOCOL_VERSION, encode_frame, error, read_frame
from .registry import tools


def validate_socket(path):
    info = path.lstat()
    if (
        not stat.S_ISSOCK(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o600
    ):
        raise ValueError("Host socket must be owned by you with mode 0600")
    parent = path.parent.lstat()
    if (
        not stat.S_ISDIR(parent.st_mode)
        or parent.st_uid != os.getuid()
        or stat.S_IMODE(parent.st_mode) != 0o700
    ):
        raise ValueError("Host socket directory must be owned by you with mode 0700")
    return path


def discover(explicit=None, deadline=None):
    if explicit:
        return validate_socket(Path(explicit))
    deadline = deadline if deadline is not None else time.monotonic() + 185
    paths = []
    for path in sorted((Path.home() / ".local/share/codex-chrome/run").glob("*.sock")):
        try:
            validate_socket(path)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Host discovery deadline expired")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(min(0.1, remaining))
                try:
                    probe.connect(str(path))
                except socket.timeout:
                    pass  # A busy listener is not evidence of a stale socket.
            paths.append(path)
        except (FileNotFoundError, ConnectionRefusedError):
            continue
    if not paths:
        raise ValueError("No host found. Open Chrome and connect the Billy extension first")
    if len(paths) == 1:
        return paths[0]
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise ValueError(
            "Multiple hosts found; select one with --socket: " + ", ".join(map(str, paths))
        )
    print("Multiple Billy hosts are running:", file=sys.stderr)
    for index, path in enumerate(paths, 1):
        print(f"  {index}) {path}", file=sys.stderr)
    while True:
        print(
            f"Select host [1-{len(paths)}], or q to cancel: ", end="", file=sys.stderr, flush=True
        )
        remaining = deadline - time.monotonic()
        try:
            if remaining <= 0 or not select.select([sys.stdin], [], [], remaining)[0]:
                raise TimeoutError("Host selection deadline expired")
            choice = sys.stdin.readline().strip()
        except KeyboardInterrupt:
            raise ValueError("Host selection cancelled") from None
        if not choice or choice.lower() == "q":
            raise ValueError("Host selection cancelled")
        if choice.isascii() and choice.isdigit() and len(choice) <= len(str(len(paths))):
            index = int(choice)
            if 1 <= index <= len(paths):
                return paths[index - 1]
        print("Enter one of the listed numbers.", file=sys.stderr)


def save_screenshot(result, output):
    if (
        not isinstance(result, dict)
        or result.get("mimeType") not in ("image/png", "image/jpeg")
        or not isinstance(result.get("data"), str)
    ):
        raise ValueError("Screenshot response must contain PNG or JPEG base64 data")
    data = base64.b64decode(result["data"], validate=True)
    jpeg = result["mimeType"] == "image/jpeg"
    if not data.startswith(b"\xff\xd8\xff" if jpeg else b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Screenshot data does not match its image type")
    if output:
        path = Path(output).expanduser().absolute()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    else:
        fd, name = tempfile.mkstemp(prefix="codex-chrome-", suffix=".jpg" if jpeg else ".png")
        path = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {"mimeType": result["mimeType"], "path": str(path), "bytes": len(data)}


def request(payload, config, socket_path=None, timeout=None):
    timeout = timeout if timeout is not None else config.host.timeout + 5
    if not 0 < timeout <= 605:
        raise ValueError("timeout must be positive and no more than 605 seconds")
    deadline = time.monotonic() + timeout
    attempts = config.retry.max_attempts
    conn = None
    for attempt in range(attempts):
        try:
            path = discover(socket_path, deadline)
            socket_path = path
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            conn.settimeout(max(0.001, deadline - time.monotonic()))
            conn.connect(str(path))
            break
        except (OSError, ValueError) as exc:
            if conn:
                conn.close()
            if isinstance(exc, TimeoutError) and time.monotonic() >= deadline:
                return error(exc, "REQUEST_TIMEOUT")
            # Discovery ambiguity and unsafe permissions must not be retried.
            if isinstance(exc, ValueError) and not str(exc).startswith("No host found"):
                raise
            delay = config.retry.initial_delay_ms / 1000 * 2**attempt
            if attempt + 1 == attempts or time.monotonic() + delay >= deadline:
                return error(exc, "HOST_UNAVAILABLE")
            time.sleep(delay)
    sent = False
    try:
        with conn:
            remaining = deadline - time.monotonic() - 0.1
            if remaining <= 0:
                return error("Request deadline expired before forwarding", "REQUEST_TIMEOUT")
            frame = dict(
                payload,
                expiresAt=(time.time() + remaining) * 1000,
                protocolVersion=PROTOCOL_VERSION,
            )
            frame.setdefault("allowUnsafeBrowsing", os.environ.get("ALLOW_UNSAFE_BROWSING") == "1")
            encoded = encode_frame(frame)
            sent = True
            conn.sendall(encoded)

            def receive(size):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Response deadline expired; request was not retried")
                conn.settimeout(remaining)
                return conn.recv(size)

            response = read_frame(receive)
            if payload.get("type") == "hello":
                result = response.get("result")
                failure = response.get("error", {})
                legacy = isinstance(failure, dict) and failure.get("message") in (
                    "Unknown or unsupported tool",
                    "Invalid tool request.",
                    "Unknown tool.",
                )
                if legacy or (
                    "result" in response
                    and (
                        not isinstance(result, dict)
                        or type(result.get("protocolVersion")) is not int
                        or result["protocolVersion"] != PROTOCOL_VERSION
                    )
                ):
                    return error(
                        "Billy CLI and browser bridge versions do not match. Run "
                        "billy install --upgrade --apply, then reload Billy from this "
                        "checkout's extension folder in chrome://extensions and reconnect.",
                        "PROTOCOL_MISMATCH",
                    )
            return response
    except (OSError, EOFError, ValueError) as exc:
        mode = (
            "read"
            if payload.get("type") == "hello"
            else tools().get(payload.get("tool"), {}).get("mode", "write")
        )
        code = "OUTCOME_UNKNOWN" if sent and mode != "read" else "REQUEST_TIMEOUT"
        return error(exc, code)
