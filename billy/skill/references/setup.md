# Setup and troubleshooting

Requires Python 3.11+ and Chrome 116+ on macOS or Linux. From the checkout, run `make install` (requires uv), then `billy --help`. This installs an editable CLI on your user PATH without environment activation. If uv reports its executable directory is missing from PATH, run `uv tool update-shell` and open a new terminal. Without uv, install into an activated virtual environment with `python -m pip install -e .`. For development use `uv sync --group dev` and `uv run billy`. uv is optional; Pydantic and JSON Schema validation are runtime dependencies.

1. Load the repository's `extension/` folder through Chrome's **Load unpacked** control.
2. Run `billy install` to preview the native host registration; run `billy install --apply` to write it. Use `--extension-id ID` if the extension ID differs.
3. Reload the extension and connect from Billy's side panel.
4. Run `billy doctor`. It checks the local registration, private socket, and extension protocol handshake.
5. Run `billy skill install --agent codex` or `billy skill install --agent claude` and restart the agent session.

The CLI is independent of the skill folder. Compatibility scripts remain in a cloned repository at `skills/billy/scripts/` and require the Python dependencies to be installed.

For an upgrade, install the updated package, preview `billy install --upgrade`, then run `billy install --upgrade --apply`. This only replaces a verified Billy registration. Existing legacy host names, socket paths, and origin grants remain compatible. Reload the unpacked extension after updates. Use `billy skill install --agent codex --upgrade` (or `--agent claude`) to replace the entire installed skill. The previous directory, including custom files and obsolete scripts, is backed up under the agent directory's `skill-backups/` folder and the backup path is returned as JSON. Backup folders are outside `skills/` so agents do not load duplicate instructions. Failed replacements restore the previous skill; symlinked skill directories are refused. Legacy `codex-chrome` folders, workflows, artifacts and other skills are left untouched.

`billy uninstall` previews native registration removal; `billy uninstall --apply` removes only verified Billy registration files. Remove the Chrome extension through Chrome, remove `~/.codex/skills/billy` or `~/.claude/skills/billy` if desired, and uninstall the package using the installer that created it. Uninstall does not erase artifacts, workflow files, or Chrome settings.

Bare `billy` shows help. With multiple reachable hosts, browser commands show a numbered picker when stdin and stderr are terminals. Scripts and agents must use `--socket PATH` after the user identifies the intended profile. Workflows keep the selected host for all steps. Socket files require ownership by the current user, mode 0600, and a parent directory with mode 0700. Discovery ignores sockets whose listeners have gone away, without deleting them or replacing live hosts. Busy or permission-restricted sockets are not treated as stale.

No configuration file is required. Optional overrides live at `~/.config/billy/config.toml`, selected by `--config PATH` or `BILLY_CONFIG`. Environment values use names such as `BILLY_HOST__TIMEOUT=120` and JSON values for booleans/lists. Host configuration is loaded when Chrome launches the native host; reconnect after changes. Tool disabling uses `[tools] disabled = ["fill"]`. Chrome's origin grants remain controlled by the extension.

A permission popup failure leaves requests visible in the side panel. Reopen there if needed. Denial or popup dismissal must not be retried automatically. Timeout, disconnection and `OUTCOME_UNKNOWN` can mean an action already happened: inspect the page before another mutation.

If `billy status` reports `PROTOCOL_MISMATCH` or an older host responds with `Unknown or unsupported tool`, run `billy install --upgrade --apply`, load or reload this checkout's `extension/` folder in `chrome://extensions`, then reconnect. Installing the CLI alone does not replace an already-running native host or extension.
