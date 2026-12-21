"""No external connections. Each side has an independent journal and radio queue."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from engine import Engine
from protocol import frame
from station import bind_pair, command, snapshot


class Pair(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.t = 1800000000
        self.a = self.node("a")
        self.b = self.node("b")

    def node(self, side):
        wallet = Mock()
        wallet.balance.return_value = 600
        wallet.address.return_value = "tark1" + "q"*126
        wallet.send.return_value = 12
        wallet.movement.return_value = None
        radio = Mock(model="Lab", firmware="lab", preset=0)
        radio.ready.return_value = True
        radio.outbox = []
        radio.send.side_effect = radio.outbox.append
        e = Engine(self.path / side, wallet, radio, lambda: self.t)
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
