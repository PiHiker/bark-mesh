"""No external connections. Each side has an independent journal and radio queue."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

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
        wallet.send.return_value = 12
        wallet.movement.return_value = None
        radio = Mock(model="Lab", firmware="lab", preset=0)
        radio.ready.return_value = True
        radio.outbox = []
        radio.send.side_effect = radio.outbox.append
        e = Engine(self.path / side, wallet, radio, lambda: self.t, gateway=gateway)
        self.addCleanup(e.db.close)
        return e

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
        a.wallet.movement.return_value = 12
        claim = self.deliver(b, a)
        a.receive(claim)
        b.receive(offer)
        with self.assertRaises(ValueError):
            b.action("pickup", ref)
        a.wallet.send.assert_called_once_with(b.wallet.address.return_value, 75)
        self.deliver(a, b)
        self.assertEqual(b.get(ref)["state"], "claiming")
        b.wallet.movement.return_value = 15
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
        a.wallet.movement.return_value = 12
        self.deliver(b, a)
        a.action("resend", ref)
        self.assertEqual(len(a.radio.outbox), 2)
        a.wallet.send.assert_called_once()
        b.wallet.movement.return_value = 7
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
        restarted.wallet.movement.return_value = 12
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
        b.wallet.movement.return_value = 12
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
        a.wallet.movement.return_value = 8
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
        b.wallet.movement.return_value = 12
        b.action("approve", ref)
        self.t += 3700
        b.radio.ready.return_value = True
        b.flush_notice()
        b.radio.send.assert_not_called()
        self.assertEqual(snapshot(a, 0)["payments"][0]["state"], "expired")
        self.assertFalse(a.unresolved())
        a.wallet.movement.return_value = 17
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
        a.wallet.movement.return_value = 12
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

    def test_probe_round_trip(self):
        self.a.probe()
        self.deliver(self.a, self.b)
        self.assertIsNotNone(self.a.challenge)
        self.deliver(self.b, self.a)
        self.assertIsNone(self.a.challenge)
        self.a.wallet.send.assert_not_called()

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
