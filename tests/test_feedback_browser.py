"""Opt-in browser regression for cursor feedback without a yellow page border."""

import base64
import os
from pathlib import Path
import unittest


@unittest.skipUnless(os.environ.get("BILLY_BROWSER_TESTS") == "1", "optional real browser tests")
class FeedbackBrowserTests(unittest.TestCase):
    def test_feedback_has_no_border_and_keeps_cursor_and_click_ring(self):
        from playwright.sync_api import sync_playwright

        root = Path(__file__).resolve().parents[1]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 640, "height": 480})
                page.emulate_media(reduced_motion="reduce")
                page.set_content(
                    '<body style="margin:0;background:white">'
                    '<button style="margin:100px">Click</button></body>'
                )
                for name in ("page.js",):
                    page.add_script_tag(
                        content=(root / "extension" / name)
                        .read_text()
                        .replace("export function ", "function ")
                    )
                page.evaluate("() => pageOperation('read', {}, location.href, Date.now() + 5000)")

                def corner():
                    data = base64.b64encode(page.screenshot()).decode()
                    return page.evaluate(
                        """async data => {
                          const image = new Image(); image.src = 'data:image/png;base64,' + data;
                          await image.decode();
                          const canvas = document.createElement('canvas');
                          canvas.width = image.width; canvas.height = image.height;
                          const context = canvas.getContext('2d'); context.drawImage(image, 0, 0);
                          return [...context.getImageData(1, 1, 1, 1).data];
                        }""",
                        data,
                    )

                self.assertEqual(corner(), [255, 255, 255, 255])
                page.evaluate(
                    "() => pageOperation('click', {selector:'button'}, location.href, Date.now() + 5000)"
                )
                self.assertEqual(corner(), [255, 255, 255, 255])
                self.assertEqual(
                    page.evaluate(
                        "() => [getComputedStyle(__billyFeedback.cursor).display, "
                        "__billyFeedback.ring.isConnected, getComputedStyle(__billyFeedback.host).boxShadow]"
                    ),
                    ["block", True, "none"],
                )
                # An existing page may still hold an overlay from the previous extension code.
                page.evaluate("""() => {
                  const overlay = __billyFeedback;
                  overlay.host.style.setProperty('box-shadow','inset 0 0 0 3px #facc15','important');
                  overlay.border = document.createElement('div'); overlay.shadow.append(overlay.border);
                  overlay.pulse = overlay.border.animate([{opacity:0},{opacity:1}], {duration:100,iterations:Infinity});
                  pageOperation('read', {}, location.href, Date.now()+5000);
                }""")
                self.assertEqual(corner(), [255, 255, 255, 255])
                self.assertTrue(page.evaluate("!__billyFeedback.border && !__billyFeedback.pulse"))
            finally:
                browser.close()
