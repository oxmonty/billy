"""Save bounded visual recordings as private, self-contained web players."""

import base64
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time
import uuid


def resolve_recording_settings(directory=None, expiry_days=None):
    """Resolve recording overrides without creating or deleting anything."""
    value = (
        expiry_days
        if expiry_days is not None
        else os.environ.get("BILLY_RECORDING_EXPIRY_DAYS", "3")
    )
    if isinstance(value, bool):
        raise ValueError("Recording expiry must be at least one second and at most 365 days")
    try:
        days = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(
            "Recording expiry must be at least one second and at most 365 days"
        ) from error
    if not 1 / 86400 <= days <= 365:
        raise ValueError("Recording expiry must be at least one second and at most 365 days")
    value = (
        directory
        if directory is not None
        else os.environ.get("BILLY_RECORDING_DIR", "~/.billy/tmp/run")
    )
    if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
        raise ValueError("Recording directory must be a nonempty path")
    root = Path(value).expanduser().absolute()
    for path in (root, *root.parents):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        # macOS /var and /tmp are root-owned links; user-controlled links are never traversed.
        if stat.S_ISLNK(info.st_mode):
            if path == root or info.st_uid != 0:
                raise ValueError(f"Recording directory cannot contain symlinks: {path}")
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Recording directory is not a directory: {path}")
        elif path == root and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("Recording directory must be private, owned by you, and mode 0700")
    return root.resolve(), days


def _open_root(root):
    fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in root.parts[1:]:
            try:
                os.mkdir(name, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Recording directory must be private, owned by you, and mode 0700")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _managed_run(root_fd, name):
    if not re.fullmatch(r"[0-9a-f]{32}", name):
        return None
    try:
        run_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
    except OSError:
        return None
    try:
        info = os.fstat(run_fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            return None
        manifest_fd = os.open(
            "manifest.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=run_fd
        )
        with os.fdopen(manifest_fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size > 1024
            ):
                return None
            manifest = json.loads(stream.read(1025))
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != "billy-recording-run"
            or type(manifest.get("version")) is not int
            or manifest["version"] != 1
            or manifest.get("runId") != name
        ):
            return None
        created, expires = manifest.get("createdAt"), manifest.get("expiresAt")
        if (
            type(created) not in (int, float)
            or type(expires) not in (int, float)
            or not 0 < created < expires <= created + 365 * 86400
        ):
            return None
        return manifest
    except (OSError, ValueError, TypeError):
        return None
    finally:
        os.close(run_fd)


def _write_file(directory_fd, name, data):
    fd = os.open(
        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd
    )
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def _save_run(player, root, days, limit):
    created = time.time()
    run_id = uuid.uuid4().hex
    manifest = {
        "format": "billy-recording-run",
        "version": 1,
        "runId": run_id,
        "createdAt": created,
        "expiresAt": created + days * 86400,
    }
    encoded = json.dumps(manifest, allow_nan=False).encode()
    required = len(player) + len(encoded)
    if required > limit:
        raise ValueError("Recording exceeds configured storage limit")
    root_fd = _open_root(root)
    try:
        lock_fd = os.open(
            ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=root_fd
        )
        with os.fdopen(lock_fd, "wb") as lock:
            info = os.fstat(lock.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600
            ):
                raise ValueError("Recording lock must be a private file owned by you")
            fcntl.flock(lock, fcntl.LOCK_EX)
            size = 0
            for name in os.listdir(root_fd):
                saved = _managed_run(root_fd, name)
                if saved is None:
                    continue
                if saved["expiresAt"] <= created:
                    shutil.rmtree(name, dir_fd=root_fd)
                else:
                    for _, _, files, directory_fd in os.fwalk(
                        name, dir_fd=root_fd, follow_symlinks=False
                    ):
                        for filename in files:
                            info = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
                            if stat.S_ISREG(info.st_mode):
                                size += info.st_size
            if size + required > limit:
                raise ValueError(
                    "Recording storage limit reached; remove old runs or increase artifacts.max_storage_mb"
                )
            os.mkdir(run_id, 0o700, dir_fd=root_fd)
            try:
                run_fd = os.open(
                    run_id, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd
                )
                try:
                    _write_file(run_fd, "player.html", player)
                    _write_file(run_fd, "manifest.json", encoded)
                finally:
                    os.close(run_fd)
            except BaseException:
                shutil.rmtree(run_id, dir_fd=root_fd)
                raise
    finally:
        os.close(root_fd)
    directory = root / run_id
    return {
        "runId": run_id,
        "runDirectory": str(directory),
        "expiresAt": manifest["expiresAt"],
        "player": {"path": str(directory / "player.html"), "bytes": len(player)},
    }


def save_recording(result, config, output=None, *, directory=None, expiry_days=None):
    if output is not None:
        raise ValueError(
            "Recording files use managed runs; use --recording-dir instead of --output"
        )
    root, days = resolve_recording_settings(directory, expiry_days)
    if not isinstance(result, dict):
        raise ValueError("Invalid recording result")
    duration = result.get("durationMs")
    if type(duration) not in (int, float) or not 0 <= duration <= 60000:
        raise ValueError("Recording duration must be between 0 and 60000 milliseconds")
    frames = result.get("frames")
    if not isinstance(frames, list) or len(frames) > 600:
        raise ValueError("Recording requires at most 600 frames")
    clean_frames = []
    size = 0
    previous = 0
    for frame in frames:
        if not isinstance(frame, dict) or frame.get("mimeType") != "image/jpeg":
            raise ValueError("Recording frames must be JPEG images")
        timestamp = frame.get("timestamp")
        if type(timestamp) not in (int, float) or not previous <= timestamp <= duration:
            raise ValueError("Recording frame timestamps must be ordered within its duration")
        data = frame.get("data")
        if not isinstance(data, str):
            raise ValueError("Recording frame data must be base64")
        size += len(data)
        if size > 1500000 or len(data) > 250000:
            raise ValueError("Recording exceeds the frame storage limit")
        decoded = base64.b64decode(data, validate=True)
        if not decoded.startswith(b"\xff\xd8\xff"):
            raise ValueError("Recording frame is not a JPEG image")
        clean_frames.append({"timestamp": timestamp, "data": base64.b64encode(decoded).decode()})
        previous = timestamp
    summary = {
        key: result[key]
        for key in ("recordingId", "tabId", "state", "truncated", "reason")
        if key in result
    }
    summary.update(durationMs=duration, frameCount=len(clean_frames))
    payload = json.dumps({"durationMs": duration, "frames": clean_frames}, allow_nan=False)
    # Only validated numeric timestamps and re-encoded base64 enter the executable document.
    template = Path(__file__).with_name("recording_player.html").read_text()
    player = template.replace("__BILLY_RECORDING__", payload.replace("<", "\\u003c"))
    summary.update(
        _save_run(player.encode(), root, days, config.artifacts.max_storage_mb * 1024 * 1024)
    )
    return summary
