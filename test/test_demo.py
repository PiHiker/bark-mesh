import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from engine import Engine
import pairing
from protocol import chat_frame, parse
from station import demo_command, export


class DemoTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.e = Engine(":memory:", Mock(), Mock(model="Radio", preset=0, firmware="lab"))
        self.addCleanup(self.e.db.close)
        self.e.radio.ready.return_value = True
        self.e.wallet.balance.return_value = 500

    def test_preview_send_gift_and_request_settle_on_both_sides(self):
        from preview import fixture
        for chain in ("signet", "mainnet"):
            root = self.root / chain
            with self.subTest(chain=chain), patch.dict("os.environ", BM_NETWORK=chain, PREVIEW_PROGRESS=""):
                _, action = fixture(root, self.addCleanup)
                def submit(side, op, value, nonce):
                    return action(side, dict(action=op, value=value, nonce=f"{nonce:032x}",
                                             network=chain, confirm="MAINNET"))["result"]
                submit("a", "send", 11, 1)
                gift = submit("a", "gift", 12, 2)
                submit("b", "pickup", gift["id"], 3)
                request = submit("a", "request", 13, 4)
                submit("b", "approve", request["id"], 5)
                for side, balance, states in (("a",990,["sent","sent","received"]),
                                              ("b",1010,["received","received","sent"])):
                    report = json.loads((root / side / "status.json").read_text())
                    self.assertEqual(report["balance"], balance)
                    self.assertEqual(report["pending_debits"], 0)
                    self.assertCountEqual([p["state"] for p in report["payments"]], states)

    def test_utf8_chat_limits_and_canonical_form(self):
        for body in ["Hello 👋", "é"*54, "x"*108]:
            text = chat_frame("a"*32, 1800000000, body)
            self.assertLessEqual(len(text), 200)
            self.assertEqual(parse(text)[4], body)
        for body in ["x"*109, "a\nb", " ", "é"*55]:
            with self.assertRaises(ValueError):
                chat_frame("a"*32, 1800000000, body)
        with self.assertRaises(ValueError):
            parse("BM1|T|" + "a"*32 + "|1800000000|====")

    def test_chat_delivered_once_and_kept_out_of_public_report(self):
        e = self.e
        body = "Hello station B"
        packet = chat_frame("a"*32, e.now()+60, body)
        e.receive(packet)
        e.receive(packet)
        with self.assertRaises(ValueError):
            e.receive(chat_frame("b"*32, e.now()-10, "Expired"))
        self.assertEqual(e.db.execute("SELECT count(*) FROM messages").fetchone()[0], 1)
        e.wallet.send.assert_not_called()
        public = self.root / "status.json"
        with patch("station.REPORT", public), patch.dict("os.environ", {"SIDE":"b"}):
            export(e, 500)
        self.assertNotIn(body, public.read_text())
        self.assertEqual(json.loads((self.root / "demo.json").read_text())["messages"][0]["body"], body)

    def test_demo_command_restrictions(self):
        for action, value in [("send", 101), ("request", 0), ("gift", True),
                              ("announce", ""), ("approve", "bad"), ("probe","")]:
            with self.assertRaises(ValueError):
                demo_command(self.e, {"action":action, "value":value, "nonce":"1"*32})
        self.e.radio.send.assert_not_called()
        self.e.wallet.send.assert_not_called()
        cmd = {"action":"gift", "value":21, "nonce":"2"*32}
        demo_command(self.e, cmd)
        with self.assertRaises(ValueError):
            demo_command(self.e, cmd)
        self.e.radio.send.assert_called_once()

    def test_single_browser_expiry_and_lock(self):
        with patch.object(pairing, "CODE", self.root / "code"), patch.object(pairing, "sessions", {}):
            code = pairing.issue()
            token = pairing.redeem(code)
            self.assertTrue(pairing.allowed(token))
            self.assertIsNone(pairing.redeem(code))
            token2 = pairing.redeem(pairing.issue())
            self.assertFalse(pairing.allowed(token))
            pairing.end(token2)
            self.assertFalse(pairing.allowed(token2))
            token3 = pairing.redeem(pairing.issue())
            with patch("pairing.time.monotonic", return_value=pairing.sessions[token3]+1):
                self.assertFalse(pairing.allowed(token3))
            pairing.issue()
            for _ in range(5):
                self.assertIsNone(pairing.redeem("wrong"))
            self.assertFalse(pairing.CODE.exists())
