"""Optional unpacked-extension test in an isolated Chromium profile."""

import functools
import http.server
import os
import shutil
from pathlib import Path
import tempfile
import threading
import unittest


@unittest.skipUnless(os.environ.get("BILLY_BROWSER_TESTS") == "1", "optional real browser tests")
class ExtensionBrowserTests(unittest.TestCase):
    def test_real_extension_navigation_article_and_refresh(self):
        from playwright.sync_api import sync_playwright

        root = Path(__file__).resolve().parents[1]

        class Handler(http.server.SimpleHTTPRequestHandler):
            asset_version = 1
            asset_requests = 0

            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path.startswith("/refresh.html"):
                    body = b'<html><body><script src="/cached.js"></script></body></html>'
                    content_type = "text/html"
                    cache_control = "no-store"
                elif self.path == "/cached.js":
                    Handler.asset_requests += 1
                    body = f"window.assetVersion = {Handler.asset_version};".encode()
                    content_type = "application/javascript"
                    cache_control = "public, max-age=3600"
                else:
                    return super().do_GET()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache_control)
                self.end_headers()
                self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Handler, directory=str(root / "demos"))
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        with tempfile.TemporaryDirectory() as profile, sync_playwright() as playwright:
            extension = Path(profile) / "extension"
            shutil.copytree(root / "extension", extension)
            worker_source = extension / "worker.js"
            worker_source.write_text(
                worker_source.read_text()
                + "\nglobalThis.createTestController = createController;\n"
            )
            context = playwright.chromium.launch_persistent_context(
                str(Path(profile) / "profile"),
                channel="chromium",
                headless=True,
                args=[
                    f"--disable-extensions-except={extension}",
                    f"--load-extension={extension}",
                ],
            )
            try:
                worker = (
                    context.service_workers[0]
                    if context.service_workers
                    else context.wait_for_event("serviceworker")
                )
                worker.evaluate(
                    """async origin => {
                  await chrome.storage.local.set({codexOrigins: [origin]});
                  globalThis.testController = createTestController(chrome);
                  await testController.ready;
                }""",
                    origin,
                )

                def call(tool, args):
                    result = worker.evaluate(
                        """async ({tool,args}) => testController.request({id:crypto.randomUUID(),tool,args,expiresAt:Date.now()+10000})""",
                        {"tool": tool, "args": args},
                    )
                    self.assertNotIn("error", result, result)
                    return result["result"]

                tab = call("create_tab", {})["tabId"]
                call("navigate", {"tabId": tab, "url": origin + "/fixture.html"})
                page = (
                    next(page for page in context.pages if page.url.startswith(origin))
                    if any(page.url.startswith(origin) for page in context.pages)
                    else context.pages[-1]
                )
                page.wait_for_url(origin + "/fixture.html")
                page.wait_for_load_state()
                result = call("article", {"tabId": tab, "url": origin + "/fixture.html"})
                self.assertEqual(result["status"], "complete")
                self.assertIn("Understanding a browser interaction", result["content"])
                call("click", {"tabId": tab, "selector": "#open"})
                result = call("component", {"tabId": tab, "selector": "#palette"})
                self.assertGreater(result["rect"]["height"], 0)
                self.assertIn("Command palette", result["html"])
                call("click", {"tabId": tab, "selector": "#close"})
                capture = call(
                    "animation",
                    {
                        "tabId": tab,
                        "selector": "#palette",
                        "durationMs": 500,
                        "trigger": {"type": "click", "selector": "#open"},
                        "capture": ["frames", "computedStyles", "animations"],
                    },
                )
                self.assertGreater(len(capture["frames"]), 2)
                self.assertTrue(
                    all(frame["mimeType"] == "image/jpeg" for frame in capture["frames"])
                )

                with page.expect_event("load"):
                    call("navigate", {"tabId": tab, "url": origin + "/refresh.html"})
                self.assertEqual(page.evaluate("window.assetVersion"), 1)
                page.evaluate("window.refreshMarker = true")
                with page.expect_event("load"):
                    refreshed = call("refresh", {"tabId": tab})
                self.assertEqual(refreshed["tabId"], tab)
                self.assertFalse(refreshed["hard"])
                self.assertIsNone(page.evaluate("window.refreshMarker"))
                self.assertEqual(page.evaluate("window.assetVersion"), 1)

                Handler.asset_version = 2
                cached_requests = Handler.asset_requests
                # A fresh navigation proves the old script is still in Chrome's HTTP cache.
                with page.expect_event("load"):
                    call("navigate", {"tabId": tab, "url": origin + "/refresh.html?cached"})
                self.assertEqual(page.evaluate("window.assetVersion"), 1)
                self.assertEqual(Handler.asset_requests, cached_requests)
                with page.expect_event("load"):
                    refreshed = call("refresh", {"tabId": tab, "hard": True})
                self.assertEqual(refreshed["tabId"], tab)
                self.assertTrue(refreshed["hard"])
                self.assertEqual(page.evaluate("window.assetVersion"), 2)
                self.assertEqual(Handler.asset_requests, cached_requests + 1)

                started = call("start", {"tabId": tab, "durationMs": 10000, "fps": 10})
                self.assertEqual(started["state"], "recording")
                self.assertEqual(started["frameCount"], 1)
                recording = {"recordingId": started["recordingId"]}
                self.assertEqual(call("pause", recording)["state"], "paused")
                page.evaluate("document.body.style.backgroundColor = 'red'")
                self.assertEqual(call("resume", recording)["state"], "recording")
                worker.evaluate(
                    """id => new Promise((resolve, reject) => {
                      const poll = setInterval(() => {
                        const video = testController.state().videos.find(v => v.recordingId === id);
                        if (video?.frameCount > 1) { clearInterval(poll); clearTimeout(timeout); resolve(); }
                      }, 20);
                      const timeout = setTimeout(() => { clearInterval(poll); reject(new Error('No changed video frame')); }, 5000);
                    })""",
                    started["recordingId"],
                )
                stopped = call("stop", recording)
                self.assertEqual(stopped["state"], "stopped")
                self.assertGreaterEqual(len(stopped["frames"]), 2)
                self.assertNotEqual(stopped["frames"][0]["data"], stopped["frames"][-1]["data"])
                self.assertEqual(call("stop", recording), stopped)
                self.assertEqual(
                    worker.evaluate("testController.state().videos[0].state"), "stopped"
                )

                from billy.config import load_config
                from billy.recording import save_recording
                from unittest.mock import patch

                with patch.dict(os.environ, {"HOME": profile}):
                    artifact = save_recording(stopped, load_config())
                player = context.new_page()
                player.goto(Path(artifact["player"]["path"]).as_uri())
                player.wait_for_function("document.querySelector('canvas').width > 0")
                self.assertIn("Billy", player.title())

            finally:
                context.close()
