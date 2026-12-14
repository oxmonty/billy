# Architecture and boundaries

The CLI validates arguments against `tools.json` and sends bounded length-prefixed JSON through a private Unix socket. Chrome launches `billy.host` through native messaging. The host validates envelopes with Pydantic and correlates concurrent clients. The extension owns tab isolation, origin approvals, deadlines, cancellation and scheduling.

`billy/` contains application code; `skills/billy/` contains agent instructions. Legacy scripts are compatibility wrappers. The extension injects fixed operations into Chrome's isolated world; it does not expose arbitrary script execution. Readability is vendored with its licence. Debugger attachment is shared across compatible consumers.

## Configuration

Bundled `config.toml` supplies defaults. Optional overrides live in `~/.config/billy/config.toml`, selected with `--config PATH` or `BILLY_CONFIG`. Environment overrides use `BILLY_SECTION__KEY`, for example `BILLY_HOST__TIMEOUT=120`. Values are parsed as JSON where possible. Invalid types, unknown settings and values exceeding application limits fail validation. `--timeout` bounds the client request.

```toml
[permissions]
popup_retries = 3
retry_delay_ms = 1000
[scheduler]
max_concurrent_tabs = 5
[tools]
disabled = ["fill"]
[history]
enabled = false
```

CLI `--config` controls local timeout, retry, artifact and workflow settings. To configure the Chrome-launched host and extension, use `billy install --config PATH --apply` (or `--upgrade` for an existing owned registration), then reconnect. Process concurrency limits are fixed at host startup.

Configuration never creates site grants. Relevant settings travel to the extension, which enforces its own limits. Protocol version 1 preserves correlation IDs and bounded framing. `status` exposes capabilities; `doctor` checks registration, socket permissions and connectivity.

Discovery and connection failures can retry before sending, within the original deadline. Mutations are never blindly replayed after a send. Lost mutation responses report `OUTCOME_UNKNOWN`; inspect the page before deciding what to do next.

## Artifacts

Large results and nested images are written under `~/.local/share/billy/artifacts` (directory 0700, files 0600). Default retention is 24 hours and storage budget is 250 MiB; cleanup runs when artifacts are written. `--output PATH` refuses to overwrite. Explicit exports are outside automatic retention. There is no background cleanup service.

Visual recordings use a separate run directory: `~/.billy/tmp/run/{id}/player.html`. Each run has expiry metadata, with a default of three days. `stop --recording-dir ROOT --recording-expiry-days DAYS` overrides these defaults; `BILLY_RECORDING_DIR` and `BILLY_RECORDING_EXPIRY_DAYS` provide environment defaults, with CLI flags taking precedence. The flags follow `billy call stop --args '{"recordingId":"..."}'`; `--output` is not supported for `stop`. Saving a new recording removes expired owned runs under the selected root. It does not run a cleanup daemon or remove MP4 files downloaded separately through the player.

## Visual recording

`start`, `pause`, `resume` and `stop` operate on silent visual recordings identified by `recordingId`. They are separate from page-event observations and declarative workflow recording. The extension samples JPEG screenshots through its shared Chrome debugger session; tab isolation and origin checks run around each capture. No extra browser, Playwright runtime or FFmpeg process is required.

Defaults are 5 FPS and a 30-second wall-clock deadline. Callers can request 1–10 FPS and 1–60 seconds. Pauses are excluded from playback time but do not extend the deadline. At most three recordings are retained, with at most 600 frames and 1.5 million base64 characters per recording; reaching the storage limit stops capture and marks the result truncated. Identical consecutive images share storage. Sampling can miss short-lived visual changes and does not capture audio.

Stopped frames remain in memory for 60 seconds from the original stop, including after successful retrieval. If a local write fails, `ARTIFACT_WRITE_FAILED` includes the recording ID for an explicit retry within that window. Retrieving it again does not extend retention. Panel discard clears the frames immediately. Visual session controls are not supported as declarative workflow steps.

Same-origin navigation can continue a recording, with unsettled frames skipped. Crossing origins, access revocation, tab closure or native-host disconnection discards it. `stop` returns a local, self-contained HTML player with playback and seek controls. The player uses the browser's MP4 encoder for real-time export and must remain visible while exporting; unsupported encoders are reported. The browser's download settings control the MP4 destination, independently of the recording run directory and expiry.

## Articles

Readability extracts the already authorized document and converts it to bounded Markdown with attribution and completeness warnings. Short articles are uncertain, not automatically paywalled. Subscription phrases and preview endings are signals, not proof. Extraction cannot guarantee every paragraph loaded.

Fallback is off by default. When requested, Billy inspects bounded publisher-linked alternatives using ordinary managed navigation and origin approval. Matching title and completeness are required before selecting a copy. It never forwards credentials to archive services or creates snapshots. General author-site, syndication and public-archive search are not implemented; use a known authorized URL explicitly. Failed fallback may leave the tab on the last attempted alternative.

## Workflows

Declarative JSON contains metadata, JSON Schema parameters and a bounded list of existing tools. `${parameter}` substitutes an entire argument value without evaluating code. Expected origin and selector checks stop mismatches. Dry runs validate without execution. Failed mutations are not repeated.

Workflows live per user in `~/.local/share/billy/workflows`, separately from built-ins. Registration previews metadata and requires `--approve`. Review recordings and parameter definitions first. Generated tools inherit the most sensitive step's classification; normal site permissions apply during replay.

## Validation and release

Python tests exercise native subprocesses and sockets. Node tests exercise the controller through a Chrome API fixture. Optional Playwright tests exercise actual DOM behavior and instrumentation. These do not replace final testing with the unpacked extension connected to a real Chrome profile. Store submission, PyPI publication and account-backed demos remain maintainer release tasks.

## Current instrumentation limits

Animation capture returns up to ten bounded JPEG frames with timestamps, style samples and exposed Web Animations metadata. `filmstrip: true` with `capture` containing `frames` exports a self-contained SVG filmstrip. Frame budgets may truncate sampling; check `framesTruncated`. Approximate CSS is labelled as such. Synthetic key and hover events cannot guarantee native keyboard behavior or CSS `:hover`. For a visual recording with MP4 export, use `start` and `stop`; animation captures do not export video or GIF files.

Component extraction captures the current state. Trigger additional states explicitly and compare returned structures; responsive resizing and automatic state enumeration are not implemented. Workflow recording currently covers same-document actions; full navigation-spanning recordings and semantic-selector fallback chains require further implementation. General archive discovery, filmed demonstrations and the full real-site benchmark matrix also remain open.

Rolling console history retains event types and argument types rather than console text; use explicit `debug` when authorized to inspect full console messages. History is opt-in, memory-only and bounded.
