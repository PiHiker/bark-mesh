"""Real Ark adapter with a simulated Barkd and no wallet or network."""
import os
import unittest
from unittest.mock import Mock, patch

from bark import Bark
from engine import Engine
from protocol import frame
from renewal import Renewal


@patch.dict(os.environ, BM_NETWORK="mainnet")
class SendBoundary(unittest.TestCase):
    address = "ark1" + "q" * 126

    def setUp(self):
        self.now = 1800000000
        wallet = Bark()
        wallet.call = Mock(side_effect=self.barkd)
        self.e = Engine(":memory:", wallet, Mock(), lambda: self.now)
        self.addCleanup(self.e.db.close)
        self.e.renewal = Renewal(self.e)
        self.parses = self.posts = 0
        self.on_parse = Mock()

    def barkd(self, path, body=None):
        if path == "wallet/ark-info":
            return {"network": "bitcoin"}
        if path == "wallet/balance":
            return {"spendable_sat": 600}
        if path.startswith("history"):
            return []
        if path == "wallet/parse-destination":
            self.parses += 1
            self.on_parse()
            return {"options": [{"kind": "ark", "errors": []}]}
        if path == "wallet/send":
            self.posts += 1
            self.pending_at_post = self.e.pending_debits()
            raise TimeoutError()
        self.fail(path)

    def external(self):
        ticket = self.e.review_destination(self.address, 11)["ticket"]
        return lambda: self.e.send_external(ticket, confirm_mainnet=True)

    def peer(self):
        self.ident = self.e.start("send", 11)
        reply = frame("A", self.ident, 11, self.e.get(self.ident)["expires"], self.address)
        return lambda: self.e.receive(reply)

    def test_external_validation_timeout_allows_new_review_and_renewal(self):
        confirm = self.external()
        self.on_parse.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            confirm()
        self.assertEqual((self.posts, self.e.external_activity()), (0, []))
        self.assertFalse(self.e.renewal.busy())
        self.on_parse.side_effect = None
        self.external()
        with self.assertRaises(ValueError):
            confirm()

    def test_external_slow_validation_expires_before_journal(self):
        confirm = self.external()
        self.on_parse.side_effect = lambda: setattr(self, "now", self.now + 300)
        with self.assertRaisesRegex(ValueError, "expired"):
            confirm()
        self.assertEqual((self.posts, self.e.external_activity()), (0, []))

    def test_external_lost_reply_keeps_lock(self):
        confirm = self.external()
        self.assertEqual(confirm()["state"], "uncertain")
        with self.assertRaises(ValueError):
            confirm()
        self.assertEqual((self.posts, self.pending_at_post, self.e.pending_debits()), (1, 1, 1))
        self.assertTrue(self.e.renewal.busy())

    def test_peer_validation_timeout_leaves_offer(self):
        reply = self.peer()
        self.on_parse.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            reply()
        self.assertEqual(self.e.get(self.ident)["state"], "offered")
        self.assertEqual((self.posts, self.e.pending_debits()), (0, 0))
        self.now += 901
        self.assertFalse(self.e.renewal.busy())

    def test_peer_single_preflight_then_lost_reply_keeps_lock(self):
        reply = self.peer()
        with self.assertRaises(TimeoutError):
            reply()
        self.assertEqual(self.e.get(self.ident)["state"], "uncertain")
        self.assertEqual((self.parses, self.posts, self.pending_at_post), (1, 1, 1))
        self.assertEqual(self.e.pending_debits(), 1)
        self.assertTrue(self.e.renewal.busy())
