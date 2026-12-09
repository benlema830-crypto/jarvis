"""Local knowledge graph and a companion UI for the running Blue Jarvis."""
import ast
import json
from pathlib import Path
from instance_config import BRAIN_PORT as PORT

ROOT = Path(__file__).resolve().parent


def snapshot():
    """Real local data only: project neighborhoods, vault notes, memories, recent turns, tools.

    Edges are resolved note links or collection membership, never inferred relationships.
    """
    nodes = [{"id": "root", "label": "JARVIS", "kind": "Core", "group": "JARVIS",
              "body": "Your local assistant. Notes come from your Obsidian vault; memories and "
                      "conversations are what JARVIS saved locally."}]
    links = []

    def add(key, label, kind, body, parent="root", group=None, kind_link="collection"):
        nodes.append(dict(id=key, label=label, kind=kind, group=group or kind, body=body))
        if parent:
            links.append(dict(source=parent, target=key, kind=kind_link))
        return nodes[-1]

    def read(name):
        try:
            return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    import knowledge
    vault = knowledge.index()
    add("vault", "Obsidian vault", "Core", f"{knowledge.VAULT.name}: your Obsidian vault: editable Markdown notes. Bright links are "
        "real [[wikilinks]] or Markdown links between notes; dim links show which folder a note lives in.",
        group="JARVIS")
    folders, archived = {}, 0
    for note in vault["notes"]:
        top = note["path"].split("/")[0] if "/" in note["path"] else "Notes"
        if top == "Archive":  # imported chat history: searchable, but one node instead of hundreds
            archived += 1
            continue
        if top not in folders:
            folders[top] = add("folder:" + top, top, "Folder", f"Vault folder {top}.", "vault", group=top)
        node = add("note:" + note["path"], note["title"], "Note", note["content"], "folder:" + top, group=top)
        node.update(source=note["path"], uri=note["uri"], modified=note.get("modified"))
    links.extend({"source": "note:" + link["source"], "target": "note:" + link["target"], "kind": "note-link"}
                 for link in vault["links"] if not (link["source"] + "/" + link["target"]).startswith("Archive/")
                 and not link["target"].startswith("Archive/"))
    if archived:
        add("folder:Archive", f"Chat archive ({archived} notes)", "Folder",
            "Imported ChatGPT and Claude conversations, one note per week. Searchable by Jarvis; not drawn note by note.",
            "vault", group="Archive")

    facts = [f for f in read("memory.json")[:200] if isinstance(f, dict) and isinstance(f.get("fact"), str)]
    if facts:
        add("memory", "Long-term memory", "Memory", "Facts JARVIS saved with the remember tool.")
        for i, fact in enumerate(facts):
            add(f"memory-{i}", fact["fact"][:55], "Memory", fact["fact"], "memory")
    turns = [t for t in read("recent_conversation.json")[-20:] if isinstance(t, dict)]
    if turns:
        add("recent", "Conversations", "Conversation", "Recent exchanges saved for continuity.")
        for i, turn in enumerate(turns):
            node = add(f"recent-{i}", str(turn.get("user", "Conversation")), "Conversation",
                f"{turn.get('time', '')}\n\nYou: {turn.get('user', '')}\n\nJarvis: {turn.get('assistant', '')}", "recent")
            node['timestamp'] = turn.get('time')

    tree = ast.parse((ROOT / "tools.py").read_text(encoding="utf-8"))
    registered = set()
    for item in tree.body:
        if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TOOLS" for t in item.targets):
            registered = {n.id for n in item.value.elts if isinstance(n, ast.Name)}
    add("tools", "Tool armory", "Tool", "Capabilities JARVIS can use. These are not your knowledge.")
    for item in tree.body:
        if isinstance(item, ast.FunctionDef) and item.name in registered:
            add("tool-" + item.name, item.name.replace("_", " ").title(), "Tool",
                ast.get_docstring(item) or item.name, "tools")

    import graph_organization
    saved = read('agent_sessions.json')
    sessions = saved.get('sessions', {}) if isinstance(saved, dict) else {}
    graph_organization.organize(nodes, links, sessions.values() if isinstance(sessions, dict) else sessions if isinstance(sessions, list) else ())
    degree = {}
    for link in links:
        for end in (link["source"], link["target"]):
            degree[end] = degree.get(end, 0) + 1
    for node in nodes:
        node["degree"] = degree.get(node["id"], 0)
    return {"nodes": nodes, "links": links, "vault": {"name": knowledge.VAULT.name, "path": str(knowledge.VAULT),
            "notes": len(vault["notes"]), "skipped": vault["skipped"], "unresolved": vault["unresolved"]}}


ASSETS = {"/brain.css": ("brain.css", "text/css"), "/brain.js": ("brain.js", "text/javascript"),
          "/productivity.js": ("productivity.js", "text/javascript"),
          "/automation.js": ("automation.js", "text/javascript"),
          "/panels.js": ("panels.js", "text/javascript"), "/modes.js": ("modes.js", "text/javascript"),
          "/holo.js": ("holo.js", "text/javascript"), "/shell-orb.js": ("shell-orb.js", "text/javascript"),
          "/experience.js": ("experience.js", "text/javascript"),
          "/console.js": ("console.js", "text/javascript"),
          "/cards.js": ("cards.js", "text/javascript"),
          "/workshop.js": ("workshop.js", "text/javascript"),
          "/workshop-frame.html": ("workshop-frame.html", "text/html"),
          "/vendor/three.module.js": ("vendor/three.module.js", "text/javascript"),
          "/vendor/GLTFExporter.js": ("vendor/GLTFExporter.js", "text/javascript"),
          "/vendor/TextureUtils.js": ("vendor/TextureUtils.js", "text/javascript"),
          "/board": ("board.html", "text/html"), "/board.css": ("board.css", "text/css"),
          "/board.js": ("board.js", "text/javascript"),
          # The night display: what the laptop on the shelf shows after dark (night_dash.py has its data).
          "/night": ("night.html", "text/html"), "/night.css": ("night.css", "text/css"),
          "/night.js": ("night.js", "text/javascript"), "/night-kit.js": ("night-kit.js", "text/javascript"),
          "/night-land.js": ("night-land.js", "text/javascript"), "/night-clocks.js": ("night-clocks.js", "text/javascript"),
          "/night-own.js": ("night-own.js", "text/javascript"),
          # The wall: what the bedroom projector shows (wall.py changes it, wall_dash.py has its data).
          "/wall": ("wall.html", "text/html"), "/wall.css": ("wall.css", "text/css"),
          "/wall.js": ("wall.js", "text/javascript"), "/wall-market.js": ("wall-market.js", "text/javascript"),
          "/wall-jarvis.js": ("wall-jarvis.js", "text/javascript"), "/wall-sky.js": ("wall-sky.js", "text/javascript"),
          "/wall-stars.js": ("wall-stars.js", "text/javascript"), "/wall-more.js": ("wall-more.js", "text/javascript"),
          "/": ("brain.html", "text/html")}
# The workshop's 3D stage is a sandboxed frame, so its request for three.js arrives with no origin ("null").
# That one file is a public library with nothing of the owner's in it, so any page may read it.
PUBLIC = {"/vendor/three.module.js", "/vendor/GLTFExporter.js", "/vendor/TextureUtils.js"}
# What the workshop page may hand over for saving, and how each kind must begin (never trust the label alone).
UPLOADS = {"glb": (b"glTF",), "stl": None, "webm": (b"\x1a\x45\xdf\xa3",)}
WORKSHOP = ROOT / "data" / "workshop"


def ui_version():
    """Changes whenever a file the page is made of changes, so an open page can tell it is out of date."""
    import hashlib
    digest = hashlib.sha256()
    for path in sorted((ROOT / "hud").glob("*.*")):
        if path.suffix in (".js", ".css", ".html"):
            stat = path.stat()
            digest.update(f"{path.name}:{stat.st_mtime_ns}:{stat.st_size};".encode())
    return digest.hexdigest()[:16]


def _jpeg(data, limit=6_000_000):
    """Base64 text from the page -> JPEG bytes, or ValueError. Only a real JPEG is ever written to disk."""
    import base64
    import binascii
    if not isinstance(data, str) or len(data) > limit:
        raise ValueError("That picture is too large.")
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("That isn't a picture.") from None
    if raw[:3] != b"\xff\xd8\xff":
        raise ValueError("That isn't a JPEG picture.")
    return raw


def workshop_file(query):
    """A picture or render kept by the workshop: (bytes, content type). Names are checked, never joined blindly."""
    import re
    from urllib.parse import parse_qs
    asked = parse_qs(query)
    scene, name = asked.get("scene", [""])[0], asked.get("name", [""])[0]
    if not re.fullmatch(r"[a-z0-9-]{1,80}", scene) or not re.fullmatch(r"[\w-]{1,60}\.(?:png|jpg)", name):
        raise ValueError("Unknown workshop file.")
    folder = WORKSHOP if scene == "bench" else WORKSHOP / scene
    path = folder / name
    for inside in ("renders", "refs"):
        if not path.is_file():
            path = folder / inside / name
    if not path.is_file():
        raise ValueError("Unknown workshop file.")
    return path.read_bytes(), "image/png" if name.endswith(".png") else "image/jpeg"
# Read-only pass-through to the assistant's own HUD server (port from voice-profile.json).
PROXY = {"GET": {"/events", "/status", "/voice-health", "/conversation-settings", "/settings", "/sessions", "/classic", "/models", "/intel",
                 "/home", "/attention", "/jobs", "/workshop", "/agents"},
         "POST": {"/command", "/stop", "/settings", "/models", "/voice-recovery", "/conversation-settings", "/session-control",
                  "/workshop"}}


def serve():
    # Separate listener: never starts another microphone or AI worker.
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import urllib.request
    import urllib.error
    from instance_config import HUD_PORT

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, result, code=200, content_type="application/json", cors=False):
            body = result if isinstance(result, bytes) else json.dumps(result).encode()
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            if cors:
                self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def video(self, path):
            """A video file for the wall's player, a piece at a time: a player asks for the part it is at."""
            kinds = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
                     ".mkv": "video/x-matroska"}
            import re
            total = path.stat().st_size
            asked = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
            start, end = 0, total - 1
            if asked and (asked[1] or asked[2]):
                if asked[1]:
                    start, end = int(asked[1]), min(int(asked[2]), total - 1) if asked[2] else total - 1
                else:
                    start = max(0, total - int(asked[2]))
                if start > end or start >= total:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    return self.end_headers()
            end = min(end, start + 8_000_000 - 1) if asked else end
            self.send_response(206 if asked else 200)
            self.send_header("Content-Type", kinds.get(path.suffix.lower(), "application/octet-stream"))
            self.send_header("Accept-Ranges", "bytes")
            if asked:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                with path.open("rb") as file:
                    file.seek(start)
                    left = end - start + 1
                    while left > 0:
                        piece = file.read(min(262144, left))
                        if not piece:
                            break
                        self.wfile.write(piece)
                        left -= len(piece)
            except OSError:      # the player moved on and closed the connection
                pass

        def payload(self, limit):
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= limit:
                raise ValueError("Request is empty or too large.")
            value = json.loads(self.rfile.read(size))
            if not isinstance(value, dict):
                raise ValueError("Expected a JSON object.")
            return value

        def local(self, route):
            """JSON routes served by this companion: (body, status), or None when the path isn't one."""
            get, post = self.command == "GET", self.command == "POST"
            if route == "/brain-data" and get:
                return snapshot(), 200
            if route == "/ui-version" and get:
                return {"version": ui_version()}, 200
            if route == "/night-data" and get:
                import night_dash
                return night_dash.snapshot(), 200
            if route == "/wall-data" and get:
                import wall_dash
                from urllib.parse import parse_qs
                asked = parse_qs(self.path.partition("?")[2])
                shown = asked.get("screen", [""])[0]
                return wall_dash.snapshot(shown if shown.isalpha() else "", symbol=asked.get("symbol", [""])[0]), 200
            if route == "/wall-live" and get:      # the money screens' prices, asked for every second while one is up
                import wall_dash
                from urllib.parse import parse_qs
                asked = parse_qs(self.path.partition("?")[2])
                return wall_dash.live(asked.get("screen", [""])[0], asked.get("symbol", [""])[0]), 200
            if route == "/wall-hold" and post:     # the wall's lock button: {"screen": "sky"} locks it there, {} unlocks
                import wall
                screen = str(self.payload(500).get("screen") or "")
                kept = wall.lock(screen) if screen else wall.rotate()
                return {"screen": kept["screen"], "hold": kept["hold"], "until": kept["until"]}, 200
            if route == '/response-settings' and (get or post):
                import response_settings
                return response_settings.read() if get else response_settings.update(self.payload(2000)),200
            if route == '/memory' and (get or post):
                import memory
                if get: return memory.snapshot(), 200
                p=self.payload(16000)
                return memory.edit(p.get('action'),p.get('revision'),p.get('id',''),p.get('fact','')),200
            if route == '/privacy' and post:
                import privacy, memory
                p=self.payload(30000)
                privacy.configure(p.get('terms',[]),p.get('email',False),p.get('phone',False))
                return memory.edit('scrub',memory.revision()),200
            if route == "/project-memory" and post:
                import project_memory
                payload = self.payload(26000)
                if payload.get('action', 'status') == 'status':
                    return project_memory.status(payload.get('project', 'Jarvis')), 200
                if payload.get('action') == 'handoff':
                    return project_memory.handoff(payload.get('project', 'Jarvis'),
                        **{k: payload.get(k, '') for k in ('summary', 'unresolved', 'next_action', 'files')}), 200
                raise ValueError('Unknown project memory action.')
            if route == '/project-resume' and post:
                import project_memory
                p = self.payload(2000)
                if p.get('action') == 'file':
                    return project_memory.source_file(p.get('project','Jarvis'), p.get('path','')), 200
                if p.get('action','resume') == 'resume':
                    return project_memory.resume(p.get('project','Jarvis')), 200
                raise ValueError('Unknown resume action.')
            if route == '/desktop-orb' and post:
                import desktop_orb
                self.payload(1000)
                return desktop_orb.launch(), 200
            if route == "/knowledge-search" and post:
                import semantic_search
                return semantic_search.search(self.payload(4000).get('query', '')), 200
            if route == "/tasks" and get:
                import tasks
                return {"tasks": tasks.items()}, 200
            if route == "/holo" and get:
                import holo_bridge
                return holo_bridge.status(), 200
            if route == "/integration-status" and get:
                import integration_status
                return integration_status.snapshot(), 200
            if route == "/workspace" and get:
                import workspace
                return {"folders": workspace.catalog()}, 200
            if route == "/workspace/open" and post:
                import workspace
                try:
                    return workspace.open_folder(self.payload(1000).get("id", "")), 200
                except (ValueError, OSError):
                    return {"error": "Could not open the selected workspace folder."}, 400
            if route == "/mcp" and (get or post):
                import mcp_connections
                try:
                    result = {"connections": mcp_connections.connections()} if get else mcp_connections.manage(self.payload(16000))
                    return result, 200
                except ValueError:
                    raise
                except Exception:
                    return {"error": "Could not access the local connection store. "
                                     "No credentials are included in this response."}, 500
            if route == "/workshop/picture" and post:   # the picture the owner put on the bench
                import workshop
                raw = _jpeg(self.payload(8_100_000).get("data"))
                WORKSHOP.mkdir(parents=True, exist_ok=True)
                (WORKSHOP / workshop.BENCH).write_bytes(raw)
                return {"ok": True}, 200
            if route == "/workshop/upload" and post:    # an exported model or a recorded clip, made by the page
                import base64
                import binascii
                import re
                p = self.payload(90_000_000)
                kind = str(p.get("kind", ""))
                if kind not in UPLOADS or not re.fullmatch(r"[a-f0-9]{12}", str(p.get("nonce", ""))):
                    raise ValueError("Unknown upload.")
                try:
                    raw = base64.b64decode(p.get("data") or "", validate=True)
                except (binascii.Error, ValueError, TypeError):
                    raise ValueError("That upload can't be read.") from None
                if len(raw) < 84 or (UPLOADS[kind] and not raw.startswith(UPLOADS[kind])):
                    raise ValueError(f"That isn't a {kind} file.")
                WORKSHOP.mkdir(parents=True, exist_ok=True)
                (WORKSHOP / f"export-{p['nonce']}.tmp").write_bytes(raw)
                (WORKSHOP / f"export-{p['nonce']}.tmp").replace(WORKSHOP / f"export-{p['nonce']}.{kind}")
                return {"ok": True}, 200
            if route == "/workshop/snapshot" and post:  # the 3D view as the owner has it turned, for a render
                import re
                p = self.payload(8_100_000)
                if not re.fullmatch(r"[a-f0-9]{12}", str(p.get("nonce", ""))):
                    raise ValueError("Unknown snapshot.")
                raw = _jpeg(p.get("data"))
                WORKSHOP.mkdir(parents=True, exist_ok=True)
                (WORKSHOP / f"snap-{p['nonce']}.tmp").write_bytes(raw)
                (WORKSHOP / f"snap-{p['nonce']}.tmp").replace(WORKSHOP / f"snap-{p['nonce']}.jpg")
                return {"ok": True}, 200
            if route == "/mcp/oauth" and post:
                import mcp_oauth
                return mcp_oauth.manage(self.payload(16000)), 200
            return None

        def dispatch(self):
            if self.headers.get("Host") not in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}:
                return self.reject(403)
            if self.command == "POST" and self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.reject(400)
            origin = self.headers.get("Origin")
            route = self.path.split("?")[0]
            public = self.command == "GET" and route in PUBLIC
            if origin and not public and origin not in {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}:
                return self.reject(403)
            if self.command == "GET" and route in ASSETS:
                name, content_type = ASSETS[route]
                return self.reply((ROOT / "hud" / name).read_bytes(), content_type=content_type + "; charset=utf-8",
                                  cors=public)
            if self.command == "GET" and route == "/wall-picture":   # a picture Jarvis put on the wall
                import wall
                from urllib.parse import parse_qs
                try:
                    body, kind = wall.picture_file(parse_qs(self.path.partition("?")[2]).get("name", [""])[0])
                except ValueError:
                    return self.send_error(404)
                return self.reply(body, content_type=kind)
            if self.command == "GET" and route in ("/wall-film", "/wall-clip"):   # the film that is playing; the room's last timelapse
                import wall
                import wall_dash
                path = wall.film_file() if route == "/wall-film" else wall_dash.timelapse_file()
                return self.video(path) if path else self.send_error(404)
            if self.command == "GET" and route == "/wall-levels":   # the sound playing now, for the music screen
                import wall_dash
                return self.reply(wall_dash.LEVELS.get())
            if self.command == "GET" and route == "/workshop/file":
                try:
                    body, kind = workshop_file(self.path.partition("?")[2])
                except ValueError:
                    return self.send_error(404)
                return self.reply(body, content_type=kind)
            try:
                handled = self.local(route)
                if handled:
                    return self.reply(*handled)
            except PermissionError:
                return self.send_error(403)
            except (ValueError, UnicodeError) as error:
                return self.reply({"error": str(error)}, 400)
            if self.path not in PROXY.get(self.command, set()):
                return self.send_error(404)
            self.proxy()

        def reject(self, code):
            # Windows may reset a connection closed with unread request bytes.
            previous = self.connection.gettimeout()
            try:
                size = int(self.headers.get('Content-Length',0))
                if self.command == 'POST' and 0 < size <= 90_100_000:
                    self.connection.settimeout(.25)
                    self.rfile.read(size)
            except (OSError, ValueError):
                pass
            finally:
                self.connection.settimeout(previous)
            self.send_error(code)

        def proxy(self):
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size < 0 or size > 16000:
                    return self.send_error(400)
                body = self.rfile.read(size) if self.command == "POST" else None
                path = "/" if self.path == "/classic" else self.path
                request = urllib.request.Request(f"http://127.0.0.1:{HUD_PORT}{path}", data=body,
                                                 headers={"Content-Type": "application/json"}, method=self.command)
                upstream = urllib.request.urlopen(request, timeout=25)
            except urllib.error.HTTPError as exc:
                if exc.code == 400:  # the assistant's own explanation (e.g. a rejected setting)
                    detail = exc.read()[:2000]
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(detail)))
                    self.end_headers()
                    self.wfile.write(detail)
                    return
                # An older running assistant has no diagnostics endpoint yet.
                return self.send_error(502 if self.path == "/voice-health" and exc.code == 404 else 503,
                                       "Assistant diagnostics unavailable" if self.path == "/voice-health" else "Assistant unavailable")
            except (OSError, ValueError, urllib.error.URLError):
                return self.send_error(503, "JARVIS is offline. Open the JARVIS Brain shortcut to start him.")
            with upstream:
                self.send_response(200)
                self.send_header("Content-Type", upstream.headers.get("Content-Type", "application/json"))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    if self.path == "/events":
                        while line := upstream.readline():
                            self.wfile.write(line)
                            self.wfile.flush()
                    else:
                        self.wfile.write(upstream.read())
                except OSError:
                    pass

        do_GET = dispatch
        do_POST = dispatch

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    serve()


