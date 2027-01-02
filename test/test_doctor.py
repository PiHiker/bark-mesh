import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import doctor
from test_gateway import BINARY


class DoctorTests(unittest.TestCase):
    def test_only_gateway_b_can_run_without_a_wallet(self):
        import station
        a = dict(SIDE="a", LINK_MODE="hybrid")
        b = dict(SIDE="b", LINK_MODE="hybrid", BM_RELAY_ONLY="1")
        def valid(env):
            return doctor.radio_profile_ok([{"environment": a}, {"environment": env}])
        self.assertTrue(valid(b))
        self.assertTrue(valid(dict(b, LINK_MODE="direct", BM_RELAY_ONLY="0")))
        self.assertTrue(station.relay_only_enabled(b))
        self.assertFalse(station.relay_only_enabled(a))
        for override in ({"SIDE": "a"}, {"LINK_MODE": "direct"},
                         *({"BM_RELAY_ONLY": v} for v in ("", "true", "yes", "2"))):
            env = {**b, **override}
            with self.subTest(override=override), self.assertRaises(ValueError):
                valid(env)
            with patch.dict("os.environ", env), self.assertRaisesRegex(ValueError, "RELAY_ONLY|Relay-only"):
                station.run()

    def test_invoice_packing_requires_lightning_gateway(self):
        env = dict(BM_LIGHTNING="1",BM_LIGHTNING_PACK="1",LINK_MODE="hybrid")
        a = {"environment":env}
        self.assertTrue(doctor.radio_profile_ok([a,a]))
        self.assertFalse(doctor.radio_profile_ok([a,{"environment":dict(env,BM_LIGHTNING_PACK="0")}]))
        for key,bad in (("BM_EGRESS","direct"),("LINK_MODE","direct"),
                        ("BM_LIGHTNING","0"),("BM_LIGHTNING_PACK","yes")):
            with self.assertRaises(ValueError):
                doctor.radio_profile_ok([a,{"environment":dict(env,**{key:bad})}])

    def test_lightning_grace_is_local_to_a_and_requires_both_watches(self):
        env = dict(BM_NETWORK="mainnet", BM_LIGHTNING="1", BM_LIGHTNING_AUTO="receive",
                   LINK_MODE="hybrid", BM_MAILBOX_WATCH="persistent")
        a = dict(env,SIDE="a",BM_LIGHTNING_GRACE="1")
        b = dict(env,SIDE="b")
        self.assertTrue(doctor.radio_profile_ok([{"environment":a},{"environment":b}]))
        for key,bad in (("BM_LIGHTNING_GRACE","yes"),("SIDE","b"),("BM_MAILBOX_WATCH","0"),
                        ("BM_LIGHTNING_AUTO","0")):
            with self.assertRaises(ValueError):
                doctor.radio_profile_ok([{"environment":dict(a,**{key:bad})}])

    def test_mainnet_lightning_receive_profile(self):
        env = dict(BM_NETWORK="mainnet",BM_LIGHTNING="1",BM_LIGHTNING_AUTO="receive",LINK_MODE="hybrid")
        a = {"environment":env}
        self.assertTrue(doctor.radio_profile_ok([a,a]))
        self.assertFalse(doctor.radio_profile_ok([a,{"environment":dict(env,BM_LIGHTNING_AUTO="0")}]))
        for key,bad in (("BM_NETWORK","signet"),("BM_EGRESS","direct"),("LINK_MODE","direct"),
                        ("BM_LIGHTNING","0"),("BM_LIGHTNING_AUTO","1")):
            with self.assertRaises(ValueError):
                doctor.radio_profile_ok([a,{"environment":dict(env,**{key:bad})}])

    def test_auto_lightning_requires_paired_signet_gateway(self):
        env = dict(BM_LIGHTNING="1",BM_LIGHTNING_AUTO="1",LINK_MODE="hybrid")
        a = {"environment":env}
        self.assertTrue(doctor.radio_profile_ok([a,a]))
        self.assertFalse(doctor.radio_profile_ok([a,{"environment":dict(env,BM_LIGHTNING_AUTO="0")}]))
        for key,bad in (("BM_NETWORK","mainnet"),("BM_EGRESS","direct"),("LINK_MODE","direct"),
                        ("BM_LIGHTNING","0"),("BM_LIGHTNING_AUTO","yes")):
            with self.assertRaises(ValueError):
                doctor.radio_profile_ok([a,{"environment":dict(env,**{key:bad})}])

    def test_compose_version(self):
        for version in (b"2.24.4", b"v2.27.0", b"2.26.1+ds1", b"5.0.0"):
            self.assertTrue(doctor.version_ok(version))
        for version in (b"2.24.3", b"1.29.0", b"invalid"):
            self.assertFalse(doctor.version_ok(version))

    def test_watch_must_match_and_requires_tor(self):
        a = {"environment":{"BM_MAILBOX_WATCH":"1"}}
        b = {"environment":{}}
        self.assertFalse(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_MAILBOX_WATCH"]="1"
        self.assertTrue(doctor.radio_profile_ok([a,b]))
        a["environment"]["BM_MAILBOX_WATCH"]="persistent"
        self.assertFalse(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_MAILBOX_WATCH"]="persistent"
        self.assertTrue(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_EGRESS"]="direct"
        with self.assertRaises(ValueError):
            doctor.radio_profile_ok([a,b])

    def test_proof_cache_must_be_explicit_and_match(self):
        a = {"environment":{"BM_PROOF_CACHE":"1"}}
        b = {"environment":{}}
        self.assertFalse(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_PROOF_CACHE"]="1"
        self.assertTrue(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_PROOF_CACHE"]="yes"
        with self.assertRaises(ValueError):
            doctor.radio_profile_ok([a,b])

    def test_large_rpc_must_be_valid_and_match(self):
        a = {"environment": {"BM_LARGE_RPC":"1"}}
        b = {"environment": {}}
        self.assertFalse(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_LARGE_RPC"]="1"
        self.assertTrue(doctor.radio_profile_ok([a,b]))
        a["environment"]["BM_LARGE_RPC"]="true"
        with self.assertRaises(ValueError):
            doctor.radio_profile_ok([a,b])

    def test_radio_profiles_validate_both_sizes_and_each_window(self):
        a = {"environment": {}}
        b = {"environment": {"BM_FRAME_BYTES":"208","BM_ACK_WINDOW":"2"}}
        self.assertFalse(doctor.radio_profile_ok([a,b]))
        a["environment"]["BM_FRAME_BYTES"] = "208"
        self.assertTrue(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_PIGGYBACK"] = "1"
        self.assertTrue(doctor.radio_profile_ok([a,b]))  # One-sided opt-in uses normal ACKs.
        b["environment"].update(BM_FRAME_BYTES="219", BM_ACK_WINDOW="16", BM_SLIM_HEADER="1")
        a["environment"]["BM_FRAME_BYTES"] = "219"
        self.assertTrue(doctor.radio_profile_ok([a,b]))  # New features negotiate per link.
        for key, value in (("BM_FRAME_BYTES","215"), ("BM_ACK_WINDOW","17"), ("BM_ACK_WINDOW","0"),
                           ("BM_PIGGYBACK","true"), ("BM_PIGGYBACK","2"),
                           ("BM_SLIM_HEADER","2"), ("BM_HOP_LIMIT","8"),
                           ("BM_AUTO_RENEW_SIGNET", "yes"), ("BM_AUTO_RENEW_SIGNET","2")):
            for station in (a,b):
                with patch.dict(station["environment"], {key:value}), self.assertRaises(ValueError):
                    doctor.radio_profile_ok([a,b])

    def test_pairing_check_does_not_print_input(self):
        def side(s, peer):
            return {"environment":{"OWN":s*8, "PIN":peer*64, "PEER":peer*8}}
        a, b = side("1","2"), side("2","1")
        self.assertTrue(doctor.pair_ok([a,b]))
        self.assertFalse(doctor.pair_ok([a,a]))
        b["environment"]["PIN"] = "sensitive placeholder"
        broker = {"environment":{"BM_NETWORK":"mainnet","BM_EGRESS":"tor","TOR_SOCKS":"invalid"}}
        spec = {"services":{"station-a":a,"station-b":b,"broker":broker}}
        out = io.StringIO()
        with patch.object(doctor, "run", side_effect=[b"2.24.4", json.dumps(spec).encode()]) as called, \
                patch.object(doctor,"certs_ok", return_value=False) as certs, \
                patch.object(doctor,"socks_ready") as probe, contextlib.redirect_stdout(out):
            self.assertFalse(doctor.main())
            self.assertNotIn("sensitive", out.getvalue())
            self.assertNotIn("invalid", out.getvalue())
            self.assertEqual(called.call_count, 2)
            certs.assert_called_once_with(Path("data/mainnet/transport"))
            probe.assert_not_called()

    @unittest.skipUnless(BINARY.is_file(), "build mesh-tls first")
    def test_public_certificate_lifetime_and_pair(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run([BINARY, "provision", td], check=True)
            self.assertTrue(doctor.certs_ok(root,30))
            with self.assertRaises(subprocess.CalledProcessError):
                doctor.certs_ok(root,10000)
            (root/"a"/"peer.pem").write_bytes((root/"a"/"cert.pem").read_bytes())
            self.assertFalse(doctor.certs_ok(root))

    def test_route_settings_must_match_in_both_topologies(self):
        for network in ("mainnet","signet"):
            expected = dict(BM_NETWORK=network, BM_EGRESS="tor", BM_TOR_ISOLATE="1")
            config = {k:{"environment":expected.copy()}
                      for k in ("broker","station-a","station-b","route-b","dashboard")}
            self.assertFalse(doctor.routes_match(config))
            config["station-a"]["environment"]["LINK_MODE"]="hybrid"
            self.assertTrue(doctor.routes_match(config))
            for service in config.values():
                for key in expected:
                    with patch.dict(service["environment"],{key:"other"}):
                        self.assertFalse(doctor.routes_match(config))
            del config["station-b"]["environment"]["BM_EGRESS"]
            self.assertTrue(doctor.routes_match(config))
            config["station-a"]["environment"]["LINK_MODE"]="direct"
            config["route-a"]={"environment":expected.copy()}
            self.assertTrue(doctor.routes_match(config))
            del config["route-a"]["environment"]["BM_TOR_ISOLATE"]
            self.assertFalse(doctor.routes_match(config))

    def test_proxy_check_stops_before_connect_request(self):
        with patch.object(doctor.socket, "socket") as sock:
            client = sock.return_value.__enter__.return_value
            client.recv.side_effect = [b"\x05",b"\x00"]
            self.assertTrue(doctor.socks_ready(("127.0.0.1",1)))
            client.sendall.assert_called_once_with(b"\x05\x01\x00")

    def test_isolated_proxy_probe_stops_after_label(self):
        with patch.object(doctor.socket, "socket") as sock:
            client = sock.return_value.__enter__.return_value
            client.recv.side_effect = [b"\x05",b"\x02",b"\x01",b"\x00"]
            self.assertTrue(doctor.socks_ready(("127.0.0.1",1),True))
            self.assertEqual([c.args[0] for c in client.sendall.call_args_list],
                             [b"\x05\x01\x02",doctor.routes.isolation_request("ark")])

    def test_missing_egress_defaults_to_tor_and_still_requires_proxies(self):
        with contextlib.redirect_stdout(io.StringIO()), patch.object(doctor, "socks_ready", return_value=True) as probe:
            self.assertFalse(doctor.proxy_check({}))
            for mode in ("", "auto", "direct"):
                self.assertFalse(doctor.proxy_check(dict(BM_EGRESS=mode, BM_TOR_ISOLATE="1")))
            probe.assert_not_called()
            with patch.object(doctor.routes, "proxies", return_value=["fixture"]):
                for flag in ("0","1"):
                    self.assertTrue(doctor.proxy_check(dict(BM_TOR_ISOLATE=flag)))
                    probe.assert_called_with("fixture",flag=="1")

    def test_partial_reachability_warns_without_exposing_addresses(self):
        env = {"BM_EGRESS":"tor", "TOR_SOCKS":"redacted"}
        with patch.object(doctor.routes, "proxies", return_value=["first", "second"]):
            for replies, expected in (((True,True),"PASS"), ((False,True),"WARN"),
                                      ((True,False),"WARN"), ((False,False),"FAIL")):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), patch.object(doctor,"socks_ready",side_effect=replies):
                    self.assertEqual(doctor.proxy_check(env), any(replies))
                self.assertTrue(out.getvalue().startswith(expected))
                self.assertIn(f"{sum(replies)} of 2", out.getvalue())
                self.assertNotRegex(out.getvalue(), "redacted|first|second")

    def test_missing_openssl_and_rotation_warning_have_different_severity(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(doctor.shutil,"which",return_value=None):
            self.assertFalse(doctor.certificates(Path("unused")))
        self.assertIn("FAIL openssl not found", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(doctor.shutil,"which",return_value="openssl"), \
                patch.object(doctor,"certs_ok",side_effect=[True, False]):
            self.assertTrue(doctor.certificates(Path("unused")))
        self.assertIn("WARN", out.getvalue())
        self.assertNotIn("FAIL", out.getvalue())
