import json
import tempfile
import unittest
from unittest.mock import Mock

from bark import Bark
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
        return {"wallet/ark-info":{"network":"signet"}, "bitcoin/tip":{"tip_height":400},
                "wallet/vtxos":self.outputs, "history":self.history, "wallet/rounds":self.rounds}[path]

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
        ticket = self.job.preview(browser=True)["ticket"]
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
