"""Synthetic rejected sends, lost replies and operator review, without a wallet."""
import hashlib
import os
from unittest import TestCase
from unittest.mock import patch

import chainproof
import test_lightning as ln
import test_onchain as btc
from renewal import Renewal
from station import command, demo_command


def transaction(n=500, marker=1, witness=True, program=bytes(32)):
    script = b"\x51\x20" + program
    version = bytes.fromhex("02000000")
    body = (b"\x01" + bytes([marker])*32 + bytes(4) + b"\x00" + bytes(4)
            + b"\x01" + n.to_bytes(8, "little") + bytes([len(script)]) + script)
    base = version + body + bytes(4)
    txid = hashlib.sha256(hashlib.sha256(base).digest()).digest()[::-1].hex()
    raw = version + b"\x00\x01" + body + b"\x01\x01x" + bytes(4) if witness else base
    return dict(txid=txid, tx=raw.hex(), confirmation={"height": 50, "hash": "ab"*32},
                onchain_fee_sat=200, balance_change_sat=-n-200, is_cpfp=False)


@patch.dict(os.environ, BM_NETWORK="signet", BM_EGRESS="tor", BM_ONCHAIN="1", BM_LIGHTNING="1", SIDE="a")
class DebitTests(TestCase):
    def refused(self, kind, *, prior=()):
        lightning = kind == "lightning"
        c = ln.LightningTests() if lightning else btc.ChainTests()
        c.setUp()
        self.addCleanup(c.doCleanups)
        if prior:
            c.transactions.extend(prior)
        self.c = c
        self.sent = 0
        self.calls = []
        self.balance = {k: 0 for k in ("pending_lightning_send_sat", "pending_offboard_sat",
            "pending_arkoor_send_sat", "pending_in_round_sat", "pending_board_sat")}
        self.when = c.e.now()
        self.history = [{"id": 5, "status": "successful"}]
        self.status = dict(state="unknown", payment_hash=ln.KEY, invoice=None, preimage=None)

        def call(path, body=None):
            self.calls.append(path)
            if path in ("onchain/send", "wallet/send-onchain", "lightning/pay"):
                self.sent += 1
                raise RuntimeError("Barkd HTTP 400")
            if path == "wallet/balance":
                return dict(self.balance, spendable_sat=1000)
            if path == "history":
                return self.history
            if path.startswith("lightning/sends/"):
                return self.status
            if path == "wallet/sync":
                return None
            return c.rest(path, body) if lightning else c.call(path, body)

        (c.wallet if lightning else c.w).call.side_effect = call
        if lightning:
            ticket = c.e.lightning.prepare(c.invoice)["ticket"]
            self.assertEqual(c.e.lightning.pay(ticket, confirmed=True)["state"], "uncertain")
        else:
            ticket = c.e.onchain.prepare(kind, btc.DEST, 500)["ticket"]
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                c.e.onchain.pay(ticket)
        c.e.db.close()
        c.open()
        self.e = c.e
        self.e.clock = lambda: self.when
        self.e.renewal = Renewal(self.e)
        self.assertTrue(self.e.renewal.busy())
        self.assertEqual(self.e.pending_debits(), 1)
        self.assertEqual(self.sent, 1)

    def approve(self, kind, *flags):
        review = command(self.e, ["debit-review", kind])
        return command(self.e, ["debit-abandon", review["ticket"], "--verified-unpaid", *flags])

    def test_native_exact_match_after_scan(self):
        self.refused("bitcoin")
        self.c.transactions.append(transaction())
        self.e.onchain.status()
        self.assertTrue(self.e.renewal.busy())
        self.calls.clear()
        result = self.e.onchain.status(scan=True)
        self.assertEqual(result["activity"][0]["state"], "confirmed")
        self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.calls.count("wallet/balance"), 1)
        self.assertEqual(self.calls.count("onchain/transactions"), 1)
        self.assertEqual(self.sent, 1)
        self.assertNotIn(btc.DEST, str(result))

    def test_bitcoin_ambiguity_keeps_lock(self):
        self.refused("bitcoin")
        orig, = self.c.transactions
        first = transaction()
        self.when += 601
        for changed in ([first], [orig, first, transaction(marker=2)], [orig, transaction(499)],
                        [orig, dict(first, confirmation=None)], [orig, dict(first, is_cpfp=True)],
                        [orig, dict(first, tx="ab"*65)], [orig, dict(first, balance_change_sat=700)],
                        [orig, dict(first, txid="00"*32)], [orig, dict(first, onchain_fee_sat=True)]):
            self.c.transactions = changed
            self.e.onchain.status(scan=True)
            with self.assertRaises(ValueError):
                self.approve("bitcoin")
            self.assertEqual(self.e.pending_debits(), 1)
        self.assertEqual(self.sent, 1)

    def test_unrelated_confirmed_deposit_after_refusal(self):
        self.refused("bitcoin")
        self.when += 601
        deposit = dict(transaction(400, program=b"x"*32), balance_change_sat=400)
        deposit.pop("onchain_fee_sat")  # Unknown foreign inputs.
        for change in (dict(confirmation=None), dict(balance_change_sat=True),
                       dict(balance_change_sat=0), dict(balance_change_sat=401),
                       dict(txid="ff"*32), dict(is_cpfp=True), dict(onchain_fee_sat=-1)):
            self.c.transactions[1:] = [dict(deposit, **change)]
            with self.assertRaises(ValueError):
                self.approve("bitcoin")
        self.c.transactions[1:] = [dict(transaction(), balance_change_sat=100)]
        with self.assertRaises(ValueError):  # Positive net, but pays the reviewed script.
            self.approve("bitcoin")
        self.c.transactions[1:] = [deposit]
        self.assertEqual(self.approve("bitcoin")["state"], "abandoned")
        self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.sent, 1)

    def test_dropped_prior_unconfirmed_can_clear(self):
        self.refused("bitcoin", prior=[dict(transaction(marker=4), confirmation=None)])
        self.when += 601
        self.c.transactions.pop()
        self.assertIn("unconfirmed", command(self.e, ["debit-review", "bitcoin"])["warning"])
        self.assertEqual(self.approve("bitcoin")["state"], "abandoned")

    def test_dropped_prior_unconfirmed_allows_exact_match(self):
        self.refused("bitcoin", prior=[dict(transaction(marker=4), confirmation=None)])
        self.c.transactions[-1] = transaction()
        self.assertEqual(self.e.onchain.status(scan=True)["activity"][0]["state"], "confirmed")
        self.assertEqual(self.sent, 1)

    def test_missing_confirmed_legacy_and_malformed_snapshots_stay_locked(self):
        self.refused("bitcoin", prior=[dict(transaction(marker=4), confirmation=None)])
        self.when += 601
        self.c.transactions.clear()
        for raw in (None, b"", b"x", bytes(32)):
            self.e.db.execute("UPDATE btc_payments SET prior_unconfirmed=?", (raw,))
            with self.assertRaises(ValueError):
                self.approve("bitcoin")
            self.assertTrue(self.e.renewal.busy())

    def test_native_failed_before_history(self):
        self.refused("bitcoin")
        with self.assertRaisesRegex(ValueError, "ten minutes"):
            self.approve("bitcoin")
        self.when += 601
        self.assertEqual(self.approve("bitcoin")["state"], "abandoned")
        self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.sent, 1)
        self.assertIn("onchain/sync", self.calls)
        with self.assertRaises(ValueError):
            self.approve("bitcoin")

    def test_offboard_refusal_and_incomplete_or_late_history(self):
        self.refused("ark")
        self.when += 600
        before = self.history
        for self.history in ([], None, before*2, before+[dict(id=6, status="pending")],
                             before+[self.c.movement(id=6)]):
            with self.assertRaises(ValueError):
                self.approve("ark")
            self.assertTrue(self.e.renewal.busy())
        self.history = before
        self.assertEqual(self.approve("ark")["state"], "abandoned")
        self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.sent, 1)

    def test_unrelated_receipts_and_completed_refresh(self):
        self.refused("ark")
        self.when += 601
        receipt = dict(id=6, subsystem=dict(name="bark.arkoor", kind="receive"),
                       status="failed", sent_to=[], exited_vtxos=[], input_vtxos=[],
                       output_vtxos=[], received_on=[], effective_balance_sat=0)
        refresh = dict(receipt, id=7, subsystem=dict(name="bark.round", kind="refresh"),
                       status="successful", input_vtxos=["old"], output_vtxos=["new"],
                       metadata=dict(funding_txid="ab"*32), intended_balance_sat=0,
                       offchain_fee_sat=2, effective_balance_sat=-2)
        for bad in (dict(receipt, input_vtxos=["spent"]), dict(receipt, sent_to=["recipient"]),
                    dict(receipt, output_vtxos=["new"]), dict(receipt, effective_balance_sat=False),
                    dict(receipt, exited_vtxos=["exit"]), dict(receipt, status="pending"),
                    dict(receipt, subsystem=dict(name="bark.arkoor", kind="send")),
                    dict(refresh, output_vtxos=["old"]), dict(refresh, metadata={}),
                    dict(refresh, effective_balance_sat=-3), dict(refresh, offchain_fee_sat=True),
                    dict(refresh, received_on=["other"]), dict(refresh, intended_balance_sat=-1)):
            self.history[1:] = [bad]
            with self.assertRaises(ValueError):
                self.approve("ark")
            self.assertTrue(self.e.renewal.busy())
        self.history[1:] = [receipt, refresh, dict(receipt, id=8, status="canceled"),
                            dict(receipt, id=9, status="successful", effective_balance_sat=2,
                                 received_on=["address"], output_vtxos=["credit"])]
        self.assertEqual(self.approve("ark")["state"], "abandoned")
        self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.sent, 1)

    def test_failed_receive_with_same_hash_is_related(self):
        self.refused("lightning")
        self.when += 2*365*86400
        self.history.append(dict(id=6, status="failed", sent_to=[], exited_vtxos=[],
            subsystem=dict(name="bark.lightning_receive", kind="receive"),
            input_vtxos=[], output_vtxos=[], effective_balance_sat=0,
            metadata=dict(payment_hash=ln.KEY)))
        with self.assertRaises(ValueError):
            self.approve("lightning")
        self.history[-1]["metadata"] = {}
        self.assertEqual(self.approve("lightning")["state"], "abandoned")

    def test_strict_ticket_and_fresh_checks(self):
        self.refused("ark")
        self.when += 601
        review = command(self.e, ["debit-review", "ark"])
        args = ["debit-abandon", review["ticket"], "--verified-unpaid"]
        with self.assertRaises(ValueError):
            command(self.e, args[:2])
        with self.assertRaises(ValueError):
            demo_command(self.e, dict(action="debit-review", value="ark", nonce="f"*32))
        self.when += 301
        with self.assertRaises(ValueError):
            command(self.e, args)
        for key in self.balance:
            self.balance[key] = 1
            with self.assertRaises(ValueError):
                self.approve("ark")
            self.balance[key] = 0
        self.balance.pop("pending_offboard_sat")
        with self.assertRaises(ValueError):
            self.approve("ark")
        self.assertTrue(self.e.renewal.busy())

    def test_lightning_expiry_and_permanent_invoice_guard(self):
        self.refused("lightning")
        self.when += 601
        with self.assertRaisesRegex(ValueError, "expire"):
            self.approve("lightning")
        self.when += 2*365*86400
        self.assertEqual(self.approve("lightning")["state"], "abandoned")
        self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.e.lightning.check()[0]["state"], "abandoned")
        self.when = self.c.now
        with self.assertRaisesRegex(ValueError, "tracked"):
            self.e.lightning.prepare(ln.INV)
        self.assertEqual(self.sent, 1)

    def test_lightning_prior_htlc_cannot_be_abandoned(self):
        self.refused("lightning")
        self.status["state"] = "htlc-received"
        self.e.lightning.check()
        self.status["state"] = "unknown"
        self.e.lightning.check()
        self.when += 2*365*86400
        with self.assertRaises(ValueError):
            self.approve("lightning")
        self.assertTrue(self.e.renewal.busy())

    def test_late_settlement_cannot_be_abandoned(self):
        self.refused("lightning")
        self.when += 2*365*86400
        self.status["state"] = "paid"
        with self.assertRaises(ValueError):
            self.approve("lightning")
        self.assertEqual(self.e.lightning.check()[0]["state"], "paid")
        self.assertEqual(self.sent, 1)

    def assert_late_once(self):
        self.assertEqual(self.e.db.execute(
            "SELECT count(*) FROM log WHERE event LIKE 'Payment found after clearing%'"
        ).fetchone()[0], 1)
        self.assertEqual(self.e.pending_debits(), 0)
        self.assertEqual(self.sent, 1)

    def test_late_bitcoin_after_clearing_survives_restart(self):
        self.refused("bitcoin")
        self.when += 601
        self.approve("bitcoin")
        self.e.db.close()
        self.c.open()
        self.e = self.c.e
        self.c.transactions.append(dict(transaction(), confirmation=None))
        self.assertEqual(self.e.onchain.status(scan=True)["activity"][0]["state"], "abandoned")
        self.assertEqual(self.e.pending_debits(), 0)
        self.c.transactions[-1] = transaction()
        for _ in range(2):
            self.assertEqual(self.e.onchain.status(scan=True)["activity"][0]["state"], "confirmed")
        self.assert_late_once()

    def test_unrelated_confirmed_spend_cannot_hide_late_bitcoin(self):
        self.refused("bitcoin")
        self.when += 601
        self.approve("bitcoin")
        other = transaction(420, marker=2, program=b"x"*32)
        self.c.transactions.append(transaction())
        for ambiguous in (dict(other, confirmation=None), dict(other, txid="ab"*31+"01"),
                          transaction(420, marker=3), transaction(marker=4)):
            self.c.transactions[2:] = [ambiguous]
            self.assertEqual(self.e.onchain.status(scan=True)["activity"][0]["state"], "abandoned")
        self.c.transactions[2:] = [other]
        self.assertEqual(self.e.onchain.status(scan=True)["activity"][0]["state"], "confirmed")
        self.assert_late_once()

    def test_unrelated_confirmed_spend_keeps_open_attempt_locked(self):
        self.refused("bitcoin")
        self.c.transactions.extend([transaction(), transaction(420, marker=2, program=b"x"*32)])
        self.assertEqual(self.e.onchain.status(scan=True)["activity"][0]["state"], "uncertain")
        self.assertTrue(self.e.renewal.busy())
        self.assertEqual(self.sent, 1)

    def test_cleared_and_open_attempt_cannot_share_one_transaction(self):
        self.refused("bitcoin")
        self.when += 601
        self.approve("bitcoin")
        self.e.db.execute("""INSERT INTO btc_payments
            (ticket,source,sats,state,updated,digest,prior_txs)
            SELECT 'again',source,sats,'uncertain',updated,digest,prior_txs FROM btc_payments""")
        self.c.transactions.append(transaction())
        activity = self.e.onchain.status(scan=True)["activity"]
        self.assertEqual({r["state"] for r in activity}, {"abandoned", "uncertain"})
        self.assertTrue(self.e.renewal.busy())

    def test_only_one_exact_completed_offboard_can_resolve_overlapping_attempts(self):
        self.refused("ark")
        self.when += 601
        self.approve("ark")
        review = self.e.onchain.prepare("ark", btc.DEST, 500)
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.e.onchain.pay(review["ticket"])
        for moves in ([self.c.movement(id=6, status="pending")],
                      [self.c.movement(id=6, input_vtxos=["other"])],
                      [self.c.movement(id=6), self.c.movement(id=7)]):
            self.history[1:] = moves
            self.e.onchain.status()
            self.assertTrue(self.e.renewal.busy())
        self.history[1:] = [self.c.movement(id=6, metadata=dict(offboard_txid="aa"*32))]
        for _ in range(2):
            activity = self.e.onchain.status()["activity"]
            self.assertCountEqual([r["state"] for r in activity], ["settled", "abandoned"])
            self.assertFalse(self.e.renewal.busy())
        self.assertEqual(self.sent, 2)

    def test_late_offboard_after_clearing(self):
        self.refused("ark")
        self.when += 601
        self.approve("ark")
        self.history.append(self.c.movement(id=6, status="pending"))
        self.assertEqual(self.e.onchain.status()["activity"][0]["state"], "abandoned")
        self.history[-1] = self.c.movement(id=6, metadata=dict(offboard_txid="aa"*32))
        for _ in range(2):
            self.assertEqual(self.e.onchain.status()["activity"][0]["state"], "settled")
        self.assert_late_once()

    def test_late_lightning_only_matching_paid_on_manual_check(self):
        self.refused("lightning")
        self.when += 2*365*86400
        self.approve("lightning")
        self.calls.clear()
        self.status["state"] = "paid"
        self.e.lightning.checking = True
        self.e.lightning.check(sync=True)
        self.assertFalse(any(p.startswith("lightning/sends/") for p in self.calls))
        self.e.lightning.checking = False
        self.status["payment_hash"] = "00"*32
        self.assertEqual(self.e.lightning.check()[0]["state"], "abandoned")
        self.assertFalse(self.e.renewal.busy())
        self.status["payment_hash"] = ln.KEY
        for _ in range(2):
            self.assertEqual(self.e.lightning.check()[0]["state"], "paid")
        self.assertNotIn("wallet/sync", self.calls)
        self.assert_late_once()

    def test_mainnet_separate_confirmation(self):
        with patch.dict(os.environ, BM_NETWORK="mainnet"), patch.object(ln, "INV", ln.MAIN):
            self.refused("lightning")
            self.when += 2*365*86400
            with self.assertRaisesRegex(ValueError, "confirm-mainnet"):
                self.approve("lightning")
            self.assertTrue(self.e.renewal.busy())
            self.assertEqual(self.approve("lightning", "--confirm-mainnet")["state"], "abandoned")
            self.assertFalse(self.e.renewal.busy())

    def test_bitcoin_parsing(self):
        for witness in (False, True):
            tx = transaction(witness=witness)
            (_, script), = chainproof.outputs(tx)
            self.assertEqual(chainproof.script_digest(btc.DEST), hashlib.sha256(script).digest())
            for text in (tx["tx"][:-2], tx["tx"]+"00", "xx"*100):
                with self.assertRaises(ValueError):
                    chainproof.outputs(dict(tx, tx=text))
