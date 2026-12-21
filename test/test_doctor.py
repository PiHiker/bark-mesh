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
    def test_compose_version(self):
        for version in (b"2.24.4", b"v2.27.0", b"2.26.1+ds1", b"5.0.0"):
            self.assertTrue(doctor.version_ok(version))
        for version in (b"2.24.3", b"1.29.0", b"invalid"):
            self.assertFalse(doctor.version_ok(version))

    def test_radio_profiles_validate_both_sizes_and_each_window(self):
        a = {"environment": {}}
        b = {"environment": {"BM_FRAME_BYTES":"208","BM_ACK_WINDOW":"2"}}
        self.assertFalse(doctor.radio_profile_ok([a,b]))
        a["environment"]["BM_FRAME_BYTES"] = "208"
        self.assertTrue(doctor.radio_profile_ok([a,b]))
        b["environment"]["BM_PIGGYBACK"] = "1"
        self.assertTrue(doctor.radio_profile_ok([a,b]))  # One-sided opt-in uses normal ACKs.
        for key, value in (("BM_FRAME_BYTES","215"), ("BM_ACK_WINDOW","5"), ("BM_ACK_WINDOW","0"),
                           ("BM_PIGGYBACK","true"), ("BM_PIGGYBACK","2"),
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

    def test_proxy_check_stops_before_connect_request(self):
        with patch.object(doctor.socket, "socket") as sock:
            client = sock.return_value.__enter__.return_value
            client.recv.side_effect = [b"\x05",b"\x00"]
            self.assertTrue(doctor.socks_ready(("127.0.0.1",1)))
            client.sendall.assert_called_once_with(b"\x05\x01\x00")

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
