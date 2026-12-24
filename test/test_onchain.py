import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from engine import Engine
from station import command, demo_command, snapshot

DEST = "tb1p" + "q"*58
TX = "ab"*32


@patch.dict(os.environ, BM_NETWORK="signet", BM_ONCHAIN="1", BM_EGRESS="tor")
class ChainTests(unittest.TestCase):
    def setUp(self):
        self.path = self.enterContext(tempfile.TemporaryDirectory())+"/db"
        self.w = Mock()
        self.w.balance.return_value = 1000
        self.w.call.side_effect = self.call
        self.rate = 1
        self.spendable = 1000
        self.sent = []
        self.history = []
        self.transactions = [dict(txid=TX, confirmation={"height": 1, "hash": "cd"*32})]
        self.pending = 0
        self.inputs = ["one", "two"]
        self.open()

    def open(self):
        self.e = Engine(self.path, self.w, Mock(), lambda: 100)
        self.addCleanup(self.e.db.close)

    def call(self, path, body=None):
        if path == "wallet/parse-destination":
            return dict(options=[dict(kind="onchain", errors=[], requires_amount=True)])
        if path.startswith("fees/send-onchain?"):
            return dict(fee_sat=25, gross_amount_sat=525, net_amount_sat=500, vtxos_spent=self.inputs)
        if path == "fees/onchain":
            return dict(regular_sat_per_vb=self.rate)
        if path == "history":
            return self.history
        if path == "wallet/balance":
            return dict(pending_offboard_sat=self.pending)
        if path == "wallet/sync":
            return None
        if path == "onchain/balance":
            return dict(total_sat=1000, trusted_spendable_sat=self.spendable, confirmed_sat=1000,
                        trusted_pending_sat=0, untrusted_pending_sat=0, immature_sat=0)
        if path == "onchain/transactions":
            return self.transactions
        if path == "onchain/sync":
            return None
        if path == "onchain/addresses/next":
            return dict(address=DEST)
        if path in ("wallet/send-onchain", "onchain/send"):
            self.sent.append((path, body))
            if getattr(self, "lost", False):
                raise TimeoutError()
            return dict(offboard_txid=TX, movement_id=2) if path.startswith("wallet") else dict(txid=TX)
        self.fail(path)

    def test_offboard(self):
        self.assertEqual(command(self.e, ["btc-address"])["address"], DEST)
        review = demo_command(self.e, dict(action="btc-review",nonce="a"*32,
                              value=dict(source="ark",address=DEST,sats=500)))
        self.assertEqual(review["gross"], 525)
        args = ["btc-pay",review["ticket"]]
        self.assertEqual(command(self.e,args)["state"],"submitted")
        with self.assertRaises(ValueError):
            command(self.e,args)
        self.assertEqual(self.sent,[("wallet/send-onchain",dict(destination=DEST,amount_sat=500))])
        status = command(self.e,["btc-sync"])
        self.assertEqual(status["activity"][0]["state"],"confirmed")
        for value in (TX, DEST, review["ticket"]):
            self.assertNotIn(value, str(status))

    def test_check_chain_does_not_resume_ark(self):
        self.pending = 527
        result = demo_command(self.e, dict(action="btc-scan", nonce="b"*32, value=None))
        self.assertEqual(result["pending_offboard_sat"], 527)
        self.w.call.assert_any_call("onchain/sync", {})
        with self.assertRaises(ValueError):
            demo_command(self.e, dict(action="btc-sync", nonce="c"*32, value=None))
        self.assertNotIn("wallet/sync", [c.args[0] for c in self.w.call.call_args_list])
        action = dict(action="btc-sync", nonce="d"*32, value="resume")
        demo_command(self.e, action)
        with self.assertRaises(ValueError):
            demo_command(self.e, action)
        self.assertEqual([c.args[0] for c in self.w.call.call_args_list].count("wallet/sync"), 1)
        self.assertFalse(self.sent)

    def test_idle_balance_skips_history_and_chain_sync(self):
        command(self.e, ["btc-status"])
        self.assertEqual([c.args[0] for c in self.w.call.call_args_list],
                         ["wallet/balance", "onchain/balance"])

    def test_native_fee_buffer_before_review_and_submission(self):
        c = self.e.onchain
        for self.spendable in (501, 639, None, True, 640.0):
            with self.assertRaises(ValueError):
                c.prepare("bitcoin", DEST, 500)
        self.rate = 2
        self.spendable = 780
        review = c.prepare("bitcoin", DEST, 500)
        self.assertEqual(review["fee_buffer_sat"], 280)
        self.spendable -= 1
        with self.assertRaisesRegex(ValueError, "780"):
            c.pay(review["ticket"])
        self.assertFalse(self.sent)
        self.assertEqual(c.activity(), [])
        self.assertFalse(self.e.external_pending())
        self.spendable += 1
        with self.assertRaises(ValueError):
            c.pay(review["ticket"])
        c.pay(c.prepare("bitcoin", DEST, 500)["ticket"])
        self.assertEqual(len(self.sent), 1)

    def test_rate(self):
        c = self.e.onchain
        ticket = c.prepare("bitcoin",DEST,330)["ticket"]
        self.rate += 1
        with self.assertRaises(ValueError):
            c.pay(ticket)
        self.assertFalse(self.sent)
        c.pay(c.prepare("bitcoin",DEST,330)["ticket"])
        self.assertEqual(self.sent[0][0],"onchain/send")

    @patch.dict(os.environ, SIDE="a")
    def test_live_debit_is_published_before_send(self):
        reports = []
        self.e.publish = lambda: reports.append((len(self.sent), snapshot(self.e, 1000)))
        self.w.report_due = 999
        c = self.e.onchain
        ticket = c.prepare("bitcoin", DEST, 500)["ticket"]
        c.pay(ticket)
        self.assertEqual(len(reports), 1)
        sent, report = reports[0]
        self.assertEqual((sent, report["pending_debits"]), (0, 1))
        self.assertEqual(report["onchain"], [dict(source="bitcoin", sats=500,
                                                   state="sending", updated=100)])
        self.assertEqual(self.w.report_due, 0)
        self.assertEqual(self.e.pending_debits(), 0)

    def test_publish_error_and_lost_reply_do_not_replay(self):
        self.e.publish = Mock(side_effect=OSError("display unavailable"))
        self.w.report_due = 999
        self.lost = True
        c = self.e.onchain
        ticket = c.prepare("ark", DEST, 500)["ticket"]
        self.e.now = lambda: 112 if self.sent else 100
        with self.assertRaises(RuntimeError):
            c.pay(ticket)
        self.e.publish.assert_called_once_with()
        self.assertEqual(c.activity()[0]["updated"], 112)
        self.assertEqual(c.activity()[0]["state"], "uncertain")
        self.assertEqual(self.w.report_due, 0)
        with self.assertRaises(ValueError):
            c.pay(ticket)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.e.pending_debits(), 1)

    def test_uncertain(self):
        self.lost = True
        self.pending = 527
        c = self.e.onchain
        with self.assertRaises(RuntimeError):
            c.pay(c.prepare("ark",DEST,500)["ticket"])
        self.open()
        self.assertEqual(self.e.onchain.status(sync=True)["pending_offboard_sat"],527)
        self.w.call.assert_any_call("wallet/sync", {})
        self.assertEqual(self.e.pending_debits(),1)
        with self.assertRaises(ValueError):
            self.e.available()
        self.assertEqual(len(self.sent),1)

    def movement(self, **changes):
        m = dict(id=2, subsystem=dict(name="bark.offboard", kind="send_onchain"),
                 status="successful", metadata=dict(offboard_txid=TX), received_on=[],
                 exited_vtxos=[], input_vtxos=["two","one"], intended_balance_sat=-500,
                 effective_balance_sat=-525, offchain_fee_sat=25,
                 sent_to=[dict(destination=dict(type="bitcoin", value=DEST), amount_sat=500)])
        return dict(m, **changes)

    def lose_response(self):
        self.lost = True
        c = self.e.onchain
        review = c.prepare("ark", DEST, 500)
        self.assertNotIn("digest", review)
        with self.assertRaises(RuntimeError):
            c.pay(review["ticket"])
        self.open()

    def test_resume_after_restart(self):
        self.lose_response()
        self.pending = 525
        self.history = [self.movement(status="pending", metadata={})]
        result = self.e.onchain.status()
        self.assertEqual(result["activity"][0]["state"], "pending")
        self.open()
        self.assertTrue(self.e.external_pending())
        self.pending = 0
        self.history = [self.movement(id=3)]
        self.e.onchain.status()
        self.assertTrue(self.e.external_pending())
        self.history = [self.movement()]
        result = self.e.onchain.status()
        self.assertEqual(result["activity"][0]["state"], "confirmed")
        self.assertEqual(self.e.pending_debits(), 0)
        self.assertEqual(len(self.sent), 1)
        for private in (DEST,TX,"digest","movement","input_vtxos"):
            self.assertNotIn(private, str(result))
        self.assertNotIn(DEST, str(list(self.e.db.iterdump())))

    def test_bark_success_alone_does_not_prove_mining(self):
        self.lose_response()
        self.history = [self.movement()]
        for block in (None, {}, {"height": 1}, {"height": True, "hash": "cd"*32}):
            self.transactions = [dict(txid=TX, confirmation=block)]
            self.assertEqual(self.e.onchain.status()["activity"][0]["state"], "settled")
        self.assertEqual(self.e.pending_debits(), 0)
        self.assertEqual(len(self.sent), 1)

    def test_existing_submission_must_match_movement_and_txid(self):
        self.transactions = []
        c = self.e.onchain
        c.pay(c.prepare("ark", DEST, 500)["ticket"])
        for m in (self.movement(id=3), self.movement(metadata={"offboard_txid":"33"*32})):
            self.history = [m]
            self.assertEqual(c.status()["activity"][0]["state"], "submitted")
        self.history = [self.movement()]
        self.assertEqual(c.status()["activity"][0]["state"], "settled")

    def test_failure_needs_zero_debit_and_no_broadcast(self):
        self.lose_response()
        failed = self.movement(status="failed", effective_balance_sat=0, metadata={})
        for pending, m in ((525,failed), (0,dict(failed,effective_balance_sat=-525)),
                           (0,dict(failed,metadata={"offboard_txid":TX})),
                           (0,dict(failed,metadata={"offboard_tx":"raw"}))):
            self.pending = pending
            self.history = [m]
            self.e.onchain.status()
            self.assertEqual(self.e.pending_debits(), 1)
        self.history = [failed]
        self.assertEqual(self.e.onchain.status()["activity"][0]["state"], "failed")
        self.assertEqual(self.e.pending_debits(), 0)
        self.assertEqual(len(self.sent), 1)

    def test_preexisting_and_ambiguous_history(self):
        self.history = [self.movement(id=1)]
        self.lose_response()
        for rows in ([], self.history, [self.movement(),self.movement(id=3)],
                     [self.movement(sent_to=[])], [self.movement(input_vtxos=["three"])],
                     [self.movement(status="canceled")], [self.movement(metadata={})],
                     [self.movement(offchain_fee_sat=26, effective_balance_sat=-526)],
                     [self.movement(exited_vtxos=["x"])],
                     [self.movement(subsystem=dict(name="bark.offboard",kind="offboard"))],
                     [self.movement(sent_to=[dict(destination=dict(type="bitcoin",
                                         value="tb1p"+"p"*58), amount_sat=500)])]):
            self.history = rows
            self.e.onchain.status()
            self.assertEqual(self.e.pending_debits(), 1)
        self.history = [self.movement(),self.movement()]
        with self.assertRaises(ValueError):
            self.e.onchain.status()
        self.assertTrue(self.e.external_pending())

    def test_legacy_uncertain_row_stays_locked(self):
        self.e.db.execute("DROP TABLE btc_payments")
        self.e.db.execute("""CREATE TABLE btc_payments (ticket TEXT PRIMARY KEY, source TEXT,
            sats INTEGER, state TEXT, updated INTEGER, txid TEXT)""")
        self.e.db.execute("INSERT INTO btc_payments VALUES ('old','ark',500,'sending',1,NULL)")
        self.open()
        self.history = [self.movement()]
        self.assertEqual(self.e.onchain.status()["activity"][0]["state"], "uncertain")
        self.assertEqual(self.e.pending_debits(), 1)

    def test_different_inputs_require_new_review(self):
        c = self.e.onchain
        ticket = c.prepare("ark", DEST, 500)["ticket"]
        self.inputs = ["one", "different"]
        with self.assertRaises(ValueError):
            c.pay(ticket)
        self.assertEqual(self.sent, [])

    def test_reject(self):
        for env in (dict(BM_ONCHAIN="0"),dict(BM_NETWORK="mainnet"),dict(BM_EGRESS="direct")):
            with patch.dict(os.environ,**env), self.assertRaises(ValueError):
                self.e.onchain.receive()
        for dest, sats in ((DEST,501),(DEST,329),("bc"+DEST[2:],500),(DEST+"&",500)):
            with self.assertRaises(ValueError):
                self.e.onchain.prepare("ark",dest,sats)
        self.w.call.assert_not_called()
