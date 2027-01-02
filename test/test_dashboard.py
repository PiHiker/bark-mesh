import http.client
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from dashboard import ASSETS, ThreadingHTTPServer, Viewer, read_side


class DashboardTest(unittest.TestCase):
    def test_stale_peer_actions_stop_before_contacting_a_wallet_free_pair(self):
        from dashboard import station_action
        with patch("dashboard.read_side", return_value={"relay_only": True}), \
                patch("dashboard.socket.socket") as client:
            for action in ("send", "gift", "request", "pickup", "approve", "resend-request"):
                with self.assertRaisesRegex(ValueError, "no wallet"):
                    station_action("a", {"action": action})
            client.assert_not_called()
            client.return_value.__enter__.return_value.makefile.return_value.readline.return_value = b"{}"
            for action in ("chat", "review-send", "check-receipt", "receive-address"):
                self.assertEqual(station_action("a", {"action": action}), {})


    def test_scheduled_renewal_summary_shows_target_separately_from_expiry(self):
        from ctl import station_summary
        report = {"renewal":dict(state="scheduled", scheduled_height=426, expiry=450, auto_enabled=True)}
        result = station_summary("a",report,100)
        self.assertIn("scheduled at block 426 (auto enabled)", result)
        self.assertIn("recorded expiry 450", result)
        self.assertNotIn("renewed", result)

    def test_summary_uses_reports_without_wallet_calls_or_identifiers(self):
        from ctl import main
        from contextlib import redirect_stdout
        import io
        report = dict(as_of=50,balance=0,payments=[dict(state="submitted",id="hidden")],
                      external=[dict(state="uncertain",address="hidden")],
                      renewal=dict(state="renewed",new_expiry=200),
                      transport=dict(at=99,role="offline",status="hybrid",snr=0,frame_bytes=208))
        buf = io.StringIO()
        with patch("dashboard.read_side",side_effect=[report,None]), patch("ctl.time.time",return_value=100), \
                patch("ctl.socket.socket",side_effect=AssertionError),redirect_stdout(buf):
            main(["--reports"])
        text = buf.getvalue()
        for expected in ("A  offline  hybrid (1s ago)","0 sats (stale 50s ago)","208 B",
                         "SNR 0 dB","recorded expiry 200","unresolved in report 2","B  no report"):
            self.assertIn(expected,text)
        self.assertNotIn("hidden",text)

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Viewer)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, url, method="GET"):
        c = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        try:
            c.request(method, url)
            response = c.getresponse()
            return response.status, response.read(), response.headers
        finally:
            c.close()

    def test_large_rpc_action_budget_covers_station_timeout(self):
        import dashboard, os
        for flag,seconds in (("0",610),("1",2140)):
            with patch.dict(os.environ,BM_LARGE_RPC=flag):
                for path in ("/api/status","/api/demo"):
                    self.assertEqual(json.loads(self.request(path)[1])["large_rpc"],flag=="1")
                with patch("dashboard.socket.socket") as sock:
                    conn=sock.return_value.__enter__.return_value
                    conn.makefile.return_value.readline.return_value=b"{}"
                    dashboard.station_action("a",{})
                    conn.settimeout.assert_called_once_with(seconds)

    def test_static_assets(self):
        self.assertTrue({"/decoder.js", "/scan.js", "/scan.css"} <= ASSETS.keys())
        for url in ASSETS:
            code, body, headers = self.request(url)
            self.assertEqual(code, 200)
            self.assertTrue(body)
            if url in ("/", "/monitor"):
                ids = re.findall(rb'\bid="([^"]+)"', body)
                self.assertEqual(len(ids), len(set(ids)), "Duplicate HTML id")
            self.assertEqual(headers["Permissions-Policy"], "camera=(self), microphone=(), geolocation=()")
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])

    def test_monitor_and_actions_require_one_loopback_host(self):
        for method, path in (("GET","/api/status"),("GET","/api/demo"),("POST","/api/pair")):
            for hosts in ([], ["wrong.invalid"], ["localhost.invalid:8780"], ["localhost:65536"],
                          ["localhost", "127.0.0.1"]):
                c = http.client.HTTPConnection(*self.server.server_address, timeout=2)
                try:
                    c.putrequest(method, path, skip_host=True)
                    for host in hosts:
                        c.putheader("Host", host)
                    c.putheader("Origin", "http://"+(hosts[0] if hosts else "localhost"))
                    c.putheader("Content-Type","application/json")
                    c.putheader("Content-Length","2")
                    c.endheaders(b"{}")
                    self.assertEqual(c.getresponse().status,403)
                finally:
                    c.close()
        for host in ("localhost:8780","127.0.0.1","[::1]:18780"):
            c = http.client.HTTPConnection(*self.server.server_address, timeout=2)
            try:
                c.request("GET", "/", headers={"Host":host})
                self.assertEqual(c.getresponse().status,200)
            finally:
                c.close()

    @patch("dashboard.read_side", side_effect=[{"side": "a"}, None])
    def test_missing_station(self, _read):
        code, body, headers = self.request("/api/status")
        self.assertEqual(code, 200)
        self.assertIsNone(json.loads(body)["b"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_both_views_include_profile_and_radio_role_while_locked(self):
        def station(side):
            return {"side":side, "profile":"hybrid", "relay_only":side=="b", "transport":{
                "role":"offline" if side == "a" else "gateway", "at":100, "status":"hybrid"}}
        with patch("dashboard.read_side", side_effect=station):
            for path in ("/api/demo", "/api/status"):
                code, raw, _ = self.request(path)
                self.assertEqual(code, 200)
                view = json.loads(raw)
                for side in "ab":
                    self.assertEqual(view[side]["profile"], "hybrid")
                    self.assertEqual(view[side]["relay_only"],side=="b")
                    self.assertEqual(view[side]["transport"], station(side)["transport"])

    def test_read_only_and_allowlist(self):
        self.assertEqual(self.request("/api/status", "POST")[0], 405)
        for path in ("/api/v1/wallet", "/station.py", "/reports/a/status.json", "/api/ctl"):
            self.assertEqual(self.request(path)[0], 404)

    def test_watched_receipt_only_reaches_unlocked_station_a(self):
        receipt = dict(tag="a"*32,path="mailbox",ms=1200)
        private = json.dumps(dict(lightning_receipt=receipt,payments=[],messages=[])).encode()
        with patch("dashboard.read_side",return_value={"paired":True}), \
                patch("dashboard.Path.read_bytes",return_value=private):
            for unlocked in (False,True):
                with patch("dashboard.pairing.allowed",return_value=unlocked):
                    for path in ("/api/status","/api/demo"):
                        status, body, _ = self.request(path)
                        self.assertEqual(status,200)
                        view = json.loads(body)
                        if unlocked and path=="/api/demo":
                            self.assertEqual(view["a"]["lightning_receipt"],receipt)
                        else:
                            self.assertNotIn(receipt["tag"].encode(),body)
                        self.assertNotIn("lightning_receipt",view["b"])

    def test_locked_browser_gets_no_chat_or_actions(self):
        code, body, _ = self.request("/api/demo")
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(body)["unlocked"])
        self.assertNotIn("messages", json.loads(body)["a"])
        self.assertEqual(self.request("/api/action", "POST")[0], 403)
        c = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        try:
            c.request("POST", "/api/action", b"{}", {"Content-Type":"application/json",
                "Origin":"http://127.0.0.1:" + str(self.server.server_port)})
            self.assertEqual(c.getresponse().status, 403)
        finally:
            c.close()

    def test_hardware_details_do_not_reach_browser(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a").mkdir()
            (root / "a" / "status.json").write_text(json.dumps({
                "side": "a", "model": "test", "firmware": "example",
                "preset": 3, "node": "test", "paired": True}))
            self.assertEqual(read_side("a", root), {"side": "a", "paired": True})

    def test_malformed_and_swapped_report(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a").mkdir()
            file = root / "a" / "status.json"
            for text in ["{", "null", "{}", '{"side":"b"}']:
                file.write_text(text)
                self.assertIsNone(read_side("a", root))
