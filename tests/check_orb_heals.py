"""The corner orb's page builds itself again after one of its files failed to load.

Run:  .venv\\Scripts\\python.exe tests\\check_orb_heals.py      (prints PASS or what went wrong)

Drives the real page (hud/brain.html, with ?compact=1 as the desktop app opens it) in headless Chrome against the
fake backend of check_brain_browser.py. Each file in turn is refused once, the way a page server restarting under
a reload refuses it, and the page must come back as the orb: compact, with its Mic, Open and Hide buttons.
Not part of scripts/run_tests.py: it needs Chrome.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_brain_browser as fake      # noqa: E402

FILES = ("experience.js", "brain.js", "panels.js", "brain.css")
IS_ORB = "document.body.classList.contains('compact-orb') && !!document.querySelector('.orb-chrome')"


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: Playwright is not installed")
        return 0
    server = fake.serve(with_checks=False)
    url = f"http://127.0.0.1:{server.server_port}/?compact=1"
    wrong = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            for name in FILES:
                page = browser.new_page(viewport={"width": 250, "height": 290})
                refused = []

                def once(route, refused=refused):
                    if refused:
                        return route.continue_()
                    refused.append(1)
                    return route.abort()
                page.route("**/" + name, once)
                page.goto(url, wait_until="domcontentloaded")
                try:
                    page.wait_for_function(IS_ORB, timeout=15000)
                    if page.evaluate("sessionStorage.getItem('jarvis.loadRetries')") is not None:
                        page.wait_for_function("sessionStorage.getItem('jarvis.loadRetries') === null", timeout=5000)
                except Exception as error:
                    wrong.append(f"{name}: {str(error).splitlines()[0]}")
                page.close()
            page = browser.new_page(viewport={"width": 250, "height": 290})       # a file that never arrives
            loads = []
            page.on("framenavigated", lambda frame: loads.append(frame.url))
            page.route("**/experience.js", lambda route: route.abort())
            page.add_init_script("sessionStorage.getItem('jarvis.loadRetries') === null && sessionStorage.setItem('jarvis.loadRetries', '5')")
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(4000)
            if page.evaluate("sessionStorage.getItem('jarvis.loadRetries')") != "6":
                wrong.append("a file that never arrives: the count of tries did not stop at 6")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    print("PASS" if not wrong else "FAIL: " + "; ".join(wrong))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
