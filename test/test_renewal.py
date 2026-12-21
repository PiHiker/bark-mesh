import json
import tempfile
import unittest
from unittest.mock import Mock, patch

from bark import Bark, BarkError
from engine import Engine
from renewal import Renewal, proof
from station import command


class RenewalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = folder.name + "/test.db"
        self.round = dict(id=3, participation={"inputs":["old"]},
                          state="delegated-pending", status={"status":"pending"})
        self.rounds, self.history, self.submissions = [], [], []
        self.outputs = [self.coin("old", 450)]
        self.tip = 400
        self.lost = False
        self.time = 100
        self.open()

    @staticmethod
    def coin(ident, height):
        return dict(id=ident, amount_sat=500, expiry_height=height, state={"type":"spendable"})

    def open(self):
        wallet = Bark()
        wallet.call = Mock(side_effect=self.rest)
        self.e = Engine(self.file, wallet, Mock(), lambda: self.time)
        self.addCleanup(self.e.db.close)
        self.e.renewal = self.job = Renewal(self.e)

    def rest(self, path, body=None):
        if path == "wallet/refresh/delegated/vtxos":
            self.submissions.append(body)
            self.rounds = [self.round]
            if self.lost:
                raise TimeoutError()
            return self.round
        return {"wallet/ark-info":{"network":"signet"}, "bitcoin/tip":{"tip_height":self.tip},
                "wallet/vtxos":self.outputs, "history":self.history, "wallet/rounds":self.rounds}[path]

    def test_terminal_peer_debit_allows_delegated_renewal_after_restart(self):
        from test_recovery import ADDR, REF, movement
        self.e.add(REF, "send", "pay", 17, self.time+60, ADDR, "submitted")
        self.e.change(REF, "submitted", movement=42)
        self.time += 86400
        self.e.db.close()
        self.open()
        with self.assertRaisesRegex(ValueError, "Finish open payments"):
            self.job.start()
        self.history = [movement(status="failed")]
        with patch.object(self.e.wallet, "call", return_value=self.history):
            self.e.check_history()
        self.assertEqual(self.e.get(REF)["state"], "failed")
        self.job.start()
        self.assertEqual(self.submissions, [{"vtxos":["old"]}])

    def test_slow_failed_check_waits_five_minutes_from_completion(self):
        self.job.start()
        self.time += 300
        def slow():
            self.time += 375
            raise TimeoutError()
        self.job.poll = Mock(side_effect=slow)
        with self.assertRaises(TimeoutError):
            self.job.tick()
        self.time += 299
        self.assertFalse(self.job.tick())
        self.time += 1
        with self.assertRaises(TimeoutError):
            self.job.tick()

    def test_dropped_reply_restart_and_verification(self):
        self.lost = True
        self.assertEqual(command(self.e, ["refresh-info"])["expiry"], 450)
        self.assertEqual(command(self.e, ["refresh", "--delegate-all"])["state"], "review")
        self.e.db.close()
        self.open()
        with self.assertRaises(ValueError):
            self.job.start()
        self.assertFalse(self.job.tick())
        self.time += 301
        self.assertTrue(self.job.tick())
        self.assertEqual(self.job.report()["state"], "pending")
        self.round["status"]["status"] = "confirmed"
        self.assertNotEqual(self.job.poll()["state"], "renewed")
        self.rounds = []
        self.outputs = [self.coin("new", 700)]
        self.assertEqual(self.job.poll()["state"], "review")
        self.history = [dict(status="successful", subsystem={"name":"bark.round","kind":"refresh"},
                             input_vtxos=["old"], output_vtxos=["new"])]
        result = command(self.e, ["refresh-status"])
        self.assertEqual((result["state"],result["new_expiry"]), ("renewed",700))
        self.assertNotIn('"old"', json.dumps(result))
        self.assertEqual(self.submissions, [{"vtxos":["old"]}])
        self.time += 901
        self.assertFalse(self.job.tick())

    def test_expiry_is_rechecked_at_approval_and_after_time_offline(self):
        ticket = self.job.preview(browser=True)["ticket"]
        self.tip = 450
        with self.assertRaisesRegex(ValueError, "unexpired"):
            self.job.start(ticket)
        expired = self.job.preview(browser=True)
        self.assertEqual(expired["state"], "expired")
        self.assertNotIn("ticket", expired)
        self.assertFalse(self.submissions)
        self.outputs = [self.coin("old", 500)]
        self.job.start()
        self.tip = 700
        self.outputs = [self.coin("new", 700)]
        self.history = [dict(status="successful", subsystem={"name":"bark.round","kind":"refresh"},
                             input_vtxos=["old"], output_vtxos=["new"])]
        result = self.job.poll()
        self.assertEqual((result["state"], result["tip"]), ("review", 700))
        self.assertNotIn("new_expiry", result)
        self.assertTrue(self.job.active())
        with self.assertRaisesRegex(ValueError, "unresolved"):
            self.job.poll(abandon=True)
        self.rounds = []
        self.assertEqual(self.job.poll()["state"], "expired")
        self.assertFalse(self.job.active())
        self.e.db.close()
        self.open()
        self.assertEqual(self.job.report()["replacement_expiry"], 700)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.e.check_spending()
        with self.assertRaisesRegex(ValueError, "unexpired"):
            self.job.start()
        self.tip = 699
        with self.assertRaisesRegex(ValueError, "backwards"):
            self.e.check_spending()
        self.tip = 710
        self.outputs = [self.coin("fresh",900)]
        self.e.check_spending()
        self.assertEqual(self.job.preview()["state"], "ready")
        self.assertEqual(len(self.submissions), 1)
        self.round["participation"]["inputs"] = ["fresh"]
        self.assertEqual(self.job.start()["state"], "pending")

    def test_mixed_expiry_does_not_authorize_a_partial_or_repeat_renewal(self):
        self.outputs.append(self.coin("fresh", 800))
        self.tip = 450
        info = self.job.preview(browser=True)
        self.assertEqual((info["state"], info["count"]), ("expired", 2))
        self.assertNotIn("ticket", info)
        with self.assertRaisesRegex(ValueError, "maintenance connection"):
            self.job.start()
        self.assertFalse(self.submissions)
        self.job.store("expired", {}, dict(tip=450, replacement_expiry=450))
        with self.assertRaisesRegex(ValueError, "maintenance connection"):
            self.e.check_spending()
        self.outputs = [self.coin("fresh", 800)]
        self.e.check_spending()
        self.assertEqual(self.job.preview()["state"], "ready")

    def test_large_funding_error_survives_restart_and_never_resubmits(self):
        self.job.start()
        def too_big(path, body=None):
            if path == "wallet/rounds":
                self.e.radio.tx_limit_hit = object()
                raise TimeoutError()
            return self.rest(path, body)
        self.e.wallet.call.side_effect = too_big
        self.assertEqual(self.job.poll()["reason"], "transaction-too-large")
        with self.assertRaisesRegex(ValueError, "too large"):
            self.job.poll(abandon=True)
        self.e.db.close()
        self.open()
        self.assertEqual(self.job.report()["reason"], "transaction-too-large")
        self.time += 601
        self.assertFalse(self.job.tick())
        self.assertEqual(self.job.report()["reason"], "transaction-too-large")
        with self.assertRaisesRegex(ValueError, "active renewal"):
            self.e.check_spending()
        self.assertEqual(self.job.poll()["state"], "pending")
        self.assertNotIn("reason", self.job.report())
        self.assertEqual(len(self.submissions),1)

    def test_oversize_between_polls_is_reported_once_for_current_renewal(self):
        self.e.radio.tx_limit_hit = 1.0
        self.job.start()
        self.assertEqual(self.job.poll()["state"], "pending")
        self.e.radio.tx_limit_hit = 2.0
        result = self.job.poll()
        self.assertEqual((result["state"],result["reason"]), ("review","transaction-too-large"))
        with self.assertRaisesRegex(ValueError, "active renewal"):
            self.e.check_spending()
        self.assertEqual(self.job.poll()["state"], "pending")
        self.assertNotIn("reason", self.job.report())
        self.assertEqual(len(self.submissions), 1)

    def test_regressing_tip_cannot_release_renewal_guard(self):
        self.job.start()
        self.rounds = []
        self.outputs = [self.coin("new",700)]
        self.history = [dict(status="successful", subsystem={"name":"bark.round","kind":"refresh"},
                             input_vtxos=["old"], output_vtxos=["new"])]
        self.tip = 390
        self.assertEqual(self.job.poll()["reason"], "tip-regressed")
        with self.assertRaisesRegex(ValueError, "backwards"):
            self.job.poll(abandon=True)
        with self.assertRaisesRegex(ValueError, "active renewal"):
            self.e.check_spending()
        self.tip = 420
        self.assertEqual(self.job.poll()["state"], "renewed")
        self.assertNotIn("reason", self.job.report())

    def test_unrelated_or_ambiguous_history_never_verifies(self):
        move = dict(status="successful", subsystem={"name":"bark.round","kind":"refresh"},
                    input_vtxos=["a"], output_vtxos=["b"])
        old = {"a":(500,600)}
        new = {"b":(600,550)}
        for bad in ([dict(move,status="pending")], [dict(move,input_vtxos=["a","c"])],
                    [move,move], [dict(move,subsystem={"name":"bark.arkoor","kind":"send"})]):
            self.assertIsNone(proof(old,new,bad))
        for bad in (old | new, {}, {"b":(500,550)}, {"b":(400,550)}):
            self.assertIsNone(proof(old,bad,[move]))
        self.assertIsNone(proof(old|{"other":(450,50)},new,[move]))

    def test_browser_review_cannot_change_scope(self):
        review = self.job.preview(browser=True)
        self.assertEqual(review["expires"], self.time+300)
        self.assertNotIn("ticket", self.job.report())
        ticket = review["ticket"]
        self.outputs.append(self.coin("extra", 600))
        with self.assertRaises(ValueError):
            self.job.start(ticket)
        ticket = self.job.preview(browser=True)["ticket"]
        self.time += 301
        with self.assertRaises(ValueError):
            self.job.start(ticket)
        self.assertFalse(self.submissions)
        self.assertEqual(self.job.start(self.job.preview(browser=True)["ticket"])["state"], "pending")
        self.assertEqual(self.submissions, [{"vtxos":["extra","old"]}])

    def test_explicit_consent_and_pending_operation(self):
        with self.assertRaises(ValueError):
            command(self.e, ["refresh"])
        self.history.append({"status":"pending"})
        with self.assertRaises(ValueError):
            self.job.start()
        self.history.clear()
        self.outputs.clear()
        with self.assertRaises(ValueError):
            self.job.start()
        self.assertFalse(self.submissions)

    def test_rejected_request_and_uncertain_server_error_are_distinct(self):
        def respond(path, body=None):
            if body is not None:
                raise BarkError("Barkd rejected or lost request", code)
            return self.rest(path)
        self.e.wallet.call.side_effect = respond
        code = 400
        self.assertEqual(self.job.start()["state"], "rejected")
        self.assertFalse(self.job.active())
        code = 500
        self.assertEqual(self.job.start()["state"], "review")
        self.assertTrue(self.job.active())

    def test_failed_round_can_be_cleared_only_by_operator(self):
        self.job.start()
        self.round.update(state="failed", status={"status":"failed"})
        self.assertEqual(self.job.poll()["state"], "review")
        self.e.db.close()
        self.open()
        self.assertEqual(command(self.e, ["refresh","--abandon"])["state"], "abandoned")
        self.assertFalse(self.job.active())
        self.assertEqual(len(self.submissions), 1)
        self.time += 901
        self.assertFalse(self.job.tick())
        self.assertEqual(self.job.preview()["state"], "ready")
        self.assertEqual(len(self.submissions), 1)

    def test_pending_and_uncertain_renewal_block_spends_after_restart(self):
        self.time = 1800000000
        self.job.start()
        self.e.db.close()
        self.open()
        self.e.add("a"*32, "request", "pay", 1, self.time+60, "mock", "review")
        for state in ("pending", "review"):
            self.assertEqual(self.job.report()["state"], state)
            for kind in ("send", "gift"):
                with self.assertRaisesRegex(ValueError, "active renewal"):
                    self.e.start(kind, 1)
            with self.assertRaisesRegex(ValueError, "active renewal"):
                self.e.action("approve", "a"*32)
            with self.assertRaisesRegex(ValueError, "active renewal"):
                self.e.pay(self.e.get("a"*32), "mock")
            self.e.chat("Still connected")
            self.rounds = []
            self.job.poll()
        self.job.poll(abandon=True)
        self.assertFalse(self.job.active())

    def test_clearing_review_rechecks_the_wallet_and_fails_closed(self):
        self.lost = True
        self.job.start()
        for rounds, outputs, history in (
                ([self.round], self.outputs, []),
                ([dict(self.round,state="failed",status={"status":"sync-error"})],self.outputs,[]),
                ([], [], []),
                ([], [self.coin("old", 451)], []),
                ([], [dict(self.coin("old", 450), amount_sat=499)], []),
                ([], self.outputs, [{"status":"pending"}]),
                ([], self.outputs, [{"status":"successful","input_vtxos":["old"]}])):
            self.rounds, self.outputs, self.history = rounds, outputs, history
            with self.assertRaises(ValueError):
                command(self.e, ["refresh","--abandon"])
            self.assertTrue(self.job.active())
        self.history = []
        self.assertEqual(command(self.e, ["refresh","--abandon"])["state"], "abandoned")
        self.assertEqual(len(self.submissions), 1)

    def test_completed_renewal_wins_over_a_late_clear_request(self):
        self.lost = True
        self.job.start()
        self.rounds = []
        self.outputs = [self.coin("new", 600)]
        self.history = [dict(status="successful", subsystem=dict(name="bark.round",kind="refresh"),
                             input_vtxos=["old"], output_vtxos=["new"])]
        self.assertEqual(command(self.e, ["refresh","--abandon"])["state"], "renewed")
        self.assertEqual(len(self.submissions), 1)

    def test_clear_explains_current_state_and_connectivity(self):
        with self.assertRaisesRegex(ValueError, "No active renewal"):
            self.job.poll(abandon=True)
        self.job.start()
        with self.assertRaisesRegex(ValueError, "Only a renewal in review"):
            self.job.poll(abandon=True)
        self.rounds = []
        self.job.poll()
        self.e.radio.ready.return_value = False
        with self.assertRaisesRegex(ValueError, "Reconnect the radio"):
            self.job.poll(abandon=True)
        self.assertEqual(self.job.report()["state"], "review")

    def test_incomplete_history_never_releases_the_spending_guard(self):
        self.lost = True
        self.job.start()
        self.rounds = []
        for history in (None, {}, [None], [{"status":"successful"}],
                        [{"status":"successful","input_vtxos":"old"}],
                        [{"status":"successful","input_vtxos":[None]}],
                        [dict(status="successful", subsystem=dict(name="bark.round",kind="refresh"),
                              input_vtxos=["old"])]):
            self.history = history
            with self.assertRaisesRegex(ValueError,"incomplete movement history"):
                self.job.poll(abandon=True)
            self.assertTrue(self.job.active())
        self.history = [{"status":"unexpected","input_vtxos":[]}]
        with self.assertRaisesRegex(ValueError,"Unable to verify"):
            self.job.poll(abandon=True)
        self.assertEqual(len(self.submissions), 1)
