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

    def test_inbox_requires_operator_opt_in_and_is_private(self):
        import mailwatch
        args = dict(action="inbox-mode",value="persistent",nonce="1"*32)
        with self.assertRaises(ValueError):
            demo_command(self.e,args)
        self.e.radio.current.protocol = 3
        for n, (flag, route, mode) in enumerate([("1","tor","window"),("persistent","direct","scheduled"),
                                                  ("0","tor","scheduled")],2):
            with patch.dict("os.environ",BM_MAILBOX_WATCH=flag,BM_EGRESS=route):
                self.e.inbox = mailwatch.Inbox(self.e.db)
                self.assertEqual(self.e.inbox.mode,mode)
                with self.assertRaisesRegex(ValueError,"unavailable"):
                    demo_command(self.e,dict(args,nonce=str(n)*32))
        with patch("station.REPORT",self.root/"status.json"), patch.dict("os.environ",SIDE="a"):
            export(self.e,500)
        self.assertNotIn("inbox",json.loads((self.root/"status.json").read_text()))
        self.assertEqual(json.loads((self.root/"demo.json").read_text())["inbox"]["mode"],"scheduled")

    @patch.dict("os.environ",PREVIEW_GATEWAY="1",PREVIEW_PROGRESS="")
    def test_preview_inbox_selection_only_changes_a(self):
        from preview import fixture
        folder = self.root/"gateway"
        update, action = fixture(folder,self.addCleanup)
        update()
        for n, mode in enumerate(("window","scheduled","persistent")):
            args = dict(action="inbox-mode", value=mode, nonce=f"{n:032x}")
            self.assertEqual(action("a",args)["result"]["mode"],mode)
            self.assertEqual(json.loads((folder/"a"/"demo.json").read_text())["inbox"]["mode"],mode)
            with self.assertRaises(ValueError):
                action("b",args)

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

    def test_external_preview_only_debits_the_sender(self):
        from preview import Wallet
        ledger = []
        a, b = Wallet("a", ledger), Wallet("c", ledger)
        address = "tark1"+"q"*126
        a.send(address, 21)
        self.assertEqual((a.balance(), b.balance()), (979, 1000))
        self.assertEqual(b.external_history(address, False), {})
        self.assertIsNone(b.movement(address, 21, False))

    @patch.dict("os.environ", PREVIEW_GATEWAY="1", PREVIEW_GATEWAY_FEE="1", PREVIEW_PROGRESS="")
    def test_optional_fee_has_separate_consent_and_single_debit(self):
        from preview import fixture
        for chain in ("signet", "mainnet"):
            with self.subTest(chain=chain), patch.dict("os.environ", BM_NETWORK=chain):
                root = self.root / chain
                _, action = fixture(root, self.addCleanup)
                ids = iter(range(32))
                def submit(op, value, confirm=None):
                    return action("a", dict(action=op, value=value, nonce=f"{next(ids):032x}",
                                            network=chain, confirm=confirm))["result"]
                def report(side):
                    return json.loads((root/side/"status.json").read_text())
                dest = ("ark1" if chain=="mainnet" else "tark1")+"q"*126
                review = submit("review-send", dict(address=dest, sats=21))
                self.assertEqual(review["optional_fee_sats"], 1)
                result = submit("confirm-send", review["ticket"], "MAINNET")
                self.assertEqual(result["state"], "sent")
                self.assertEqual(report("a")["balance"], 979)
                offer = result["gateway_fee"]
                self.assertEqual((offer["original_sats"], offer["sats"]), (21,1))
                self.assertNotEqual(offer["ticket"], review["ticket"])
                if chain == "mainnet":
                    with self.assertRaisesRegex(ValueError,"Confirm"):
                        submit("confirm-gateway-fee", offer["ticket"])
                self.assertEqual(submit("confirm-gateway-fee", offer["ticket"], "MAINNET"), {"state":"sent"})
                with self.assertRaises(ValueError):
                    submit("confirm-gateway-fee", offer["ticket"], "MAINNET")
                self.assertEqual(report("a")["balance"], 978)
                self.assertEqual(report("b")["balance"], 1001)
                self.assertNotIn(offer["address"], json.dumps(report("a")))
                self.assertNotIn(offer["ticket"], json.dumps(report("a")))
                self.assertTrue(report("a")["external"][0]["gateway_fee"])
                if chain == "mainnet":
                    self.assertNotIn("optional_fee_sats", submit("review-send",dict(address=dest+"q", sats=21)))

    @patch.dict("os.environ", BM_NETWORK="mainnet", PREVIEW_GATEWAY="1", PREVIEW_PROGRESS="")
    def test_mainnet_external_twenty_one_sats_both_ways_requires_approval(self):
        from preview import fixture
        root = self.root / "main"
        _, action = fixture(root, self.addCleanup)
        def submit(side, op, value=None, confirm=None):
            return action(side, dict(action=op, value=value, nonce=f"{next(ids):032x}",
                                     network="mainnet", confirm=confirm))["result"]
        ids = iter(range(32))
        for sender, recipient in (("b","a"),("a","b")):
            addr = submit(recipient, "receive-address")["address"]
            self.assertTrue(addr.startswith("ark1"))
            review = submit(sender, "review-send", dict(address=addr,sats=21))
            for bad in (None, True, "signet"):
                with self.assertRaisesRegex(ValueError,"real bitcoin"):
                    submit(sender, "confirm-send", review["ticket"], bad)
            self.assertEqual(submit(sender, "confirm-send", review["ticket"], "MAINNET"), {"state":"sent"})
            result = submit(recipient, "check-external")
            self.assertTrue(any(r["state"]=="received" and r["sats"]==21 for r in result))
            self.assertNotIn(addr, (root / recipient / "status.json").read_text())
        for side in "ab":
            report = json.loads((root / side / "status.json").read_text())
            self.assertEqual((report["balance"], report["pending_debits"]), (1000,0))

    @patch.dict("os.environ", BM_LIGHTNING="1", BM_EGRESS="tor", PREVIEW_GATEWAY="1", PREVIEW_PROGRESS="")
    def test_two_offline_lightning_endpoints(self):
        from preview import fixture
        for chain in ("signet","mainnet"):
            root = self.root / chain
            with patch.dict("os.environ",BM_NETWORK=chain):
                _, action = fixture(root,self.addCleanup)
                def submit(side,op,value,n):
                    return action(side,dict(network=chain,action=op,value=value,
                                            nonce=f"{n:032x}",confirm="MAINNET"))["result"]
                invoice = submit("a","ln-invoice",21,1)["invoice"]
                review = submit("b","ln-review",invoice,2)
                self.assertEqual(submit("b","ln-pay",review["ticket"],3)["state"],"paid")
                self.assertEqual(submit("a","ln-sync",None,4)[0]["state"],"settled")
                for side, expected in (("a",1020),("b",978)):
                    report = (root / side / "status.json").read_text()
                    self.assertNotIn(invoice,report)
                    self.assertEqual(json.loads(report)["balance"],expected)

    @patch.dict("os.environ",BM_NETWORK="mainnet",BM_LIGHTNING="1",BM_EGRESS="tor",
                PREVIEW_GATEWAY="1",PREVIEW_PROGRESS="")
    def test_mainnet_preview_lost_send_reply_can_be_checked_without_sync(self):
        from preview import fixture, Wallet
        root = self.root / "mainnet"
        _, action = fixture(root,self.addCleanup)
        calls = []
        original = Wallet.call
        def lost_reply(wallet,path,body=None):
            calls.append(path)
            result = original(wallet,path,body)
            if path=="lightning/pay":
                raise TimeoutError()
            return result
        def submit(side,op,value,n,**extra):
            return action(side,dict(network="mainnet",action=op,value=value,
                                    nonce=f"{n:032x}",**extra))["result"]
        with patch.object(Wallet,"call",lost_reply):
            invoice = submit("b","ln-invoice",21,1)["invoice"]
            ticket = submit("a","ln-review",invoice,2)["ticket"]
            with self.assertRaisesRegex(ValueError,"Confirm real bitcoin"):
                submit("a","ln-pay",ticket,3)
            self.assertEqual(submit("a","ln-pay",ticket,4,confirm="MAINNET")["state"],"uncertain")
            self.assertEqual(submit("a","ln-status",None,5)[0]["state"],"paid")
            self.assertEqual(submit("b","ln-status",None,6)[0]["state"],"settled")
            with self.assertRaisesRegex(ValueError,"Confirm real bitcoin"):
                submit("a","ln-sync",None,7)
        self.assertEqual(calls.count("lightning/pay"),1)
        self.assertFalse(any(p.startswith("wallet/sync") for p in calls))
        for side,expected in (("a",978),("b",1020)):
            report = (root / side / "status.json").read_text()
            self.assertNotIn(invoice,report)
            self.assertEqual(json.loads(report)["balance"],expected)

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
        e.wallet.prepare_send.assert_not_called()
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
        self.e.wallet.prepare_send.assert_not_called()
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
