"""Opt-in tests for scrolling through the actual browser layout and event loop."""

import os
from pathlib import Path
import unittest


@unittest.skipUnless(os.environ.get("BILLY_BROWSER_TESTS") == "1", "optional real browser tests")
class ScrollBrowserTests(unittest.TestCase):
    def test_scroll_moves_viewport_without_changing_focus_and_validates_before_action(self):
        from playwright.sync_api import sync_playwright

        source = (Path(__file__).resolve().parents[1] / "extension/scroll.js").read_text()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 640, "height": 480})
                page.set_content(
                    "<style>body{margin:0;width:1200px;height:3000px}</style>"
                    '<input id="focused" style="position:fixed;top:10px;left:10px">'
                )
                page.add_script_tag(content=source.replace("export function ", "function "))
                page.locator("#focused").focus()
                instant = page.evaluate(
                    "() => scrollPage({deltaX:100,deltaY:300,behavior:'instant'},location.href,Date.now()+3000)"
                )
                self.assertEqual(instant, {"scrollX": 100, "scrollY": 300, "completed": True})
                smooth = page.evaluate(
                    "() => scrollPage({deltaY:600},location.href,Date.now()+3000)"
                )
                self.assertEqual(smooth, {"scrollX": 100, "scrollY": 900, "completed": True})
                self.assertEqual(page.evaluate("document.activeElement.id"), "focused")
                bottom = page.evaluate(
                    "() => scrollPage({deltaY:10000,behavior:'instant'},location.href,Date.now()+3000)"
                )
                self.assertTrue(bottom["completed"])
                self.assertEqual(
                    bottom["scrollY"],
                    page.evaluate(
                        "document.scrollingElement.scrollHeight-document.scrollingElement.clientHeight"
                    ),
                )
                no_change = page.evaluate(
                    "() => scrollPage({deltaY:600},location.href,Date.now()+3000)"
                )
                self.assertEqual(no_change, bottom)
                errors = page.evaluate(
                    """() => {
                      const values = [{deltaY:10001},{deltaX:Infinity},{deltaY:'20'},
                        {deltaY:NaN},{deltaY:null},{behavior:'auto'}];
                      const errors = values.map(args => {
                        try { scrollPage(args,location.href,Date.now()+3000); }
                        catch(error) { return error.code; }
                      });
                      for (const [url,deadline] of [[location.href,Date.now()-1],
                          ['https://different.example/',Date.now()+3000]]) {
                        try { scrollPage({},url,deadline); }
                        catch(error) { errors.push(error.code); }
                      }
                      return errors;
                    }"""
                )
                self.assertEqual(
                    errors,
                    ["INVALID_ARGUMENT"] * 6 + ["REQUEST_TIMEOUT", "PAGE_CHANGED"],
                )
                self.assertEqual(page.evaluate("scrollY"), bottom["scrollY"])
                page.emulate_media(reduced_motion="reduce")
                reduced = page.evaluate(
                    "() => { const result=scrollPage({deltaY:-500},location.href,Date.now()+3000);"
                    "return {isPromise:result instanceof Promise,...result}; }"
                )
                self.assertFalse(reduced["isPromise"])
                self.assertTrue(reduced["completed"])
                self.assertEqual(reduced["scrollY"], bottom["scrollY"] - 500)
                self.assertEqual(page.evaluate("document.activeElement.id"), "focused")
            finally:
                browser.close()
