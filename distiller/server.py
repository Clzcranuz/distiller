"""Loopback-only HTTP workbench; no remote model or arbitrary file access."""

import base64
import binascii
import hmac
import json
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit
from .pack import agent_task, export_zip, retrieve
from .contracts import APP_VERSION, capabilities, draft_schema
from .study import study_zip, coverage_report
from .store import Store

WEB = Path(__file__).resolve().parent.parent / "web"
DEFAULT_PORT = 8877
MAX_BODY = 4 * 1024 * 1024
CSP = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"


def _fields(data, keys):
    if not isinstance(data, dict) or set(data) != set(keys):
        raise ValueError("資料欄位不完整或包含未允許欄位。")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(
        self,
        status,
        body,
        content_type="application/json; charset=utf-8",
        filename=None,
    ):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        if filename:
            self.send_header(
                "Content-Disposition",
                "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            )
        self.end_headers()
        self.wfile.write(body)

    def _access(self, mutating=False, authenticated=True):
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if (
            self.headers.get("Host") not in hosts
            or self.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            return False
        if authenticated and not hmac.compare_digest(
            self.headers.get("X-Distiller-Token", ""), self.server.token
        ):
            return False
        if mutating:
            origin = self.headers.get("Origin")
            # Some browsers send a port-stripped Origin. Only accept it
            # with the exact loopback target, browser-controlled same-origin
            # metadata and the operation token already checked above.
            local_browser_origin = (
                self.headers.get("Host") == f"127.0.0.1:{port}"
                and origin == "http://127.0.0.1"
                and self.headers.get("Sec-Fetch-Site") == "same-origin"
            )
            if (
                origin not in {"http://" + host for host in hosts}
                and not local_browser_origin
            ):
                return False
            if (
                self.headers.get("Content-Type", "").split(";")[0].strip()
                != "application/json"
            ):
                return False
        return True

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError as exc:
            raise ValueError("請求長度不正確。") from exc
        if length < 0:
            raise ValueError("請求需要明確長度。")
        if length > MAX_BODY:
            self._send(413, {"error": "請求超過4 MiB，請分批加入材料。"})
            return None
        self.connection.settimeout(10)
        try:
            return json.loads(
                self.rfile.read(length),
                parse_constant=lambda _: (_ for _ in ()).throw(
                    ValueError("不接受非有限數字。")
                ),
            )
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("請求不是有效UTF-8 JSON。") from exc

    def do_GET(self):
        self._route(False)

    def do_POST(self):
        self._route(True)

    def _route(self, mutating):
        path = urlsplit(self.path).path
        if path.startswith("/api/v1/"):
            path = "/api/" + path[len("/api/v1/") :]
        public = not mutating and path in {"/", "/app.js", "/style.css", "/healthz"}
        if not self._access(mutating, not public):
            self._send(403, {"error": "請從蒸餾器的本機頁面操作，並重新整理後再試。"})
            return
        try:
            if not mutating:
                if path == "/healthz":
                    self._send(
                        200,
                        {"app": "jarvis-distiller", "version": APP_VERSION, "status": "ok"},
                    )
                    return
                assets = {
                    "/": ("index.html", "text/html; charset=utf-8"),
                    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                    "/style.css": ("style.css", "text/css; charset=utf-8"),
                }
                if path in assets:
                    name, mime = assets[path]
                    body = (WEB / name).read_bytes()
                    if name == "index.html":
                        body = body.replace(
                            b"__DISTILLER_TOKEN__", self.server.token.encode()
                        )
                    self._send(200, body, mime)
                    return
                if path == "/api/capabilities":
                    self._send(200, capabilities())
                    return
                if path == "/api/draft-schema":
                    self._send(200, draft_schema())
                    return
                if path == "/api/guide":
                    self._send(
                        200,
                        (WEB.parent / "API.md").read_bytes(),
                        "text/markdown; charset=utf-8",
                        "API.md",
                    )
                    return
                if path == "/api/improvements":
                    self._send(200, self.server.store.improvements())
                    return
                if path == "/api/jobs":
                    self._send(200, self.server.store.list())
                    return
                match = re.fullmatch(
                    r"/api/jobs/([a-f0-9]{32})(?:/(task|export|study|quality))?", path
                )
                if match:
                    jid, action = match.groups()
                    job = None if action == "export" else self.server.store.read(jid)
                    if action == "task":
                        self._send(
                            200,
                            agent_task(job).encode(),
                            "text/markdown; charset=utf-8",
                            "蒸餾任務-" + jid[:8] + ".md",
                        )
                    elif action == "study":
                        self._send(200, study_zip(job), "application/zip",
                                   "分批精讀-" + jid[:8] + ".zip")
                    elif action == "quality":
                        self._send(200, coverage_report(job))
                    elif action == "export":
                        self._send(
                            200,
                            export_zip(self.server.store, jid),
                            "application/zip",
                            "能力包-" + jid[:8] + ".zip",
                        )
                    else:
                        self._send(200, job)
                    return
            else:
                data = self._body()
                if data is None:
                    return
                if path == "/api/improvements":
                    self._send(201, self.server.store.add_improvement(data))
                    return
                if path == "/api/jobs":
                    _fields(data, {"title", "kind", "purpose", "consent"})
                    self._send(
                        201,
                        self.server.store.create(
                            data["title"],
                            data["kind"],
                            data["purpose"],
                            data["consent"],
                        ),
                    )
                    return
                match = re.fullmatch(
                    r"/api/jobs/([a-f0-9]{32})/(materials|draft|query|evaluations)",
                    path,
                )
                if match:
                    jid, action = match.groups()
                    if action == "materials":
                        _fields(data, {"filename", "data_b64", "metadata"})
                        if not isinstance(data["data_b64"], str):
                            raise ValueError("材料編碼格式不正確。")
                        try:
                            raw = base64.b64decode(data["data_b64"], validate=True)
                        except (binascii.Error, ValueError) as exc:
                            raise ValueError("材料編碼格式不正確。") from exc
                        result = self.server.store.add_material(
                            jid, data["filename"], raw, data["metadata"]
                        )
                    elif action == "draft":
                        result = self.server.store.submit_draft(jid, data)
                    elif action == "query":
                        _fields(data, {"question"})
                        result = retrieve(self.server.store.read(jid), data["question"])
                    else:
                        result = self.server.store.record_evaluation(jid, data)
                    self._send(200, result)
                    return
            self._send(404, {"error": "找不到此頁面或工作。"})
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
        except (KeyError, TypeError, RecursionError):
            self._send(
                400, {"error": "資料結構不正確；請保留原檔，使用本工作產生的格式。"}
            )
        except (OSError, TimeoutError):
            self._send(
                500,
                {
                    "error": "本機檔案或連線無法完成；既有來源保留，請檢查磁碟與工作記錄。"
                },
            )
        except Exception:
            self._send(500, {"error": "本機處理遇到錯誤；請保留材料及工作記錄。"})


def make_server(data_root, port=DEFAULT_PORT):
    store = Store(data_root)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.store = store
    server.token = secrets.token_hex(32)
    return server
