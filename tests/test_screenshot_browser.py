"""Opt-in native-DPI viewport and full-page screenshot integration."""

import functools
import http.server
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest


@unittest.skipUnless(os.environ.get("BILLY_BROWSER_TESTS") == "1", "optional real browser tests")
class ScreenshotBrowserTests(unittest.TestCase):
    def test_retina_screenshots_preserve_viewport_and_include_full_page(self):
        from playwright.sync_api import sync_playwright

        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
            directory = Path(temporary)
            (directory / "index.html").write_text(
                '<body style="margin:0"><div style="height:1000px;background:red"></div>'
                '<div style="height:1000px;background:blue"></div>'
                '<div style="height:1000px;background:lime"></div>'
                '<button id="move" style="position:fixed;top:220px;left:1100px;width:160px;height:60px">Move cursor</button></body>'
            )

            class Handler(http.server.SimpleHTTPRequestHandler):
                def log_message(self, *_args):
                    pass

            server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), functools.partial(Handler, directory=temporary)
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            extension = directory / "extension"
            shutil.copytree(root / "extension", extension)
            source = extension / "worker.js"
            source.write_text(
                source.read_text() + "\nglobalThis.createTestController=createController;"
            )
            context = playwright.chromium.launch_persistent_context(
                str(directory / "profile"),
                channel="chromium",
                headless=True,
                no_viewport=True,
                args=[
                    "--force-device-scale-factor=2",
                    "--silent-debugger-extension-api",
                    "--window-size=1440,900",
                    f"--disable-extensions-except={extension}",
                    f"--load-extension={extension}",
                ],
            )
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                worker = (
                    context.service_workers[0]
                    if context.service_workers
                    else context.wait_for_event("serviceworker")
                )
                worker.evaluate(
                    """async origin => {
                      await chrome.storage.local.set({codexOrigins:[origin]});
                      globalThis.testController=createTestController(chrome);
                      await testController.ready;
                    }""",
                    origin,
                )

                def call(tool, args):
                    response = worker.evaluate(
                        "({tool,args})=>testController.request({id:crypto.randomUUID(),tool,args,expiresAt:Date.now()+20000})",
                        {"tool": tool, "args": args},
                    )
                    self.assertNotIn("error", response, response)
                    return response["result"]

                tab = call("create_tab", {})["tabId"]
                call("navigate", {"tabId": tab, "url": origin + "/index.html"})
                page = context.pages[-1]
                page.wait_for_url(origin + "/index.html")
                page.wait_for_load_state()
                page.evaluate("""() => new Promise(resolve => {
                  addEventListener('scroll', resolve, {once:true});
                  scrollTo(0,1100);
                })""")
                viewport = page.evaluate("[innerWidth,innerHeight,devicePixelRatio,scrollY]")
                self.assertEqual(viewport[2:], [2, 1100])
                self.assertFalse(
                    worker.evaluate("id=>chrome.tabs.get(id).then(tab=>tab.active)", tab)
                )
                page.evaluate("""() => {
                  window.captureEvents=[];
                  for(const type of ['resize','scroll']) addEventListener(type,()=>captureEvents.push(type));
                  visualViewport.addEventListener('resize',()=>captureEvents.push('visualResize'));
                }""")
                viewport_shot = call("screenshot", {"tabId": tab})
                self.assertEqual(page.evaluate("captureEvents"), [])
                full_shot = call("screenshot", {"tabId": tab, "fullViewport": True})
                self.assertEqual(
                    page.evaluate("[innerWidth,innerHeight,devicePixelRatio,scrollY]"), viewport
                )

                def decode(data):
                    return page.evaluate(
                        """async data => {
                          const image=await createImageBitmap(new Blob([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],{type:'image/jpeg'}));
                          const canvas=document.createElement('canvas');canvas.width=image.width;canvas.height=image.height;
                          const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
                          const result={width:image.width,height:image.height,first:[...ctx.getImageData(10,10,1,1).data],last:[...ctx.getImageData(10,image.height-10,1,1).data]};
                          image.close();return result;
                        }""",
                        data,
                    )

                visible = decode(viewport_shot["data"])
                self.assertEqual(
                    (visible["width"], visible["height"]), (viewport[0] * 2, viewport[1] * 2)
                )
                self.assertGreater(visible["first"][2], 200)
                full = decode(full_shot["data"])
                self.assertEqual((full["width"], full["height"]), (viewport[0], 3000))
                self.assertGreater(full["first"][0], 200)
                self.assertGreater(full["last"][1], 200)
                self.assertFalse(
                    worker.evaluate("id=>chrome.tabs.get(id).then(tab=>tab.active)", tab)
                )
            finally:
                context.close()
                server.shutdown()
                server.server_close()
                thread.join()
