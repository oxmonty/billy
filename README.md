# billy

A local Chrome extension and Python bridge for AI agents, built out of frustration with browser control that doesn't work out of the box and behaves differently across agent harnesses.

![A Billy tab group in a Chrome window displaying Hacker News](docs/images/billy-hacker-news.png)

> "Open a billy window on Hacker News, and tell me about the top stories"

## Tools

Billy manages its own reusable yellow tab group and exposes these commands through a local Python CLI. The included skill connects them to Codex and Claude Code; other harnesses can call the same CLI. No model account, subscription, hosted relay, or third-party browser bridge is required.

| Name | Description |
| --- | --- |
| [start](extension/recording.js) | Starts a silent visual recording of a Billy-managed tab. |
| [pause](extension/recording.js) | Pauses visual recording without extending its deadline. |
| [resume](extension/recording.js) | Resumes a paused visual recording. |
| [stop](extension/recording.js) | Stops visual recording and saves a local player with MP4 export. |
| [list_tabs](extension/worker.js) | Lists Billy-managed tabs and their IDs. |
| [create_tab](extension/worker.js) | Creates a blank tab in Billy's tab group. |
| [navigate](extension/worker.js) | Navigates a managed tab to an approved HTTP(S) URL. |
| [refresh](extension/worker.js) | Reloads a tab, bypassing the local cache when `hard` is `true`. |
| [read](extension/page.js) | Reads visible page text and returns fresh references to interactive elements. |
| [inspect](extension/page.js) | Reads a selected DOM subtree with input values removed. |
| [styles](extension/page.js) | Reads selected computed CSS properties. |
| [screenshot](extension/worker.js) | Saves a viewport screenshot to a private local file. |
| [click](extension/page.js) | Clicks an element by selector or page reference. |
| [fill](extension/page.js) | Fills an input, select, textarea or editable element. |
| [key](extension/page.js) | Sends a supported key to the focused element. |
| [debug](extension/worker.js) | Captures bounded console, exception and network information. |
| [article](extension/instrumentation.js) | Extracts article Markdown, attribution and completeness warnings. |
| [component](extension/instrumentation.js) | Inspects a component's structure, appearance and accessibility. |
| [animation](extension/instrumentation.js) | Captures animation metadata, style samples and optional visual frames. |
| [start_observation](extension/instrumentation.js) | Starts collecting bounded page events in an approved tab. |
| [get_observation](extension/instrumentation.js) | Retrieves events from an observation session. |
| [stop_observation](extension/instrumentation.js) | Stops an observation session and returns its events. |
| [history](extension/instrumentation.js) | Reads an opt-in rolling timeline of recent page events. |
| [record_workflow](extension/instrumentation.js) | Records same-document interactions as a declarative workflow. |
| [stop_workflow](extension/instrumentation.js) | Stops workflow recording and returns its definition. |
| [replay](billy/workflows.py) | Replays or dry-runs a validated workflow through Billy tools. |
| [generate_tool](billy/workflows.py) | Previews or registers a workflow as a local tool with explicit approval. |

These are CLI commands with JSON arguments, not individually registered MCP tools. Responses contain `result` or `error.code` and `error.message`; errors exit nonzero. Use returned tab IDs and fresh element references: another read or navigation invalidates old references.

The simplified names replace the previous tool names without aliases. Reload the extension, refresh installed agent skills, and update saved workflow definitions to use the names above.

Supported keys: `Enter`, `Escape`, `Tab`, `ArrowUp`, `ArrowDown`, `ArrowLeft`, `ArrowRight`, `Backspace`, `Delete`, `Home`, and `End`. Synthetic key events do not perform native editing or Tab focus changes. Billy does not expose arbitrary JavaScript, iframe interactions, uploads, general-purpose downloads, or desktop control. Debug capture observes current activity, not historical logs, and omits network headers, bodies, and cookies.

Use `billy tools list` and `billy tools describe NAME` to discover commands and their schemas. The [generated tool reference](docs/tools.md) covers all options and limits.

## Getting started

Requires **Google Chrome 116+** and **Python 3.11+** on macOS or Linux. Windows is not supported. The Python bridge uses Pydantic and JSON Schema validation. The Chrome extension needs no build step; uv and browser testing dependencies are optional.

1. Clone the code into a stable location and install the Python package:

   ```bash
   git clone https://github.com/oxmonty/billy.git
   cd billy
   make install
   billy --help
   ```

   `make install` requires [uv](https://docs.astral.sh/uv/getting-started/installation/) and installs the CLI in an isolated tool environment, linked to this checkout. You can run `billy` from any directory without activating a virtual environment. Keep the checkout available; source edits take effect without reinstalling. If uv warns that its executable directory is missing from PATH, run `uv tool update-shell` and open a new terminal.

   Without uv, use the existing virtual-environment setup instead:

   ```bash
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install -e .
   ```

2. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked**, and select the checkout's `extension` folder. The extension is named **Billy**, with ID `fgahhfdnbefbjglmhnhpfmcdejppbehh`.

3. Preview the native host registration, then install it:

   ```bash
   billy install
   billy install --apply
   ```

   This creates a per-user Chrome native messaging registration and launcher. No administrator access is needed. The installer protects unrelated registrations. Use `--extension-id ID` if your extension ID differs.

4. Reload Billy in `chrome://extensions`. Pin it in Chrome's Extensions menu and click its icon to open the side panel. It connects automatically; use **Connect** if a previous connection failed or was manually disconnected.

5. Check the connection and install your agent skill, then start a new agent session:

   ```bash
   billy doctor
   billy skill install --agent codex
   # For Claude Code instead:
   billy skill install --agent claude
   ```

   To replace an existing skill, run `billy skill install --agent codex --upgrade` (or `--agent claude`). This replaces the whole skill directory, including obsolete files, and returns a backup path under `~/.codex/skill-backups/` or `~/.claude/skill-backups/`. Backups stay outside the skill search path; custom instructions remain available there. Without `--upgrade`, existing installations are protected. Other harnesses can use the CLI directly and follow the [skill's tool instructions](skills/billy/SKILL.md).

To upgrade, update the package, preview `billy install --upgrade`, then run `billy install --upgrade --apply` and reload the extension. Legacy native host registrations, socket paths and saved site grants remain compatible. The repository's `skills/billy/scripts/` entry points still work after installing the package dependencies. Legacy `codex-chrome` skill folders are left untouched; review and remove them separately if they duplicate Billy instructions.

To uninstall, preview `billy uninstall`, then run `billy uninstall --apply`. Remove the Chrome extension, agent skill and Python package separately (`uv tool uninstall billy` for a `make install` installation). Saved workflows and artifacts under `~/.local/share/billy/` are preserved.

By default, Billy opens a permission popup before reading or acting on a new origin. Choose **Always allow this site** to stop repeated prompts for that exact scheme, host, and port; revoke it later under **Allowed sites**. **Allow once** approves the pending request or coalesced requests for that origin. Closing or denying the popup cancels those requests; unrelated operations can continue. Failed popup creation retries within the original deadline and leaves requests available in the side panel.

To skip Billy's site approval popups for all HTTP(S) sites, explicitly enable unsafe browsing in the environment that runs the CLI or launches your agent:

```bash
export ALLOW_UNSAFE_BROWSING=1
```

Only the value `1` enables it. A bare `export ALLOW_UNSAFE_BROWSING` does not enable it unless the variable already has that value. The setting is visible in the panel, applies to each CLI request, does not save site grants, and retains Billy tab isolation, URL validation, and cancellation checks. It allows an agent to read and act on sites using your existing signed-in sessions without another Billy prompt, so enable it only for an agent you trust. Chrome's own permission dialogs and restrictions still apply.

Run `unset ALLOW_UNSAFE_BROWSING` to restore normal site approvals for subsequent CLI requests. Restart an agent launched with the variable to change its inherited environment; exporting it in another terminal does not update an already-running desktop app. After updating Billy, reload the extension, reconnect the host, and refresh the installed skill copy so all components use the new code.

See [setup and troubleshooting](skills/billy/references/setup.md) for connection errors and multiple Chrome profiles.

## Usage

> "Open a billy window for Hacker News and read the top three stories."

In Codex, you can explicitly select the skill:

> "Use $billy to open Hacker News and read the top three stories."

Billy creates or reuses its tab group in Chrome; it does not create a separate browser application. Leave the group open to reuse it later.

For direct CLI use after installation:

```bash
billy call list_tabs --args '{"createIfEmpty":true}'
# Replace 123 with the returned tabId.
billy call navigate --args '{"tabId":123,"url":"https://news.ycombinator.com/"}'
billy call read --args '{"tabId":123}'
billy call refresh --args '{"tabId":123,"hard":true}'
billy call screenshot --args '{"tabId":123}'
```

Running `billy` without arguments shows help. Browser commands offer a numbered host picker in an interactive terminal when multiple hosts are reachable. Use `--socket PATH` to select explicitly or when running from a script or agent. Unreachable stale sockets are ignored; live hosts are preserved. Screenshots return a local path; `--output PATH` chooses a new file without overwriting an existing one. Discovery and connection failures can retry before a request is sent. Browser operations are never blindly repeated; `OUTCOME_UNKNOWN` means a mutation may have completed before its response was lost. Verify page state after actions, and review captured content before sharing it: signed-in pages, HTML, console output, and screenshots may contain private data.

Independent tabs can run concurrently; same-tab mutations and foreground actions remain ordered. Recording is opt-in and visible in the panel. Observations and history stop on affected navigation, revocation or disconnection. Review workflow recordings and use a dry run before replay; registering a generated tool requires explicit approval.

To record the visible tab and save a web player:

```bash
billy call start --args '{"tabId":123,"durationMs":30000,"fps":5}'
# Replace RECORDING_ID with the returned recordingId.
billy call pause --args '{"recordingId":"RECORDING_ID"}'
billy call resume --args '{"recordingId":"RECORDING_ID"}'
billy call stop --args '{"recordingId":"RECORDING_ID"}'
```

Open the returned `player.path` in Chrome to play, pause or seek the recording. **Export MP4** encodes it at playback speed; keep the player visible until it finishes. Export requires a browser with a supported MP4 encoder. The browser chooses the downloaded MP4's location according to its download settings.

Stopped frames remain available for 60 seconds so you can retry `stop` if saving fails. Retrieving them does not extend that window. Use **Discard recording** in the extension panel to release them sooner.

Visual recordings contain silent screenshot samples, not audio or frame-perfect video. Defaults are 5 frames per second and a 30-second wall-clock limit; options allow 1–10 FPS and up to 60 seconds, including pauses. The 1.5-million-character frame budget can end a recording sooner. Same-origin navigation can continue recording; crossing origins, revoking access, closing the tab or disconnecting discards it. Event observations and declarative workflows are separate tools.

Players are saved under `~/.billy/tmp/run/{id}/player.html` with a default expiry of three days. On `stop`, use `--recording-dir ROOT` and `--recording-expiry-days DAYS` to override the location and expiry, or set `BILLY_RECORDING_DIR` and `BILLY_RECORDING_EXPIRY_DAYS`; CLI flags take precedence. `stop` rejects `--output`. Saving another recording cleans up expired owned runs in the selected directory; no cleanup runs in the background. Downloaded MP4 files are separate and are not deleted by Billy. Recording and export require neither Playwright nor FFmpeg at runtime.

To discover and use the new inspection tools:

```bash
billy version
billy tools list
billy tools describe article
billy call article --args '{"tabId":123}' --format markdown
billy call component --args '{"tabId":123,"selector":"main","includeScreenshot":true}'
```

The [skill](skills/billy/SKILL.md) includes agent instructions; [architecture and configuration](docs/architecture.md) explain the bridge, permissions and artifact retention. See [demonstrations](docs/demonstrations.md) for practical examples, [roadmap status](docs/roadmap-status.md) for remaining work and [privacy and release preparation](docs/privacy.md) for distribution details.

To run the tests and development checks:

```bash
python -m pip install -e '.[dev]'
ruff check .
ruff format --check .
python scripts/sync_registry.py --check
python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/*.test.mjs
```

Optional real Chromium tests use an isolated profile and local fixtures:

```bash
python -m pip install -e '.[browser]'
python -m playwright install chromium
BILLY_BROWSER_TESTS=1 python -m unittest discover -s tests -p 'test_*.py' -v
```

Edit `tools.json`, then run `python scripts/sync_registry.py` to update packaged registries and tool references. Run `python scripts/benchmark.py` to measure CLI startup. Neither uv nor Playwright is required at runtime.

## License

Licensed under the [MIT license](https://github.com/oxmonty/billy/blob/master/LICENSE).

Bundled Mozilla Readability retains its [Apache-2.0 licence](extension/vendor/Readability.LICENSE.md).
