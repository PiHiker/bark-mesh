"""Public monitor and a paired demo. Wallet HTTP is unreachable from here."""
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
import re
from pathlib import Path
import socket
import time
import pairing
from routes import network, egress

WEB = Path(__file__).parent / "web"
ASSETS = {"/monitor": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/decoder.js": ("decoder.js", "text/javascript"),
          "/scan.js": ("scan.js", "text/javascript"),
          "/scan.css": ("scan.css", "text/css"),
          "/qr.js": ("qr.js", "text/javascript"),
          "/progress.js": ("progress.js", "text/javascript"),
          "/network.js": ("network.js", "text/javascript"),
          "/network.css": ("network.css", "text/css"),
          "/ridge.svg": ("ridge.svg", "image/svg+xml"),
          "/": ("demo.html", "text/html"), "/demo.js": ("demo.js", "text/javascript"),
          "/demo.css": ("demo.css", "text/css"),
          "/icon.svg": ("icon.svg", "image/svg+xml"),
          "/view.js": ("view.js", "text/javascript")}


def read_side(side, root=Path("/reports")):
    try:
        report = json.loads((root / side / "status.json").read_bytes())
        if report["side"] == side and report.get("network", "signet") == network():
            try:
                report["transport"] = json.loads((root / side / "link.json").read_bytes())
            except (OSError, ValueError):
                pass
            # Only expose dashboard fields, including when reading older station reports.
            return {key: report[key] for key in ("side", "as_of", "balance", "pending_round", "paired",
                    "profile", "transport", "payments", "events", "renewal", "network", "egress",
                    "external", "pending_debits", "relay_only", "lightning_enabled", "lightning", "lightning_auto", "onchain_enabled", "onchain") if key in report}
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def station_action(side, payload):
    if side not in ("a", "b"):
        raise ValueError("Select a station")
    # A dialog can outlive a change of gateway profile.
    if (payload.get("action") in ("send", "gift", "request", "pickup", "approve", "resend-request")
            and (read_side("b") or {}).get("relay_only") is True):
        raise ValueError("Station B has no wallet. Use Ark on Station A")
    with socket.socket(socket.AF_UNIX) as client:
        # Allow the station to finish even when a proof spans many radio blocks.
        client.settimeout(2140 if os.getenv("BM_LARGE_RPC")=="1" else 610)
        client.connect(f"/reports/{side}/demo.sock")
        client.sendall(json.dumps(payload).encode() + b"\n")
        return json.loads(client.makefile("rb").readline(4096))


class Viewer(BaseHTTPRequestHandler):
    preview = False

    def parse_request(self):
        if not super().parse_request():
            return False
        hosts = self.headers.get_all("Host", [])
        if len(hosts) == 1:
            # The deployment and offline preview are published on loopback.
            match = re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?",
                                 hosts[0].lower())
            if match and 0 < int(match[1] or 80) <= 65535:
                return True
        self.send_error(403)
        return False

    def settings(self):
        return dict(network=network(), egress=egress(), preview=self.preview,
                    large_rpc=os.getenv("BM_LARGE_RPC")=="1")

    def session(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return cookies["bm"].value if "bm" in cookies else ""

    def reply(self, result, code=200, cookie=None):
        body = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if cookie is not None:
            age = 3600 if cookie else 0
            self.send_header("Set-Cookie", f"bm={cookie}; Path=/api; Max-Age={age}; HttpOnly; SameSite=Strict")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in ("/api/pair", "/api/action", "/api/lock"):
            return self.send_error(405)
        origin = self.headers.get("Origin")
        host = self.headers.get("Host")
        if (not ipaddress.ip_address(self.client_address[0]).is_private or not host or
                origin not in (f"http://{host}", f"https://{host}") or
                self.headers.get("Content-Type") != "application/json"):
            return self.send_error(403)
        try:
            self.connection.settimeout(6)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1500:
                return self.send_error(400)
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                return self.send_error(400)
            if self.path == "/api/pair":
                token = pairing.redeem(payload.get("code"))
                if token:
                    return self.reply({"ok": True}, cookie=token)
                return self.reply({"error": "Incorrect or expired pairing code"}, 403)
            token = self.session()
            if self.path == "/api/lock":
                pairing.end(token)
                return self.reply({"ok": True}, cookie="")
            if not pairing.allowed(token, act=True):
                return self.reply({"error": "Unlock the demo again"}, 403)
            if payload.get("network") != network():
                return self.reply({"error": "Wallet network changed"}, 409)
            result = station_action(payload.pop("side", None), payload)
        except (OSError, json.JSONDecodeError, UnicodeError):
            return self.reply({"error": "No reply. Check activity before retrying."}, 503)
        except ValueError as error:
            return self.reply({"error": str(error)}, 400)
        self.reply(result, 400 if "error" in result else 200)

    def do_GET(self):
        if not ipaddress.ip_address(self.client_address[0]).is_private:
            return self.send_error(403)
        if self.path == "/api/demo":
            access = pairing.allowed(self.session())
            result = {"unlocked": access, "now": int(time.time()), **self.settings()}
            for side in ("a", "b"):
                report = read_side(side) or {}
                info = {k: report.get(k) for k in ("as_of", "balance", "pending_round", "paired",
                                                  "profile", "transport", "network", "egress", "renewal",
                                                  "external", "pending_debits", "relay_only", "lightning_enabled", "lightning", "lightning_auto", "onchain_enabled", "onchain")}
                info["payments"] = report.get("payments", [])
                if access and report:
                    try:
                        private = json.loads(Path(f"/reports/{side}/demo.json").read_bytes())
                        if side == "a":
                            info["inbox"] = private.get("inbox")
                            if "lightning_receipt" in private:
                                info["lightning_receipt"] = private["lightning_receipt"]
                        info.update(payments=private["payments"], messages=private["messages"])
                    except (OSError, ValueError, KeyError, TypeError):
                        info["paired"] = False
                result[side] = info
            return self.reply(result)
        if self.path == "/api/status":
            mime = "application/json"
            data = json.dumps(dict(now=int(time.time()), a=read_side("a"), b=read_side("b"),
                                   **self.settings())).encode()
        elif self.path in ASSETS:
            file, mime = ASSETS[self.path]
            data = (WEB / file).read_bytes()
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Viewer).serve_forever()
