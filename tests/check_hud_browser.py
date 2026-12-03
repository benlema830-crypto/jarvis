"""Manual integration check using installed Edge; no real services or credentials."""
from pathlib import Path
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hud
import preferences
import context
from check_brain_browser import CHROME
from playwright.sync_api import expect, sync_playwright

def main():
    if not CHROME:
        print("SKIP: Chrome/Edge not found")
        return
    with tempfile.TemporaryDirectory(prefix="jarvis-ui-") as temp:
        folder = Path(temp)
        server = ThreadingHTTPServer(("127.0.0.1", 0), hud._Handler)
        server.daemon_threads = True
        port = server.server_port
        try:
            with mock.patch.object(preferences, "PATH", folder / "preferences.json"), \
                 mock.patch.object(hud, "voice_settings", return_value={}), \
                 mock.patch.object(hud, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"}), \
                 mock.patch.object(hud, "_state", "standby"), \
                 mock.patch.object(hud, "info", {"ears": "CPU"}), \
                 mock.patch.object(hud, "_intel_cache", (0.0, None)), \
                 mock.patch.object(hud, "status", return_value={}), \
                 mock.patch.object(context, "weather", return_value="Weather test"), \
                 mock.patch.object(context, "fetch_calendar", return_value=context.icalendar.Calendar()), \
                 mock.patch.object(hud, "commands") as commands:
                preferences.update(listening_mode="wake", calendar_urls=[])
                threading.Thread(target=server.serve_forever, daemon=True).start()
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=str(CHROME), headless=True)
                    page = browser.new_page(viewport={"width": 1440, "height": 1000})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.route("**/sessions", lambda route: route.fulfill(json={"sessions": []}))
                    page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded")
                    toggle = page.locator("#listenToggle")
                    toggle.click()
                    expect(toggle).to_have_attribute("aria-checked", "true")
                    toggle.click()
                    expect(toggle).to_have_attribute("aria-checked", "false")
                    page.locator("#calendarSettings summary").click()
                    url = page.locator("#calendarUrl")
                    url.fill("https://example.com/private-test.ics")
                    url.press("/")
                    expect(url).to_be_focused()
                    url.press("Backspace")
                    page.locator("#calendarConnect").click()
                    disconnect = page.locator("#calendarDisconnect")
                    expect(disconnect).to_be_visible()
                    expect(url).to_have_value("")
                    disconnect.click()
                    expect(disconnect).to_be_hidden()
                    assert not errors, errors
                    browser.close()
                assert preferences.listening_mode() == "wake"
                assert context.calendar_urls() == []
                commands.put.assert_not_called()
                print("Browser passed: listening toggle, calendar connect/disconnect, private URL clearing, input focus, no accidental commands.")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
