"""Keeps one virtual controller connected and takes commands on 127.0.0.1:7791.

A browser binds a controller when it appears; one that comes and goes with every script is easy to miss.
This holds it steady so separate commands can press buttons on the same controller.

    python -m gamepilot.padserver
    POST /tap {"name": "start", "hold": 0.15}    POST /set {"rx": 1.0, "buttons": ["a"]}    POST /neutral    POST /quit
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .pad import Pad

PORT = 7791


class RemotePad:
    """The same calls as Pad, sent to a running pad server (so the pilot can come and go under one controller)."""

    def __init__(self) -> None:
        import httpx

        self._c = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=2.0)

    @staticmethod
    def available() -> bool:
        import socket

        with socket.socket() as s:
            s.settimeout(0.3)
            return s.connect_ex(("127.0.0.1", PORT)) == 0

    def set(self, buttons=None, **axes) -> None:
        body = dict(axes)
        if buttons is not None:
            body["buttons"] = sorted(buttons)
        self._c.post("/set", json=body)

    def tap(self, name: str, hold: float = 0.08) -> None:
        self._c.post("/tap", json={"name": name, "hold": hold})

    def neutral(self) -> None:
        try:
            self._c.post("/neutral", json={})
        except Exception:
            pass

    def slot(self) -> int | None:
        """Which XInput slot the server's controller is in, so the pilot can tell it from the owner's."""
        try:
            return self._c.post("/neutral", json={}).json().get("slot")
        except Exception:
            return None


def main() -> None:
    from . import xinput

    before = xinput.connected()
    pad = Pad()
    mine = [s for s in xinput.connected() if s not in before]
    slot = mine[0] if mine else None
    done = threading.Event()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            try:
                if self.path == "/tap":
                    pad.tap(body["name"], float(body.get("hold", 0.12)))
                elif self.path == "/set":
                    buttons = body.pop("buttons", None)
                    pad.set(buttons=set(buttons) if buttons is not None else None, **body)
                elif self.path == "/neutral":
                    pad.neutral()
                elif self.path == "/quit":
                    pad.neutral()
                    done.set()
                else:
                    raise KeyError(self.path)
                out, code = {"ok": True, "axes": pad.axes, "held": sorted(pad.held), "slot": slot}, 200
            except Exception as e:
                out, code = {"error": repr(e)}, 400
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"virtual controller connected in slot {slot}; commands on 127.0.0.1:{PORT}", flush=True)
    done.wait()
    srv.shutdown()


if __name__ == "__main__":
    main()
