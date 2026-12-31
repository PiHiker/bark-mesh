"""No external connections. Each side has an independent journal and radio queue."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from bark import Movement
from engine import Engine
from protocol import frame
from station import bind_pair, command, demo_command, snapshot


class Pair(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.t = 1800000000
        self.a = self.node("a")
        self.b = self.node("b")

    def node(self, side, gateway=False):
        wallet = Mock()
        wallet.balance.return_value = 600
        wallet.address.return_value = "tark1" + "q"*126
        def prepare(address, amount):
            wallet.check(address)
            return lambda: wallet.send(address, amount)
        wallet.prepare_send.side_effect = prepare
        wallet.send.return_value = 12
        wallet.movement.return_value = None
        radio = Mock(model="Lab", firmware="lab", preset=0)
        radio.ready.return_value = True
        radio.outbox = []
        radio.send.side_effect = radio.outbox.append
        e = Engine(self.path / side, wallet, radio, lambda: self.t, gateway=gateway)
        self.addCleanup(e.db.close)
        return e

    def test_wallet_free_relay_ignores_all_payment_frames_but_keeps_chat_and_probes(self):
        from protocol import chat_frame
        relay = self.node("relay", gateway=True)
        relay.relay_only = True
        ident = "ab"*16
        for op in "DGRCAS":
            address = "tark1"+"q"*126 if op in "RCA" else ""
            relay.receive(frame(op, ident, 21, self.t+300, address))
        self.assertIsNone(relay.get(ident))
        self.assertFalse(relay.wallet.mock_calls)
        self.assertFalse(relay.radio.outbox)
        self.assertEqual(list(map(tuple, relay.db.execute("SELECT DISTINCT event,ref FROM log"))),
                         [("Relay ignored peer payment", "")])
        relay.receive(chat_frame(ident, self.t+60, "hello"))
        self.assertEqual(relay.db.execute("SELECT body FROM messages").fetchone()[0], "hello")
        self.a.probe()
        relay.receive(self.a.radio.outbox.pop())
        self.a.receive(relay.radio.outbox.pop())
        self.assertIsNone(self.a.challenge)
        relay.probe()
        self.a.receive(relay.radio.outbox.pop())
        relay.receive(self.a.radio.outbox.pop())
        self.assertIsNone(relay.challenge)
        self.assertFalse(relay.wallet.mock_calls)

    def test_pending_send_is_published_to_monitor_before_bark_blocks(self):
        from dashboard import read_side
        from station import export
        e=self.a
        root=self.path/"reports"
        (root/"a").mkdir(parents=True)
        e.wallet.external_history.return_value={}
        e.publish=lambda:export(e,600)
        address="tark1"+"q"*126
        review=e.review_destination(address,11)
        def before_debit(addr,sats):
            report=read_side("a",root)
            self.assertNotIn(address,json.dumps(report))
            self.assertNotIn(review["ticket"],json.dumps(report))
            line=report["external"][0]
            self.assertEqual((line["role"],line["sats"],line["state"]),("pay",11,"sending"))
            e.wallet.external_history.return_value={12:("successful",11)}
            return 12
        e.wallet.send.side_effect=before_debit
        with patch.dict(os.environ,SIDE="a"),patch("station.REPORT",root/"a"/"status.json"):
            self.assertEqual(e.send_external(review["ticket"])["state"],"sent")
        e.wallet.send.assert_called_once()

    def test_external_payment_review_one_debit_and_reusable_destination(self):
        e=self.a
        address="tark1"+"q"*126
        history={7:("successful",11)}
        e.wallet.external_history.side_effect=lambda addr,incoming: dict(history)
        def send(addr,sats):
            self.assertEqual((addr,sats),(address,11))
            history[12]=("successful",11)
            return 12
        e.wallet.send.side_effect=send
        review=command(e,["review-send",address,"11"])
        self.assertEqual(review["address"],address)
        e.wallet.send.assert_not_called()
        self.assertEqual(command(e,["confirm-send",review["ticket"]])["state"],"sent")
        with self.assertRaises(ValueError):
            command(e,["confirm-send",review["ticket"]])
        self.assertEqual(e.wallet.send.call_count,1)
        self.assertFalse(e.radio.outbox)
        with patch.dict(os.environ,SIDE="a"):
            public=json.dumps(snapshot(e,589))
        self.assertNotIn(address,public)
        self.assertNotIn(review["ticket"],public)

    def test_gateway_offer_requires_spare_balance_and_a_different_local_payout(self):
        e = self.a
        address = "tark1"+"q"*126
        payout = "tark1"+"p"*126
        for config in ("", "invalid", "ark1"+"p"*126, address):
            e.gateway_fee_address = config
            self.assertNotIn("optional_fee_sats", e.review_destination(address, 11))
        e.gateway_fee_address = payout
        e.wallet.balance.return_value = 11
        self.assertNotIn("optional_fee_sats", e.review_destination(address, 11))
        e.wallet.balance.return_value = 12
        self.assertEqual(e.review_destination(address, 11)["optional_fee_sats"], 1)
        e.gateway = True
        self.assertNotIn("optional_fee_sats", e.review_destination(address, 11))
        e.wallet.send.assert_not_called()

    def test_gateway_fee_requires_its_own_valid_ticket_and_destination(self):
        for fault in ("purpose", "expired", "changed", "balance", "invalid", "restarted"):
            with self.subTest(fault=fault):
                e = self.node(fault)
                e.gateway_fee_address = "tark1"+"p"*126
                e.wallet.external_history.side_effect = [{}, {12:("successful",11)}]
                review = e.review_destination("tark1"+"q"*126, 11)
                offer = e.send_external(review["ticket"])["gateway_fee"]
                self.assertEqual(offer["sats"], 1)
                offer["address"] = "tark1"+"c"*126
                if fault=="expired":
                    self.t += 300
                if fault=="changed":
                    e.gateway_fee_address = offer["address"]
                if fault=="balance":
                    e.wallet.balance.return_value = 0
                if fault=="invalid":
                    e.wallet.check.side_effect = ValueError("Invalid payout")
                if fault=="restarted":
                    e = self.node(fault)
                with self.assertRaises(ValueError):
                    command(e, ["confirm-send" if fault=="purpose" else "confirm-gateway-fee", offer["ticket"]])
                self.assertEqual(len(e.external_activity()), 1)
                self.assertEqual(e.wallet.send.call_count, int(fault!="restarted"))

    def test_gateway_fee_never_offered_for_late_or_failed_debit(self):
        for outcome in ("failed", "submitted", "uncertain"):
            e = self.node(outcome)
            e.gateway_fee_address = "tark1"+"p"*126
            e.wallet.external_history.return_value = {}
            if outcome == "uncertain":
                e.wallet.send.side_effect = TimeoutError
            if outcome == "failed":
                e.wallet.external_history.side_effect = [{}, {12:("failed",11)}]
            ticket = e.review_destination("tark1"+"q"*126, 11)["ticket"]
            self.assertEqual(e.send_external(ticket), {"state":outcome})
            if outcome != "failed":
                e.wallet.external_history.return_value = {12:("successful",11)}
                self.assertEqual(e.check_external()[0]["state"], "sent")
            self.assertIsNone(e.external_review)
            e.wallet.send.assert_called_once()

    def test_uncertain_fee_stays_separate_through_restart(self):
        e = self.a
        e.gateway_fee_address = "tark1"+"p"*126
        e.wallet.external_history.side_effect = [{}, {12:("successful",11)}, {}]
        e.wallet.send.side_effect = [12, TimeoutError]
        ticket = e.review_destination("tark1"+"q"*126, 11)["ticket"]
        offer = e.send_external(ticket)["gateway_fee"]
        self.assertEqual(command(e, ["confirm-gateway-fee",offer["ticket"]]), {"state":"uncertain"})
        again = self.node("a")
        self.assertEqual(again.pending_debits(), 1)
        again.wallet.external_history.return_value = {13:("successful",1)}
        self.assertEqual([(x["sats"],x["state"],x["gateway_fee"]) for x in again.check_external()],
                         [(1,"sent",True),(11,"sent",False)])
        again.wallet.send.assert_not_called()

    def test_external_uncertain_restart_reconciles_without_repaying(self):
        e=self.a
        address="tark1"+"p"*126
        old={5:("successful",11)}
        e.wallet.external_history.return_value=old
        e.wallet.send.side_effect=TimeoutError
        review=e.review_destination(address,11)
        self.assertEqual(e.send_external(review["ticket"])["state"],"uncertain")
        again=self.node("a")
        again.wallet.external_history.return_value=old
        self.assertEqual(again.check_external()[0]["state"],"uncertain")
        with self.assertRaisesRegex(ValueError,"external payment"):
            again.available()
        again.wallet.external_history.return_value={**old,6:("successful",11)}
        self.assertEqual(again.check_external()[0]["state"],"sent")
        self.assertFalse(again.external_pending())
        again.wallet.send.assert_not_called()

    def test_terminal_failure_must_match_the_submitted_debit(self):
        for e,status in [(self.a,"canceled"),(self.b,"failed")]:
            e.wallet.external_history.return_value={}
            approved=e.review_destination("tark1"+"q"*126,11)
            self.assertEqual(e.send_external(approved["ticket"])["state"],"submitted")
            e.wallet.external_history.return_value={12:(status,15),13:(status,11)}
            e.check_external()
            self.assertTrue(e.external_pending())
            e.wallet.external_history.return_value={12:(status,11)}
            self.assertEqual(e.check_external()[0]["state"],"failed")
            self.assertFalse(e.external_pending())
            e.wallet.send.assert_called_once()

    def test_operator_clear_external_checks_for_pending_ambiguous_or_late_debits(self):
        for e, late in ((self.a,False),(self.b,True)):
            e.wallet.external_history.return_value={}
            e.wallet.send.side_effect=TimeoutError
            review=e.review_destination("tark1"+"p"*126,11)
            e.send_external(review["ticket"])
            with self.assertRaises(ValueError):
                command(e,["external","--abandon"])
            self.t += 601
            e.wallet.call.return_value=[dict(status="pending")]
            with self.assertRaises(ValueError):
                e.clear_external()
            e.wallet.call.return_value=[]
            e.wallet.external_history.return_value={3:("successful",20)}
            with self.assertRaises(ValueError):
                e.clear_external()
            self.assertTrue(e.external_pending())
            e.wallet.external_history.return_value={3:("successful",11)} if late else {}
            state=command(e,["external","--abandon"])[0]["state"]
            self.assertEqual(state,"sent" if late else "abandoned")
            self.assertEqual(e.available(),600)
            e.wallet.send.assert_called_once()

    def test_submitted_is_reserved_and_notice_loss_preserves_verified_debit(self):
        ident = self.a.start("send", 50)
        self.a.change(ident,"submitted",self.a.wallet.address(),12)
        self.assertEqual(self.a.available(),550)
        self.a.wallet.movement.return_value=Movement(12, "successful")
        self.a.radio.send.side_effect=ConnectionError
        self.a.check_history()
        self.assertEqual(self.a.get(ident)["state"],"sent")
        self.a.wallet.send.assert_not_called()

    @patch.dict(os.environ, {"SIDE":"a"})
    def test_holds_stay_visible_beyond_both_history_limits(self):
        e = self.a
        e.wallet.external_history.return_value = {}
        e.wallet.send.side_effect = TimeoutError
        approved = e.review_destination(e.wallet.address(), 11)
        self.assertEqual(e.send_external(approved["ticket"])["state"], "uncertain")
        for i in range(12):
            self.t += 1
            e.receive_address()
        self.assertEqual(e.check_external(sync=True)[0]["state"], "uncertain")
        self.assertTrue(e.external_pending())
        for i in range(32):
            e.add(f"{i:032x}", "send", "pay", 1, self.t+60, "", "submitted")
        for i in range(32, 64):
            e.add(f"{i:032x}", "send", "receive", 1, self.t+60, "", "received")
        for full in (False, True):
            info = snapshot(e, 600, full=full)
            self.assertEqual(info["pending_debits"], 33)
            self.assertEqual(info["external"][0]["state"], "uncertain")
            self.assertEqual(len(info["external"]), 12)
            self.assertEqual(len(info["payments"]), 30)
            self.assertTrue(all(p["state"] == "submitted" for p in info["payments"]))

    def test_external_address_credit_only_after_matching_history(self):
        e=self.a
        e.wallet.external_history.side_effect=[{}, {}, {4:("pending",500)}, {4:("successful",500)}]
        addr=command(e,["receive-address"])["address"]
        self.assertTrue(addr.startswith("tark1"))
        for expected in ["waiting","waiting","received"]:
            result=command(e,["check-external"])
            self.assertEqual(result[0]["state"],expected)
        self.assertEqual(result[0]["sats"],500)
        self.assertFalse(e.radio.outbox)

    def test_external_signet_limits_review_and_replay(self):
        e=self.a
        addr="tark1"+"p"*126
        e.wallet.external_history.return_value={}
        for bad in ("ark1"+"p"*125,"TARK1"+"p"*125,addr+"?amount=1","https://"+addr):
            with self.assertRaises(ValueError): e.review_destination(bad,5)
        def demo(kind,value,n):
            return demo_command(e,dict(network="signet",action=kind,value=value,nonce=str(n)*32))
        for amount in (0,True,-7,101,"22"):
            with self.assertRaises(ValueError): demo("review-send",dict(address=addr,sats=amount),1)
        large=e.review_destination(addr,500)
        with self.assertRaises(ValueError): demo("confirm-send",large["ticket"],2)
        review=demo("review-send",dict(address=addr,sats=9),3)
        self.t+=300
        with self.assertRaises(ValueError):demo("confirm-send",review["ticket"],4)
        with patch.dict(os.environ,BM_NETWORK="mainnet"):
            with self.assertRaises(ValueError): command(e,["receive-address"])
            with self.assertRaises(ValueError): command(e,["external","--abandon"])
            with self.assertRaises(ValueError): command(e,["review-send",addr,"5"])
        e.wallet.send.assert_not_called()

    @patch.dict(os.environ, BM_NETWORK="mainnet", SIDE="a")
    def test_external_mainnet_cli_receive_review_and_confirm_once(self):
        e = self.a
        ours, theirs = ("ark1"+c*126 for c in "qp")
        e.wallet.address.return_value = ours
        e.wallet.external_history.return_value = {}
        self.assertEqual(command(e, ["receive-address"]), {"address":ours})
        e.wallet.external_history.return_value = {3:("successful",21)}
        receipt = command(e, ["check-external"])[0]
        self.assertEqual((receipt["state"],receipt["sats"]), ("received",21))
        self.assertNotIn(ours, json.dumps(receipt))
        e.wallet.external_history.return_value = {}
        ticket = command(e, ["review-send",theirs,"21"])["ticket"]
        with self.assertRaisesRegex(ValueError, "confirm-mainnet"):
            command(e, ["confirm-send",ticket])
        with self.assertRaises(ValueError):
            e.send_external(ticket)
        e.wallet.send.assert_not_called()
        e.wallet.external_history.side_effect = [{}, {12:("successful",21)}]
        args = ["confirm-send",ticket,"--confirm-mainnet"]
        self.assertEqual(command(e, args), {"state":"sent"})
        with self.assertRaises(ValueError):
            command(e, args)
        e.wallet.send.assert_called_once_with(theirs, 21)
        self.assertEqual(e.pending_debits(), 0)

    @patch.dict(os.environ, BM_NETWORK="mainnet")
    def test_external_mainnet_wrong_network_or_used_destination_blocks_send(self):
        e = self.a
        addr = "ark1"+"p"*126
        e.wallet.external_history.return_value = {}
        for bad in ("t"+addr, addr+"?amount=21", addr.upper()):
            with self.assertRaises(ValueError):
                e.review_destination(bad,21)
        t = e.review_destination(addr,21)["ticket"]
        with patch.dict(os.environ, BM_NETWORK="signet"), self.assertRaises(ValueError):
            command(e, ["confirm-send", t])
        t = e.review_destination(addr,21)["ticket"]
        e.wallet.require_unused.side_effect = ValueError("used")
        with self.assertRaisesRegex(ValueError, "used"):
            command(e, ["confirm-send", t,"--confirm-mainnet"])
        with self.assertRaisesRegex(ValueError, "used"):
            e.review_destination(addr,21)
        e.wallet.send.assert_not_called()

    def deliver(self, sender, recipient):
        packet = sender.radio.outbox.pop(0)
        recipient.receive(packet)
        return packet

    def test_gift_requires_pickup_and_rejects_replay(self):
        a, b = self.a, self.b
        ref = a.start("gift", 75)
        offer = self.deliver(a, b)
        self.assertEqual(b.get(ref)["state"], "available")
        self.assertEqual(b.radio.outbox, [])
        a.wallet.send.assert_not_called()
        b.wallet.address.assert_not_called()
        b.action("pickup", ref)
        a.wallet.movement.return_value = Movement(12, "successful")
        claim = self.deliver(b, a)
        a.receive(claim)
        b.receive(offer)
        with self.assertRaises(ValueError):
            b.action("pickup", ref)
        a.wallet.send.assert_called_once_with(b.wallet.address.return_value, 75)
        self.deliver(a, b)
        self.assertEqual(b.get(ref)["state"], "claiming")
        b.wallet.movement.return_value = Movement(15, "successful")
        b.sync()
        self.assertEqual(b.get(ref)["state"], "received")
        self.assertEqual(b.get(ref)["movement"], 15)

    def test_direct_address_recovery_and_lost_notice(self):
        a, b = self.a, self.b
        ref = a.start("send", 42)
        offer = self.deliver(a, b)
        first = b.radio.outbox.pop()
        b.receive(offer)
        self.assertFalse(b.radio.outbox)
        self.t += 16
        a.action("resend", ref)
        self.deliver(a, b)
        self.assertEqual(first, b.radio.outbox[0])
        b.wallet.address.assert_called_once()
        a.wallet.movement.return_value = Movement(12, "successful")
        self.deliver(b, a)
        a.action("resend", ref)
        self.assertEqual(len(a.radio.outbox), 2)
        a.wallet.send.assert_called_once()
        b.wallet.movement.return_value = Movement(7, "successful")
        self.t += 910
        b.sync()
        self.assertEqual(b.get(ref)["state"], "received")

    def test_resend_keeps_original_terms_and_only_accepts_outgoing_requests(self):
        a, b = self.a, self.b
        ref = a.start("request", 42)
        msg = self.deliver(a, b)
        self.t += 90
        retry = dict(action="resend-request", value=ref, nonce="1"*32)
        with self.assertRaises(ValueError):
            demo_command(b, retry)
        demo_command(a, retry)
        self.assertEqual(self.deliver(a, b), msg)
        a.wallet.address.assert_called_once()
        b.wallet.send.assert_not_called()
        with self.assertRaises(ValueError):
            demo_command(a, dict(retry, value=a.start("gift", 42), nonce="2"*32))

    @patch.dict(os.environ, {"BM_NETWORK":"mainnet"})
    def test_disconnected_gateway_still_enforces_network_limit_and_consent(self):
        b = self.b
        b.gateway = True
        b.radio.ready.return_value = False
        b.add("1"*32, "request", "pay", 42, self.t+900, "ark1"+"q"*126, "review")
        b.add("2"*32, "request", "pay", 101, self.t+900, "ark1"+"s"*126, "review")
        approve = dict(action="approve", value="1"*32, nonce="3"*32, network="mainnet")
        for bad in (approve, dict(approve, network="signet"), dict(approve, value="2"*32, confirm="MAINNET")):
            with self.assertRaises(ValueError):
                demo_command(b, bad)
        b.wallet.send.assert_not_called()
        demo_command(b, dict(approve, confirm="MAINNET"))
        b.wallet.send.assert_called_once_with("ark1"+"q"*126, 42)

    @patch.dict(os.environ, {"SIDE":"b"})
    def test_submission_time_excludes_approval_delay_and_survives_restart(self):
        ref = self.a.start("request", 21)
        self.deliver(self.a,self.b)
        self.t += 75
        start = self.t
        self.b.action("approve",ref)
        self.b.db.close()
        restarted = self.node("b")
        self.t += 200
        restarted.wallet.movement.return_value = Movement(12, "successful")
        restarted.sync()
        row = snapshot(restarted,579)["payments"][0]
        self.assertEqual((row["state"],row["started"],row["updated"]),("sent",start,start+200))

    def test_request_requires_one_explicit_approval(self):
        a, b = self.a, self.b
        ref = command(a, ["request", "33"])["id"]
        msg = self.deliver(a, b)
        b.receive(msg)
        b.wallet.send.assert_not_called()
        self.assertEqual(b.get(ref)["state"], "review")
        with self.assertRaises(ValueError):
            command(b, ["approve", ref[:8]])
        command(b, ["approve", ref])
        self.assertEqual(b.get(ref)["state"], "submitted")
        with self.assertRaises(ValueError):
            b.action("approve", ref)
        b.wallet.send.assert_called_once_with(a.wallet.address.return_value, 33)

    def test_gateway_approval_survives_disconnect_and_retries_only_the_notice(self):
        a, b = self.a, self.b
        b.gateway = True
        ref = demo_command(a, dict(action="request", value=42, nonce="1"*32))["id"]
        request = self.deliver(a, b)
        with self.assertRaisesRegex(ValueError, "Terms changed"):
            b.receive(frame("R", ref, 42, self.t+900, "tark1"+"s"*126))
        b.radio.ready.return_value = False
        b.wallet.movement.return_value = Movement(12, "successful")
        b.wallet.send.assert_not_called()
        demo_command(b, dict(action="approve", value=ref, nonce="2"*32))
        self.assertEqual(b.get(ref)["state"], "sent")
        b.wallet.send.assert_called_once_with(a.wallet.address.return_value, 42)
        b.radio.send.assert_not_called()
        b.db.close()
        restarted = self.node("b", gateway=True)
        restarted.receive(request)
        with self.assertRaises(ValueError):
            demo_command(restarted, dict(action="approve", value=ref, nonce="3"*32))
        restarted.radio.send.side_effect = ConnectionError()
        restarted.flush_notice()
        restarted.radio.send.side_effect = restarted.radio.outbox.append
        restarted.flush_notice()
        restarted.flush_notice()
        self.assertEqual(len(restarted.radio.outbox), 1)
        restarted.wallet.send.assert_not_called()
        self.deliver(restarted, a)
        self.assertEqual(a.get(ref)["state"], "requested")
        self.assertFalse(command(a, ["check-receipt", ref])["received"])
        a.wallet.movement.return_value = Movement(8, "successful")
        result = demo_command(a, dict(action="check-receipt", value=ref, nonce="4"*32))
        self.assertTrue(result["received"])
        self.assertEqual(a.get(ref)["state"], "received")
        a.wallet.send.assert_not_called()

    def test_only_gateway_can_pay_a_delivered_request_without_a_radio(self):
        ref = self.a.start("request", 21)
        self.deliver(self.a, self.b)
        b = self.b
        b.radio.ready.return_value = False
        with self.assertRaises(ValueError):
            command(b, ["approve", ref])
        b.gateway = True
        with self.assertRaises(ValueError):
            demo_command(b, dict(action="send", value=20, nonce="2"*32))
        with self.assertRaises(ValueError):
            b.pay(b.get(ref), "tark1"+"s"*126)
        with self.assertRaises(ValueError):
            command(b, ["check-receipt", ref])
        self.t += 900
        with self.assertRaisesRegex(ValueError, "expired"):
            demo_command(b, dict(action="approve", value=ref, nonce="3"*32))
        b.wallet.send.assert_not_called()

    @patch.dict(os.environ, {"SIDE":"a"})
    def test_request_expiry_stops_approval_but_allows_late_collection(self):
        a, b = self.a, self.b
        ref = a.start("request", 22, 1)
        self.deliver(a, b)
        b.gateway = True
        b.radio.ready.return_value = False
        b.wallet.movement.return_value = Movement(12, "successful")
        b.action("approve", ref)
        self.t += 3700
        b.radio.ready.return_value = True
        b.flush_notice()
        b.radio.send.assert_not_called()
        self.assertEqual(snapshot(a, 0)["payments"][0]["state"], "expired")
        self.assertFalse(a.unresolved())
        a.wallet.movement.return_value = Movement(17, "successful")
        command(a, ["check-receipt", ref])
        self.assertEqual(snapshot(a, 22)["payments"][0]["state"], "received")
        with self.assertRaises(ValueError):
            command(a, ["check-receipt", ref])
        a.wallet.sync.assert_called_once()

    def test_block_unknown_wrong_kind_changed_terms_and_expired_claim(self):
        ref = self.a.start("gift", 21, 1)
        addr = self.b.wallet.address()
        for op, ident, amount, expires in (("C", "b"*32, 21, 60), ("C", ref, 21, 61),
                                           ("C", ref, 22, 60), ("C", ref, 21, 3601+15)):
            with self.assertRaises(ValueError):
                self.a.receive(frame(op, ident, amount, self.t+expires, addr))
        self.a.receive(frame("A", ref, 21, self.t+60, addr))
        self.t += 60
        with self.assertRaises(ValueError):
            self.a.receive(frame("C", ref, 21, self.t, addr))
        self.a.wallet.send.assert_not_called()

    def test_external_debit_cannot_verify_another_request(self):
        e = self.a
        addr = e.wallet.address()
        e.wallet.external_history.side_effect = [{}, {12: ("successful", 11)}]
        result = e.send_external(e.review_destination(addr, 11)["ticket"])
        self.assertEqual(result["state"], "sent")
        ident = "1"*32
        e.receive(frame("R", ident, 11, self.t+600, addr))
        e.wallet.send.side_effect = TimeoutError
        with self.assertRaisesRegex(ValueError, "unused"):
            e.action("approve", ident)
        e.sync()
        self.assertEqual(e.wallet.send.call_count, 1)
        self.assertEqual(e.get(ident)["state"], "review")
        self.assertFalse(e.radio.outbox)

    def test_debit_cannot_cross_journals_or_be_used_twice(self):
        e = self.a
        e.wallet.external_history.side_effect = [{}, {12: ("successful", 11)}]
        e.send_external(e.review_destination(e.wallet.address(), 11)["ticket"])
        ident = e.start("send", 11)
        with self.assertRaisesRegex(ValueError, "movement"):
            e.pay(e.get(ident), "tark1"+"p"*126)
        e.wallet.movement.return_value = Movement(12, "successful")
        e.sync()
        self.assertEqual(e.get(ident)["state"], "uncertain")
        self.assertIsNone(e.get(ident)["movement"])
        self.assertFalse(e.debit_available(True))
        self.assertFalse(e.debit_available(0))
        e.wallet.movement.return_value = Movement(13, "successful")
        e.sync()
        self.assertEqual(e.get(ident)["state"], "sent")
        self.assertFalse(e.debit_available(13))
        self.assertTrue(e.debit_available(13, peer=ident))

    def test_peer_busy_rejects_new_work_before_any_reservation(self):
        e = self.a
        e.radio.peer_busy = True
        for kind in ("send", "gift", "request"):
            with self.assertRaisesRegex(ValueError, "catching up"):
                e.start(kind, 11)
        with self.assertRaisesRegex(ValueError, "catching up"):
            e.chat("hello")
        self.assertFalse(e.db.execute("SELECT 1 FROM payments").fetchone())
        e.wallet.address.assert_not_called()
        e.radio.send.assert_not_called()
        e.radio.peer_busy = False
        e.chat("hello")
        e.radio.send.assert_called_once()

    def test_preflight_write_failure_rolls_back_before_wallet_call(self):
        import sqlite3
        e = self.a
        ident = e.start("send", 11)
        e.db.execute("""CREATE TRIGGER fail_preflight BEFORE INSERT ON peer_preflight
            BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            e.pay(e.get(ident), e.wallet.address())
        self.assertEqual(e.get(ident)["state"], "offered")
        self.assertFalse(e.db.in_transaction)
        self.assertFalse(e.db.execute("SELECT * FROM payment_timing").fetchone())
        e.wallet.send.assert_not_called()

    def test_timeout_after_submission_does_not_repay(self):
        a, b = self.a, self.b
        ref = a.start("send", 30)
        self.deliver(a, b)
        address = b.radio.outbox.pop()
        a.wallet.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            a.receive(address)
        self.assertEqual(a.get(ref)["state"], "uncertain")
        a.receive(address)
        a.sync()
        a.wallet.send.assert_called_once()
        a.wallet.movement.return_value = Movement(12, "successful")
        a.sync()
        self.assertEqual(a.get(ref)["state"], "sent")
        self.assertEqual(a.get(ref)["movement"], 12)

    def test_reopen_after_crash_at_spend_boundary(self):
        a, b = self.a, self.b
        ref = a.start("gift", 20)
        self.deliver(a, b)
        b.action("pickup", ref)
        packet = b.radio.outbox.pop()
        a.wallet.send.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            a.receive(packet)
        self.assertEqual(a.get(ref)["state"], "sending")
        a.db.close()
        restarted = self.node("a")
        restarted.receive(packet)
        self.assertEqual(restarted.get(ref)["state"], "uncertain")
        with self.assertRaises(ValueError):
            restarted.action("resend", ref)
        restarted.wallet.send.assert_not_called()

    def test_reserve_locally_and_release_at_expiry(self):
        self.a.start("gift", 500, 1)
        self.assertEqual(self.a.available(), 100)
        with self.assertRaises(ValueError):
            self.a.start("send", 101)
        ref = self.b.start("request", 250)
        self.deliver(self.b, self.a)
        with self.assertRaises(ValueError):
            self.a.action("approve", ref)
        self.t += 60
        self.assertEqual(self.a.available(), 600)
        self.a.action("approve", ref)
        self.a.wallet.send.assert_called_once()

    def test_disconnected_and_invalid_commands(self):
        for args in (["send", "0"], ["gift", "1", "0"], ["request", "501"],
                     ["send", "42", "61"], ["send", "42", "1", "1"], ["approve"]):
            with self.assertRaises(ValueError):
                command(self.a, args)
        self.a.radio.ready.return_value = False
        with self.assertRaises(ValueError):
            self.a.start("send", 10)
        self.a.wallet.send.assert_not_called()

    @patch("engine.time.monotonic", return_value=10.0)
    def test_probe_round_trip(self, clock):
        self.a.probe()
        self.deliver(self.a, self.b)
        self.assertIsNotNone(self.a.challenge)
        response = self.b.radio.outbox[0]
        clock.return_value = 18.5
        self.deliver(self.b, self.a)
        self.a.receive(response)
        self.assertIsNone(self.a.challenge)
        self.assertEqual(list(self.a.radio.outbox), [])
        rows = self.a.db.execute("SELECT event FROM log WHERE event LIKE 'Round trip%'")
        self.assertEqual([r[0] for r in rows], ["Round trip verified in 8.5 s"])
        self.a.wallet.send.assert_not_called()

    @patch("engine.time.monotonic", return_value=100.0)
    def test_late_probe_does_not_report_a_verified_round_trip(self, clock):
        self.a.probe()
        self.deliver(self.a, self.b)
        clock.return_value += 60
        self.deliver(self.b, self.a)
        self.assertIsNone(self.a.challenge)
        self.assertFalse(self.a.db.execute("SELECT 1 FROM log WHERE event LIKE 'Round trip%'").fetchone())

    @patch.dict(os.environ, {"OWN": "1", "PEER": "2", "PIN": "abc", "SIDE": "a"})
    def test_dashboard_omits_addresses_and_full_ids_and_pair_is_bound(self):
        bind_pair(self.a)
        ref = self.a.start("request", 21)
        exported = json.dumps(snapshot(self.a, 600))
        self.assertNotIn(ref, exported)
        self.assertNotIn("tark1", exported)
        self.assertIn(ref[:8], exported)
        os.environ["PIN"] = "changed"
        with self.assertRaises(RuntimeError):
            bind_pair(self.a)
