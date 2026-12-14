# Privacy and distribution review

Billy connects the user's Chrome profile to local clients running as the same operating-system user. There is no hosted relay, database, API key or telemetry endpoint. Site approvals belong to the extension. Approval does not authorize a task beyond the user's instructions.

The extension requires tabs/tabGroups for its managed group, nativeMessaging for the bridge, scripting and host permissions for approved page operations, storage for grants and settings, sidePanel for controls, and debugger for screenshots and observations. Host access covers all URLs so approval can happen at runtime; explicit origin checks restrict operations to HTTP(S) Billy tabs. Chrome displays its own debugger warning.

Page text, HTML, console messages and screenshots can contain personal information. Event observation metadata omits network bodies, headers, cookies and sensitive input values. Visual recording captures rendered pixels, so those exclusions do not redact visible text, entered values, account details or other private content shown on screen. Review players and exported videos before sharing. Recording must be explicitly started, limited to approved managed tabs, and visibly indicated. It captures no audio.

Visual recordings permit same-origin navigation but are discarded on crossing origins, access revocation, tab closure or disconnection. They are bounded by a 60-second wall-clock maximum and a fixed frame-storage budget. Stopping saves a self-contained local HTML player under `~/.billy/tmp/run/{id}/player.html` by default. Each run expires after three days unless overridden with `--recording-expiry-days` or `BILLY_RECORDING_EXPIRY_DAYS`; `--recording-dir` or `BILLY_RECORDING_DIR` chooses another root. CLI flags take precedence over environment settings. Only saving another recording triggers cleanup of expired owned runs in that root; there is no background deletion service.

The player exports MP4 locally using the browser's encoder, with no upload or hosted conversion service. Its downloads follow the browser's download settings and are outside Billy's expiry cleanup. Deleting a recording run does not delete an exported MP4 or another copy made by the user.

The local socket directory is mode 0700; sockets and generated artifact files are mode 0600. Other applications running as the same OS user remain within the local trust boundary. Never expose the socket through a network proxy.

## Release checklist

- Validate the unpacked extension against real Chrome, including approval denial, revocation, redirects and debugger detachment.
- Complete the Chrome Web Store privacy questionnaire with the actual final permission inventory.
- Supply store artwork, screenshots and a public privacy-policy URL.
- Review dependencies and bundled third-party licences.
- Build and inspect the Python wheel and extension ZIP before publishing.
- Publishing to PyPI and submitting to the Chrome Web Store require the maintainer's accounts and a release decision; this branch does neither automatically.
