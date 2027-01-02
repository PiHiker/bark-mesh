"""Synthetic Lightning API responses only. No external calls or spendable invoices."""
import json
import queue
import lnwatch
import mailwatch
from recovery import Recovery
from renewal import Renewal
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from bark import Bark
from engine import Engine
from station import command, demo_command, lightning_step, snapshot

KEY = "a1"*32
INV = "lntbs210n1"+"q"*128
MAIN = INV.replace("lntbs","lnbc")


@patch.dict(os.environ, BM_LIGHTNING="1", BM_NETWORK="signet", BM_EGRESS="tor", SIDE="a")
class LightningTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"fixture.sqlite"
        self.wallet = Bark()
        self.wallet.call = Mock(side_effect=self.rest)
        self.now = 1800000000
        self.radio = Mock()
        self.radio.ready.return_value = True
        self.open()
        self.fee = 2
        self.sent = 0
        self.history = []
        self.locked = 0
        self.selected = ["current"]
        self.coins = [dict(id="current",state=dict(type="spendable"),expiry_height=200,amount_sat=100)]
        self.state = "unknown"
        self.reply = "payment-initiated"
        self.invoice = INV
        self.options = [dict(kind="lightning",errors=[],requires_amount=False,
                             payment_hash=KEY,expires_at="2028-01-01T00:00:00+00:00")]

    def open(self):
        self.e = Engine(self.path,self.wallet,self.radio,lambda:self.now)
        self.addCleanup(self.e.db.close)

    def rest(self,path,body=None):
        if path=="wallet/ark-info":
            return dict(network=os.environ["BM_NETWORK"])
        if path=="wallet/balance":
            return dict(spendable_sat=100,pending_lightning_send_sat=self.locked)
        if path=="history":
            return self.history
        if path=="bitcoin/tip":
            return dict(tip_height=100)
        if path=="wallet/vtxos":
            return self.coins
        if path=="wallet/parse-destination":
            return dict(amount_sat=None,options=self.options)
        if path=="fees/lightning/pay?amount_sat=21":
            return dict(fee_sat=self.fee,gross_amount_sat=21+self.fee,net_amount_sat=21,
                        vtxos_spent=self.selected)
        if path=="fees/lightning/receive?amount_sat=21":
            return dict(fee_sat=2,gross_amount_sat=21,net_amount_sat=19)
        if path=="lightning/receives/invoice":
            self.assertEqual(body,{"amount_sat":21})
            return dict(invoice=self.invoice,payment_hash=KEY)
        if path in ("lightning/receives/"+KEY,"lightning/sends/"+KEY):
            return dict(payment_hash=KEY,state=self.state,amount_sat=21,
                        preimage=None if self.state=="unknown" else "sensitive",payment_preimage="sensitive",invoice=self.invoice)
        if path=="lightning/pay":
            self.assertEqual(body,{"destination":self.invoice})
            self.sent += 1
            self.assertEqual(self.e.pending_debits(),1)
            if self.reply is None:
                raise TimeoutError()
            self.state = self.reply
            return dict(payment_hash=KEY)
        if path=="wallet/sync/mailbox":
            self.assertEqual(body,{})
            return {"checkpoint":1}
        if path=="wallet/sync":
            self.assertEqual(body,{})
            self.state = "settled"
            return
        self.fail(path)

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_receive_wakes_only_on_matching_hint(self):
        q = self.radio.current.ln_ready = queue.Queue()
        ln = self.e.lightning
        ln.invoice(21)
        published = []
        self.e.publish = lambda: published.append(ln.checking)
        q.put(42)
        self.assertFalse(ln.tick())
        q.put(lnwatch.token(bytes.fromhex(KEY)))
        q.put(lnwatch.token(bytes.fromhex(KEY)))
        self.assertTrue(ln.tick())
        self.assertEqual(ln.activity()[0]["state"],"settled")
        self.assertEqual((ln.auto_checks,ln.auto_wakes),(1,1))
        self.assertEqual(published,[True])
        self.assertFalse(ln.checking)
        self.now += 121
        self.assertFalse(ln.tick())
        self.assertEqual(self.sent,0)

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_auto_send_checks_now_and_never_resubmits(self):
        self.radio.current.ln_ready = queue.Queue()
        ln = self.e.lightning
        ln.pay(ln.prepare(INV)["ticket"])
        self.assertTrue(ln.tick())
        self.assertFalse(ln.tick())
        self.now += 30
        self.assertTrue(ln.tick())
        self.assertEqual(self.sent,1)
        self.now += lnwatch.TTL
        self.assertFalse(ln.tick())

    def pending_send_hint(self):
        q = self.radio.current.ln_ready = queue.Queue()
        ln = self.e.lightning
        self.assertEqual(ln.pay(ln.prepare(INV)["ticket"])["state"],"pending")
        q.put(lnwatch.token(bytes.fromhex(KEY)))
        q.put(lnwatch.token(bytes.fromhex(KEY)))

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_signet_send_hint_uses_local_payment_first(self):
        self.pending_send_hint()
        self.state="paid"
        self.wallet.call.reset_mock()
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"paid")
        self.assertFalse(any(c.args[0].startswith("wallet/sync") for c in self.wallet.call.call_args_list))
        self.assertEqual(self.sent,1)

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_signet_send_mailbox_skips_full_sync(self):
        self.pending_send_hint()
        self.mailbox_event(lambda: setattr(self,"state","paid"))
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"paid")
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"),1)
        self.assertNotIn("wallet/sync",paths)
        self.assertEqual((self.sent,self.e.pending_debits()),(1,0))

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_signet_send_hint_alone_never_clears_debit(self):
        self.pending_send_hint()
        def pending(path,body=None):
            if path=="wallet/sync":
                return
            return self.rest(path,body)
        self.wallet.call.side_effect=pending
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.tick())
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"),1)
        self.assertEqual(paths.count("wallet/sync"),1)
        self.assertEqual((self.sent,self.e.pending_debits()),(1,1))

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_signet_send_mailbox_timeout_preserves_debit(self):
        self.pending_send_hint()
        def timeout():
            raise TimeoutError()
        self.mailbox_event(timeout)
        with self.assertRaises(TimeoutError):
            self.e.lightning.tick()
        self.assertFalse(self.e.lightning.tick())
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])
        self.assertEqual((self.sent,self.e.pending_debits()),(1,1))

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_auto_fallback_after_restart_and_mainnet_gate(self):
        self.radio.current.ln_ready = queue.Queue()
        ln = self.e.lightning
        ln.invoice(21)
        self.now += 119
        self.assertFalse(ln.tick())
        self.now += 1
        with patch.dict(os.environ,BM_NETWORK="mainnet"):
            self.assertFalse(ln.tick())
        with patch.dict(os.environ,BM_EGRESS="direct"):
            self.assertFalse(ln.tick())
        self.e.db.close()
        self.open()
        self.assertTrue(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_pending_wait_is_silent_and_later_transition_can_wake(self):
        from concurrent.futures import Future
        waits = lnwatch.Waits(self.radio)
        f = Future()
        f.set_result(b"\x0a\x00")
        waits.pending[4] = f
        waits.done(4,f,lnwatch.CHECK)
        self.assertEqual(waits.metrics()["completed"],0)
        q = self.radio.current.ln_ready = queue.Queue()
        ln = self.e.lightning
        ln.invoice(21)
        token = lnwatch.token(bytes.fromhex(KEY))
        with patch.object(ln,"check"):
            q.put(token)
            self.assertTrue(ln.tick())
            q.put(token)
            self.assertFalse(ln.tick())
            self.now += 6
            q.put(token)
            self.assertTrue(ln.tick())
            self.assertEqual(ln.auto_wakes,2)
            self.assertEqual(self.sent,0)

    def test_teardown_cancels_wait_without_counting_a_failure(self):
        from concurrent.futures import Future
        waits = lnwatch.Waits(self.radio)
        f = Future()
        waits.pending[4] = f
        f.add_done_callback(lambda done: waits.done(4,done,lnwatch.CHECK))
        waits.cancel()
        self.assertTrue(f.cancelled())
        self.assertEqual(waits.metrics()["active"],0)
        self.assertEqual(waits.metrics()["errors"],0)
        self.radio.write.assert_not_called()

    def test_receive_sync_and_public_report(self):
        info = command(self.e,["ln-invoice","21"])
        self.assertEqual(info["invoice"],INV)
        self.assertEqual(info["fee"],2)
        self.assertEqual(command(self.e,["ln-status"])[0]["state"],"waiting")
        self.assertEqual(command(self.e,["ln-sync"])[0]["state"],"settled")
        for secret in (INV,KEY,"sensitive"):
            self.assertNotIn(secret,json.dumps(snapshot(self.e,0)))
        with self.assertRaises(ValueError):
            command(self.e,["ln-review",INV])

    def test_older_receive_is_not_starved_by_display_limit(self):
        self.e.lightning.invoice(21)
        for i in range(12):
            self.e.db.execute("INSERT INTO lightning VALUES (?,'receive',21,'waiting',?)",
                              (str(i),self.now))
        def lookup(key,role,sats):
            return "settled" if key==KEY else "waiting"
        self.e.lightning.status = Mock(side_effect=lookup)
        self.e.lightning.check()
        self.assertEqual(self.e.lightning.status.call_count,12)
        self.now += 1
        self.assertEqual(self.e.lightning.check()[0]["state"],"settled")

    def test_revocation_and_unknown_phases_keep_spending_blocked(self):
        ticket = self.e.lightning.prepare(INV)["ticket"]
        self.e.lightning.pay(ticket)
        for phase in ("revocable-htlcs","revocation-stuck","future"):
            self.state = phase
            expected = "uncertain" if phase=="future" else phase
            self.assertEqual(self.e.lightning.check()[0]["state"],expected)
            self.assertEqual(self.e.pending_debits(),1)

    def test_status_checks_wallet_network_once(self):
        self.wallet.call.reset_mock()
        self.e.lightning.check()
        self.wallet.call.assert_called_once_with("wallet/ark-info")

    @patch.dict(os.environ, BM_LIGHTNING_AUTO="1")
    def test_incomplete_payment_journal_rolls_back_before_submission(self):
        import sqlite3
        for table in ("lightning_attempt", "lightning_watch"):
            with self.subTest(table=table):
                self.e.db.execute(f"""CREATE TEMP TRIGGER interrupt BEFORE INSERT ON {table}
                    BEGIN SELECT RAISE(ABORT, 'interrupted write'); END""")
                ticket = self.e.lightning.prepare(INV)["ticket"]
                with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted write"):
                    self.e.lightning.pay(ticket)
                self.assertEqual(self.sent, 0)
                self.e.db.close()
                self.open()
                self.assertFalse(self.e.external_pending())
                for name in ("lightning", "lightning_attempt", "lightning_watch"):
                    self.assertIsNone(self.e.db.execute(f"SELECT 1 FROM {name}").fetchone())

    @patch.dict(os.environ, BM_LIGHTNING_AUTO="1")
    def test_interrupted_after_commit_preserves_recovery_evidence(self):
        ticket = self.e.lightning.prepare(INV)["ticket"]
        self.e.publish = Mock(side_effect=SystemExit)
        with self.assertRaises(SystemExit):
            self.e.lightning.pay(ticket)
        self.assertEqual(self.sent, 0)
        self.e.db.close()
        self.open()
        row = self.e.db.execute("""SELECT state,chain,observed FROM lightning
            JOIN lightning_attempt USING(hash) JOIN lightning_watch USING(hash)""").fetchone()
        self.assertEqual(tuple(row), ("uncertain", "signet", 0))
        self.assertTrue(self.e.external_pending())

    def test_renewal_review_stops_before_lightning_quote(self):
        self.e.renewal = Renewal(self.e)
        self.e.renewal.store("review", {}, {"tip": 100})
        with self.assertRaisesRegex(ValueError, "active renewal"):
            self.e.lightning.prepare(INV)
        self.assertEqual(self.e.renewal.report()["state"], "review")
        self.assertIsNone(self.e.lightning.review)
        self.assertFalse(any(c.args[0].startswith("fees/") for c in self.wallet.call.call_args_list))
        self.assertEqual(self.sent, 0)

    def test_lightning_accepts_bark_selection_despite_ark_expiry(self):
        # Reproduce a mixed wallet. Bark quotes the old outputs first.
        self.fee = 20
        self.coins[0]["amount_sat"] = 300
        self.selected = [f"old-{i}" for i in range(24)]
        self.coins.extend(dict(self.coins[0], id=k, amount_sat=2, expiry_height=99)
                          for k in self.selected)
        self.e.renewal = Renewal(self.e)
        self.e.renewal.store("renewed", {}, {"tip":100})
        review = self.e.lightning.prepare(INV)
        self.assertEqual(review["fee"], 20)
        self.assertNotIn("old-", json.dumps(review))
        self.assertEqual(self.e.lightning.pay(review["ticket"])["state"], "pending")
        self.assertEqual(self.sent, 1)
        paths = [call.args[0] for call in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/vtxos"), 2)
        self.assertNotIn("bitcoin/tip", paths)

    def test_quote_rechecked_at_confirmation_before_debit(self):
        self.invoice = MAIN
        os.environ["BM_NETWORK"] = "mainnet"
        review = self.e.lightning.prepare(MAIN)
        self.coins[0]["state"] = {"type":"locked"}
        with self.assertRaisesRegex(ValueError, "selected Lightning inputs"):
            self.e.lightning.pay(review["ticket"], confirmed=True)
        self.assertEqual(self.sent, 0)
        self.assertEqual(self.e.pending_debits(), 0)
        self.assertIsNone(self.e.lightning.review)
        self.assertIsNone(self.e.db.execute("SELECT 1 FROM lightning_attempt").fetchone())

    def test_quoted_inputs_do_not_increase_available_balance(self):
        self.coins[0]["expiry_height"] = 99
        with patch.object(self.wallet, "balance", return_value=22):
            with self.assertRaisesRegex(ValueError, "available balance"):
                self.e.lightning.prepare(INV)
        self.assertEqual(self.sent, 0)
        self.assertIsNone(self.e.lightning.review)

    def test_no_approval_for_unusable_lightning_inputs(self):
        for selected in (None, [], "current", [None], [[]], ["missing"], ["current"]*2):
            self.selected = selected
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                self.e.lightning.prepare(INV)
        self.selected = ["current"]
        coin = self.coins[0]
        for change in (dict(amount_sat=22), dict(state={"type":"locked"})):
            self.coins = [dict(coin, **change)]
            with self.assertRaises(ValueError):
                self.e.lightning.prepare(INV)
        self.assertIsNone(self.e.lightning.review)
        self.assertEqual(self.sent, 0)

    def test_pay_once_and_reconcile(self):
        review = command(self.e,["ln-review",INV])
        self.assertEqual((review["sats"],review["fee"]),(21,2))
        self.assertEqual(command(self.e,["ln-pay",review["ticket"]])["state"],"pending")
        with self.assertRaises(ValueError):
            command(self.e,["ln-pay",review["ticket"]])
        with self.assertRaises(ValueError):
            self.e.available()
        self.state = "paid"
        self.assertEqual(command(self.e,["ln-status"])[0]["state"],"paid")
        self.assertEqual(self.e.pending_debits(),0)
        with self.assertRaises(ValueError):
            command(self.e,["ln-review",INV])
        self.assertEqual(self.sent,1)

    def test_only_a_new_recovered_failure_releases_spending(self):
        move = dict(id=5,subsystem=dict(name="bark.lightning_send",kind="send"),
                    status="failed",metadata=dict(payment_hash=KEY,htlc_vtxos=["locked"]),
                    intended_balance_sat=-21,effective_balance_sat=0,exited_vtxos=[],
                    output_vtxos=["returned"])
        self.history = [move]
        ln = self.e.lightning
        ln.pay(ln.prepare(INV)["ticket"])
        self.state = "unknown"
        self.coins = [dict(id="returned",state=dict(type="spendable"),expiry_height=50,amount_sat=23)]
        for change in ({},{"id":6,"exited_vtxos":["locked"]},{"id":6,"status":"pending"},
                       {"id":6,"output_vtxos":["missing"]},{"id":6,"effective_balance_sat":-1},
                       {"id":6,"intended_balance_sat":-30},{"id":6,"metadata":{"payment_hash":"other"}}):
            self.history = [dict(move,**change)]
            self.assertEqual(ln.check()[0]["state"],"uncertain")
            self.assertEqual(self.e.pending_debits(),1)
        self.history = [dict(move,id=6)]
        self.locked = 23
        self.assertEqual(ln.check()[0]["state"],"uncertain")
        self.locked = 0
        self.e.db.close()
        self.open()
        self.assertEqual(self.e.lightning.check()[0]["state"],"failed")
        self.assertEqual(self.e.pending_debits(),0)
        with self.assertRaises(ValueError):
            self.e.lightning.prepare(INV)
        self.assertEqual(self.sent,1)

    def test_lost_reply_survives_restart_and_unknown(self):
        ticket = self.e.lightning.prepare(INV)["ticket"]
        self.reply = None
        self.assertEqual(self.e.lightning.pay(ticket)["state"],"uncertain")
        self.e.db.close()
        self.open()
        self.assertEqual(self.e.lightning.check()[0]["state"],"uncertain")
        with self.assertRaises(ValueError):
            self.e.lightning.prepare(INV)
        self.assertTrue(self.e.external_pending())
        self.state = "paid"
        self.e.lightning.check()
        self.assertFalse(self.e.external_pending())
        self.assertEqual(self.sent,1)

    def test_fee_change_expiry_and_bad_inputs(self):
        for value in (MAIN,"pay@example.com","lno1"+"q"*140,INV.replace("210","211"),
                      INV.replace("210n",""),INV.upper()[:-1]+"q",INV+"q"*1500):
            with self.assertRaises(ValueError):
                self.e.lightning.prepare(value)
        for change in ("fee","deadline","hash","offline"):
            self.options[0]["payment_hash"] = KEY
            ticket = self.e.lightning.prepare(INV)["ticket"]
            if change=="fee": self.fee += 1
            if change=="deadline": self.now += 300
            if change=="hash": self.options[0]["payment_hash"]="ab"*32
            if change=="offline": self.radio.ready.return_value=False
            with self.assertRaises(ValueError):
                self.e.lightning.pay(ticket)
        self.assertEqual(self.sent,0)

    def test_disabled_direct_and_relay_only(self):
        for env in (dict(BM_LIGHTNING="0"),dict(BM_EGRESS="direct")):
            with patch.dict(os.environ,**env),self.assertRaises(ValueError):
                command(self.e,["ln-invoice","21"])
        self.e.relay_only=True
        with self.assertRaises(ValueError):
            command(self.e,["ln-review",INV])
        self.wallet.call.assert_not_called()

    def mainnet_watch(self):
        os.environ.update(BM_NETWORK="mainnet", BM_LIGHTNING_AUTO="receive", LINK_MODE="hybrid")
        self.invoice = MAIN
        self.wallet.pending_round = 0
        self.radio.current.ln_ready = queue.Queue()
        self.hint = lnwatch.token(bytes.fromhex(KEY))
        return dict(action="ln-invoice-watch", network="mainnet", value=21,
                    nonce="b"*32, confirm="WATCH MAINNET")

    def test_receive_needs_explicit_single_use_permission(self):
        req = self.mainnet_watch()
        for flag in (None, "MAINNET"):
            with self.assertRaises(ValueError):
                demo_command(self.e,dict(req,confirm=flag))
        self.wallet.call.assert_not_called()
        demo_command(self.e,dict(req,action="ln-invoice",confirm=None))
        self.radio.current.ln_ready.put(self.hint)
        self.now += 200
        self.assertFalse(self.e.lightning.tick())
        self.assertFalse(lnwatch.requested(lnwatch.START))
        self.assertEqual(self.state,"unknown")

    def test_mainnet_wake_verifies_one_receipt(self):
        req = self.mainnet_watch()
        def observe(path,body=None):
            self.assertEqual(lnwatch.requested(lnwatch.START),path=="lightning/receives/invoice")
            self.assertFalse(lnwatch.requested(lnwatch.CHECK))
            return self.rest(path,body)
        self.wallet.call.side_effect = observe
        info = demo_command(self.e,req)
        self.assertEqual(info["watch_until"],self.now+900)
        with self.assertRaises(ValueError):
            demo_command(self.e,req)
        with self.assertRaises(ValueError):
            self.e.lightning.invoice(21,watch=True)
        self.assertTrue(snapshot(self.e,0)["lightning_auto"]["armed"])
        self.now += 125
        q = self.radio.current.ln_ready
        q.put(0)
        self.assertFalse(self.e.lightning.tick())
        self.assertEqual(self.state,"unknown")
        q.put(self.hint)
        q.put(self.hint)
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        status = snapshot(self.e,0)
        self.assertFalse(status["lightning_auto"]["armed"])
        self.assertIsNotNone(status["lightning_auto"]["last_receive_ms"])
        self.assertEqual(status["lightning_auto"]["last_receive_path"],"wallet")
        self.assertEqual(sum(c.args[0]=="wallet/sync/mailbox" for c in self.wallet.call.call_args_list),1)
        self.assertEqual(sum(c.args[0]=="wallet/sync" for c in self.wallet.call.call_args_list),1)
        self.assertEqual(self.sent,0)
        for secret in (MAIN, KEY, "sensitive"):
            self.assertNotIn(secret,json.dumps(status))

    def mailbox_event(self, effect):
        def receive(path, body=None):
            if path=="wallet/sync/mailbox":
                effect()
                return {"checkpoint":2}
            return self.rest(path,body)
        self.wallet.call.side_effect = receive
        self.wallet.call.reset_mock()

    def paired_alerts(self, ready=True):
        demo_command(self.e,self.mainnet_watch())
        recovery = Recovery(self.e)
        watch = self.radio.current.mailwatch = mailwatch.Receiver()
        watch.persistent = True
        watch.request()
        self.assertEqual(watch.take(),"open")
        watch.wrap(b"read",100)
        watch.notice(watch.token,mailwatch.ACTIVE)
        if ready:
            self.assertTrue(watch.notice(watch.token,mailwatch.READY))
        self.radio.current.ln_ready.put(self.hint)
        self.mailbox_event(lambda: setattr(self,"state","settled"))
        return recovery,watch

    def test_publish_receipt_and_balance_before_unrelated_recovery(self):
        recovery,watch = self.paired_alerts(ready=False)
        self.wallet.last_balance = 79
        states = []
        self.e.publish = lambda: states.append((self.e.lightning.checking,
            self.e.lightning.activity()[0]["state"],self.wallet.last_balance))
        self.assertTrue(lightning_step(self.e,recovery))
        self.assertEqual(states,[(True,"waiting",79),(False,"settled",100)])
        self.assertFalse(self.wallet.update_report())
        self.assertFalse(lightning_step(self.e,recovery))
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/balance"),1)
        self.assertEqual(paths.count("wallet/sync/mailbox"),1)
        self.assertEqual(len(states),2)

    def test_receipt_survives_unavailable_local_balance(self):
        recovery,watch = self.paired_alerts(ready=False)
        self.wallet.last_balance = 79
        self.e.publish = Mock()
        with patch.object(self.wallet,"balance",side_effect=TimeoutError()):
            self.assertTrue(lightning_step(self.e,recovery))
        self.assertIsNone(self.wallet.last_balance)
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        self.assertEqual(self.e.publish.call_count,2)
        self.assertFalse(self.e.lightning.watching())

    def test_queued_ark_and_lightning_alerts_share_one_mailbox_read(self):
        recovery,watch = self.paired_alerts()
        self.assertTrue(self.e.lightning.tick(recovery.sync_for_lightning))
        self.assertFalse(recovery.run())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        self.assertEqual(watch.credits,0)  # A Lightning receipt is not an Ark credit.
        self.assertEqual(watch.status(),"idle")
        self.assertEqual(recovery.next_watch,self.now+5)
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"),1)
        self.assertNotIn("wallet/sync",paths)

    def test_ark_credit_does_not_confirm_a_lightning_invoice(self):
        recovery,watch = self.paired_alerts()
        self.wallet.credit_snapshot = Mock(side_effect=[set(),{1}])
        def waiting(path,body=None):
            if path=="wallet/sync":
                return
            return self.rest(path,body)
        self.wallet.call.side_effect=waiting
        self.assertTrue(self.e.lightning.tick(recovery.sync_for_lightning))
        self.assertFalse(recovery.run())
        self.assertEqual(watch.credits,1)
        self.assertEqual(self.e.lightning.activity()[0]["state"],"waiting")
        self.assertIsNone(self.e.lightning.last_receive_path)

    def test_mailbox_alert_arriving_during_lightning_read_gets_its_own_read(self):
        recovery,watch = self.paired_alerts(ready=False)
        def late():
            self.state="settled"
            watch.notice(watch.token,mailwatch.READY)
        self.mailbox_event(late)
        self.assertTrue(self.e.lightning.tick(recovery.sync_for_lightning))
        self.assertEqual(watch.status(),"ready")
        self.assertTrue(recovery.run())
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"),2)
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")

    @patch.dict(os.environ, BM_LIGHTNING_GRACE="1")
    def test_in_flight_notice_avoids_full_sync(self):
        self.e.publish = Mock()
        recovery,watch = self.paired_alerts(ready=False)
        reads = []
        def mailbox():
            reads.append(1)
            if len(reads)==2:
                self.state = "settled"
        def arrive(timeout):
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, .25)
            return watch.notice(watch.token, mailwatch.READY)
        self.mailbox_event(mailbox)
        with patch.object(watch,"wait_active",side_effect=arrive) as wait:
            self.assertTrue(lightning_step(self.e,recovery))
            wait.assert_called_once()
        self.assertEqual(len(reads),2)
        self.assertEqual(self.e.lightning.last_receive_path,"mailbox")
        self.assertIsNone(self.e.lightning.last_receive_stages["wallet_sync_ms"])
        self.assertFalse(recovery.run())
        self.assertEqual(self.sent,0)

    @patch.dict(os.environ, BM_LIGHTNING_GRACE="1")
    def test_grace_preserves_single_use_and_session_checks(self):
        for case in ("settled", "unrelated", "expired", "reconnected", "round", "no_alert"):
            with self.subTest(case=case):
                c = LightningTests()
                c.setUp()
                self.addCleanup(c.doCleanups)
                c.e.publish = Mock()
                recovery,watch = c.paired_alerts(ready=False)
                c.mailbox_event(lambda: None)
                def wait(timeout):
                    if case!="no_alert":
                        watch.notice(watch.token, mailwatch.READY)
                    if case=="settled":
                        c.state = "settled"
                    elif case=="expired":
                        c.now += lnwatch.TTL
                    elif case=="reconnected":
                        c.radio.current = Mock(ln_ready=queue.Queue())
                    elif case=="round":
                        c.wallet.pending_round = 1
                    return True
                with patch.object(watch,"wait_active",side_effect=wait):
                    self.assertTrue(lightning_step(c.e,recovery))
                paths = [a.args[0] for a in c.wallet.call.call_args_list]
                self.assertEqual(paths.count("wallet/sync/mailbox"),2 if case=="unrelated" else 1)
                self.assertEqual(paths.count("wallet/sync"),int(case in ("unrelated","no_alert")))
                self.assertFalse(c.e.lightning.watching())
                self.assertEqual(c.sent,0)
                stages = c.e.lightning.last_receive_stages
                if case in ("expired","reconnected","round"):
                    self.assertIsNone(stages)
                else:
                    self.assertGreaterEqual(stages["grace_ms"],0)

    def test_grace_is_opt_in_and_requires_an_eligible_watch(self):
        self.e.publish = Mock()
        recovery,watch = self.paired_alerts(ready=False)
        self.mailbox_event(lambda: None)
        with patch.dict(os.environ, BM_LIGHTNING_GRACE="0"), patch.object(watch,"wait_active") as wait:
            self.assertTrue(lightning_step(self.e,recovery))
            wait.assert_not_called()
        watch.persistent = False
        with patch.object(watch,"wait_active") as wait:
            self.assertFalse(recovery.wait_for_mailbox(.25))
            wait.assert_not_called()

    def test_second_notice_can_settle_before_wallet_sync(self):
        recovery,watch = self.paired_alerts(ready=False)
        reads = []
        def event():
            reads.append(1)
            if len(reads)==1:
                self.assertTrue(watch.notice(watch.token, mailwatch.READY))
            else:
                self.state = "settled"
        self.mailbox_event(event)
        self.e.publish = Mock()
        self.radio.current.ln_ready.put(self.hint)
        self.assertTrue(lightning_step(self.e, recovery))
        self.assertFalse(lightning_step(self.e, recovery))
        self.assertFalse(recovery.run())
        self.assertEqual(len(reads), 2)
        self.assertEqual(self.e.lightning.last_receive_path, "mailbox")
        stages = self.e.lightning.last_receive_stages
        self.assertGreaterEqual(stages["queued_mailbox_ms"], 0)
        self.assertIsNone(stages["wallet_sync_ms"])
        self.assertEqual(self.e.lightning.activity()[0]["state"], "settled")
        self.assertNotIn("wallet/sync", [c.args[0] for c in self.wallet.call.call_args_list])

    def test_unrelated_second_notice_still_needs_invoice_receipt(self):
        recovery,watch = self.paired_alerts(ready=False)
        self.e.publish = Mock()
        def waiting(path,body=None):
            if path=="wallet/sync/mailbox":
                watch.notice(watch.token, mailwatch.READY)
            if path!="wallet/sync":
                return self.rest(path,body)
        self.wallet.call.side_effect = waiting
        self.assertTrue(lightning_step(self.e, recovery))
        self.assertFalse(recovery.run())
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"), 2)
        self.assertEqual(paths.count("wallet/sync"), 1)
        self.assertGreater(paths.index("wallet/sync"),
                           max(i for i,path in enumerate(paths) if path=="wallet/sync/mailbox"))
        self.assertEqual(self.e.lightning.activity()[0]["state"], "waiting")
        self.assertIsNone(self.e.lightning.last_receive_ms)
        self.assertIsNone(self.e.lightning.last_receive_stages)

    def test_second_notice_timeout_or_session_change_stops_fallback(self):
        for failure in ("timeout","reconnect","expired","pending"):
            with self.subTest(failure=failure):
                c = LightningTests()
                c.setUp()
                self.addCleanup(c.doCleanups)
                recovery,watch = c.paired_alerts(ready=False)
                c.e.publish = Mock()
                def event():
                    if watch.notice(watch.token, mailwatch.READY):
                        return
                    if failure=="timeout":
                        raise TimeoutError()
                    if failure=="reconnect":
                        c.radio.current = Mock(ln_ready=queue.Queue())
                    elif failure=="expired":
                        c.now += lnwatch.TTL+1
                    else:
                        c.wallet.pending_round = 1
                c.mailbox_event(event)
                if failure=="timeout":
                    with self.assertRaises(TimeoutError):
                        lightning_step(c.e, recovery)
                else:
                    self.assertTrue(lightning_step(c.e, recovery))
                self.assertFalse(c.e.lightning.watching())
                paths = [call.args[0] for call in c.wallet.call.call_args_list]
                self.assertEqual(paths.count("wallet/sync/mailbox"), 2)
                self.assertNotIn("wallet/sync", paths)
                self.assertEqual(c.e.lightning.activity()[0]["state"], "waiting")

    def test_shared_mailbox_timeout_does_not_trigger_second_read(self):
        recovery,watch = self.paired_alerts()
        def timeout():
            raise TimeoutError()
        self.mailbox_event(timeout)
        with self.assertRaises(TimeoutError):
            self.e.lightning.tick(recovery.sync_for_lightning)
        self.assertFalse(self.e.lightning.watching())
        self.assertFalse(recovery.run())
        self.assertEqual(recovery.next_watch,self.now+30)
        self.assertEqual(watch.credits,0)
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"),1)
        self.assertNotIn("wallet/sync",paths)

    def test_qr_receipt_is_private_and_tied_to_exact_watched_invoice(self):
        import station
        info = demo_command(self.e,self.mainnet_watch())
        tag = info["receipt_tag"]
        self.assertRegex(tag, "^[a-f0-9]{32}$")
        self.assertNotIn(tag,(KEY,MAIN,"b"*32))
        report = self.path.parent/"report.json"
        with patch.object(station,"REPORT",report):
            self.e.lightning.update("ab"*32,"settled")
            station.export(self.e,79)
            self.assertNotIn("lightning_receipt",json.loads(report.with_name("demo.json").read_text()))
            self.mailbox_event(lambda: setattr(self,"state","settled"))
            self.radio.current.ln_ready.put(self.hint)
            self.assertTrue(self.e.lightning.tick())
            station.export(self.e,100)
            private = report.with_name("demo.json").read_text()
            receipt = json.loads(private)["lightning_receipt"]
            self.assertEqual(receipt["tag"],tag)
            self.assertEqual(receipt["path"],"mailbox")
            self.assertIsInstance(receipt["ms"],int)
            self.assertNotIn(tag,report.read_text())
            for secret in (KEY,MAIN,"sensitive"):
                self.assertNotIn(secret,private)
            self.e.db.close()
            self.open()
            station.export(self.e,100)
            self.assertNotIn(tag,report.with_name("demo.json").read_text())

    def test_verified_receive_times_each_sync_separately(self):
        recovery, watch = self.paired_alerts(ready=False)
        elapsed = 0
        def timed(path, body=None):
            nonlocal elapsed
            if path=="wallet/sync/mailbox":
                if elapsed==0:
                    self.assertTrue(watch.notice(watch.token, mailwatch.READY))
                    elapsed += 32_400_000
                else:
                    elapsed += 158_000_000
            if path=="wallet/sync":
                elapsed += 2_125_000_000
            return self.rest(path, body)
        self.wallet.call.side_effect = timed
        with patch("lightning.time.monotonic_ns", side_effect=lambda: elapsed):
            self.assertTrue(self.e.lightning.tick(recovery.sync_for_lightning,
                                                read_ready=recovery.read_ready_mailbox))
        auto = snapshot(self.e,0)["lightning_auto"]
        self.assertEqual(auto["last_receive_ms"], 2315)
        self.assertEqual(auto["last_receive_stages"],
                         dict(mailbox_ms=32, queued_mailbox_ms=158, wallet_sync_ms=2125))
        self.assertFalse(recovery.run())

    def test_new_watch_resets_previous_durations(self):
        self.e.lightning.last_receive_stages = dict(mailbox_ms=23)
        demo_command(self.e, self.mainnet_watch())
        self.assertIsNone(snapshot(self.e,0)["lightning_auto"]["last_receive_stages"])

    def test_watch_mailbox_settles_without_full_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.mailbox_event(lambda: setattr(self,"state","settled"))
        q = self.radio.current.ln_ready
        q.put(self.hint)
        q.put(self.hint)
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.tick())
        auto = snapshot(self.e,0)["lightning_auto"]
        self.assertEqual(auto["last_receive_path"],"mailbox")
        stages = auto["last_receive_stages"]
        self.assertIsNone(stages["queued_mailbox_ms"])
        self.assertIsNone(stages["wallet_sync_ms"])
        self.assertGreaterEqual(stages["mailbox_ms"], 0)
        self.assertIsNotNone(auto["last_receive_ms"])
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        paths = [c.args[0] for c in self.wallet.call.call_args_list]
        self.assertEqual(paths.count("wallet/sync/mailbox"),1)
        self.assertNotIn("wallet/sync",paths)
        self.assertEqual(self.sent,0)

    @patch.dict(os.environ,BM_LIGHTNING_AUTO="1")
    def test_signet_receive_shortcut_requires_a_matching_hint(self):
        self.radio.current.ln_ready = queue.Queue()
        self.e.lightning.invoice(21)
        self.mailbox_event(lambda: setattr(self,"state","settled"))
        self.radio.current.ln_ready.put(33)
        self.assertFalse(self.e.lightning.tick())
        self.wallet.call.assert_not_called()
        self.radio.current.ln_ready.put(lnwatch.token(bytes.fromhex(KEY)))
        self.assertTrue(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_mailbox_timeout_consumes_approval(self):
        demo_command(self.e,self.mainnet_watch())
        def timeout():
            raise TimeoutError()
        self.mailbox_event(timeout)
        for _ in range(2):
            self.radio.current.ln_ready.put(self.hint)
        with self.assertRaises(TimeoutError):
            self.e.lightning.tick()
        self.assertFalse(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.watching())
        self.assertIsNone(self.e.lightning.last_receive_path)
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_session_change_during_mailbox_blocks_full_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.mailbox_event(lambda: setattr(self.radio,"current",Mock(ln_ready=queue.Queue())))
        self.radio.current.ln_ready.put(self.hint)
        self.assertTrue(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"waiting")
        self.assertIsNone(self.e.lightning.last_receive_path)
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_expiry_during_mailbox_blocks_full_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.mailbox_event(lambda: setattr(self,"now",self.now+lnwatch.TTL))
        self.radio.current.ln_ready.put(self.hint)
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.watching())
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_round_during_mailbox_blocks_full_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.mailbox_event(lambda: setattr(self.wallet,"pending_round",1))
        self.radio.current.ln_ready.put(self.hint)
        self.assertTrue(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.watching())
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_mailbox_claim_reconciles_without_second_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.wallet.call.reset_mock()
        def receive(path,body=None):
            if path=="wallet/sync/mailbox":
                self.state = "settled"
                return {"checkpoint":1}
            return self.rest(path,body)
        self.wallet.call.side_effect = receive
        self.e.sync_mailbox()
        self.assertEqual([c.args[0] for c in self.wallet.call.call_args_list],
                         ["wallet/ark-info","wallet/sync/mailbox","lightning/receives/"+KEY])
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        self.assertFalse(self.e.lightning.watching())
        self.radio.current.ln_ready.put(self.hint)
        self.assertFalse(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.auto_checks,0)
        self.assertIsNone(self.e.lightning.last_receive_ms)
        self.assertIsNone(self.e.lightning.last_receive_stages)
        self.assertEqual(self.sent,0)

    def test_mailbox_needs_exact_local_receipt(self):
        demo_command(self.e,self.mainnet_watch())
        self.wallet.last_balance = 321
        for result in (TimeoutError(),dict(state="settled",payment_hash=KEY,amount_sat=22),
                        dict(state="settled",payment_hash="ab"*32,amount_sat=21),
                        dict(state="waiting",payment_hash=KEY,amount_sat=21)):
            self.wallet.call.side_effect = [result]
            self.e.lightning.after_mailbox()
            self.assertTrue(self.e.lightning.watching())
            self.assertEqual(self.e.lightning.activity()[0]["state"],"waiting")
        self.now += lnwatch.TTL
        self.wallet.call.reset_mock()
        self.e.lightning.after_mailbox()
        self.wallet.call.assert_not_called()

    def test_gateway_retries_only_mainnet_receive_wait_with_remaining_time(self):
        from concurrent.futures import Future
        self.mainnet_watch()
        waits = lnwatch.Waits(self.radio)
        channel = Mock()
        rpc = channel.unary_unary.return_value
        first, second = Future(), Future()
        rpc.future.side_effect = [first, second]
        payload = b"\x0a\x20"+bytes.fromhex(KEY)
        error = RuntimeError()
        error.code = Mock()
        error.code.return_value.name = "UNAVAILABLE"
        with patch("lnwatch.time.monotonic",return_value=100) as clock:
            waits.start(channel,lnwatch.START,payload+b"extra",[],b"")
            clock.return_value = 115
            first.set_exception(error)
        channel.unary_unary.assert_called_once_with(lnwatch.RECEIVE)
        rpc.future.assert_called_with(payload+b"\x10\x01",metadata=[],timeout=885,wait_for_ready=True)
        self.assertEqual(waits.metrics()["retries"],1)
        self.assertEqual(waits.metrics()["active"],1)
        second.set_exception(error)
        self.assertEqual(waits.metrics()["errors"],1)
        self.assertEqual(waits.metrics()["active"],0)
        self.assertEqual(rpc.future.call_count,2)
        self.radio.write.assert_not_called()

    def test_gateway_receive_wait_never_extends_or_revives_a_session(self):
        from concurrent.futures import Future
        self.mainnet_watch()
        for mode in ("closed","expired","denied","cancelled"):
            waits = lnwatch.Waits(self.radio)
            self.radio.ready.return_value = True
            channel = Mock()
            f = channel.unary_unary.return_value.future.return_value = Future()
            error = RuntimeError()
            error.code = Mock()
            error.code.return_value.name = "PERMISSION_DENIED" if mode=="denied" else "UNAVAILABLE"
            with patch("lnwatch.time.monotonic",return_value=0) as clock:
                waits.start(channel,lnwatch.START,b"\x0a\x20"+bytes.fromhex(KEY),[],b"")
                if mode=="cancelled":
                    waits.cancel()
                else:
                    clock.return_value = 901 if mode=="expired" else 4
                    self.radio.ready.return_value = mode!="closed"
                    f.set_exception(error)
            self.assertEqual(waits.metrics()["retries"],0)
            self.assertEqual(waits.metrics()["active"],0)
            self.assertEqual(channel.unary_unary.return_value.future.call_count,1)
        self.radio.write.assert_not_called()

    def test_late_hint_reads_settled_receipt_before_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.state = "settled"
        self.radio.current.ln_ready.put(self.hint)
        self.assertTrue(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")
        self.assertFalse(self.e.lightning.watching())
        self.assertEqual(self.e.lightning.auto_checks,0)
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_lagging_mailbox_claim_rechecks_locally(self):
        demo_command(self.e,self.mainnet_watch())
        self.wallet.call.reset_mock()
        with patch("lightning.time.monotonic",return_value=100) as clock:
            self.e.lightning.after_mailbox()
            self.assertFalse(self.e.lightning.tick())
            clock.return_value = 101
            self.assertFalse(self.e.lightning.tick())
            self.state = "settled"
            clock.return_value = 105
            self.assertTrue(self.e.lightning.tick())
            self.assertFalse(self.e.lightning.tick())
        self.assertEqual([c.args[0] for c in self.wallet.call.call_args_list],
                         ["lightning/receives/"+KEY]*3)
        self.assertEqual(self.e.lightning.activity()[0]["state"],"settled")

    def test_mainnet_hint_timeout_does_not_retry(self):
        demo_command(self.e,self.mainnet_watch())
        self.radio.current.ln_ready.put(self.hint)
        self.radio.current.ln_ready.put(self.hint)
        def fail(path,body=None):
            if path=="wallet/sync":
                raise TimeoutError
            return self.rest(path,body)
        self.wallet.call.side_effect = fail
        with self.assertRaises(TimeoutError):
            self.e.lightning.tick()
        self.assertFalse(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.checking)
        self.assertIsNone(self.e.lightning.last_receive_ms)
        self.assertIsNone(self.e.lightning.last_receive_stages)
        self.assertEqual(self.sent,0)

    def test_mainnet_hint_is_not_proof(self):
        demo_command(self.e,self.mainnet_watch())
        self.radio.current.ln_ready.put(self.hint)
        def mismatch(path,body=None):
            if path=="lightning/receives/"+KEY:
                return dict(payment_hash=KEY,state="settled",amount_sat=20)
            return self.rest(path,body)
        self.wallet.call.side_effect = mismatch
        self.assertTrue(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"uncertain")
        self.assertIsNone(self.e.lightning.last_receive_ms)
        self.assertIsNone(self.e.lightning.last_receive_stages)
        self.assertFalse(any(c.args[0].startswith("wallet/sync") for c in self.wallet.call.call_args_list))

    def test_mismatched_mailbox_receipt_never_escalates(self):
        demo_command(self.e,self.mainnet_watch())
        self.radio.current.ln_ready.put(self.hint)
        def mismatch(path,body=None):
            if path=="wallet/sync/mailbox":
                self.state="settled"
                return {"checkpoint":7}
            if path=="lightning/receives/"+KEY and self.state=="settled":
                return dict(payment_hash="ab"*32,state="settled",amount_sat=21)
            return self.rest(path,body)
        self.wallet.call.side_effect=mismatch
        self.assertTrue(self.e.lightning.tick())
        self.assertEqual(self.e.lightning.activity()[0]["state"],"uncertain")
        self.assertIsNone(self.e.lightning.last_receive_ms)
        self.assertIsNone(self.e.lightning.last_receive_stages)
        self.assertNotIn("wallet/sync",[c.args[0] for c in self.wallet.call.call_args_list])

    def test_mainnet_watch_expires_without_timer_sync(self):
        demo_command(self.e,self.mainnet_watch())
        self.now += lnwatch.TTL
        self.radio.current.ln_ready.put(self.hint)
        self.assertFalse(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.watching())
        self.assertEqual(self.state,"unknown")

    def test_mainnet_watch_stops_on_reconnect(self):
        demo_command(self.e,self.mainnet_watch())
        self.radio.current = Mock(ln_ready=queue.Queue())
        self.radio.current.ln_ready.put(self.hint)
        self.assertFalse(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.watching())
        self.assertEqual(self.state,"unknown")

    def test_mainnet_watch_does_not_survive_restart(self):
        demo_command(self.e,self.mainnet_watch())
        self.e.db.close()
        self.open()
        self.radio.current.ln_ready.put(self.hint)
        self.assertFalse(self.e.lightning.tick())
        self.assertEqual(self.state,"unknown")
        self.assertEqual(self.e.lightning.activity()[0]["state"],"waiting")

    def test_mainnet_pending_blocks_wake(self):
        demo_command(self.e,self.mainnet_watch())
        self.radio.current.ln_ready.put(self.hint)
        with patch.object(self.e,"pending_debits",return_value=1):
            self.assertFalse(self.e.lightning.tick())
        self.assertFalse(self.e.lightning.watching())
        self.assertEqual(self.state,"unknown")
        self.assertEqual(self.sent,0)

    def test_mainnet_watch_rejects_wrong_scope(self):
        self.mainnet_watch()
        for key,bad in (("BM_NETWORK","signet"),("BM_LIGHTNING_AUTO","1"),("SIDE","b"),
                        ("LINK_MODE","direct"),("BM_EGRESS","direct")):
            with patch.dict(os.environ,{key:bad}), self.assertRaises(ValueError):
                self.e.lightning.invoice(21,watch=True)
        self.wallet.pending_round = 1
        with self.assertRaises(ValueError):
            self.e.lightning.invoice(21,watch=True)
        self.assertFalse(lnwatch.issuing.is_set())

    def test_mainnet_receive_survives_restart_and_needs_manual_sync(self):
        os.environ.update(BM_NETWORK="mainnet", BM_LIGHTNING_AUTO="1")
        self.invoice = MAIN
        def submit(action, n, value=None, **extra):
            return demo_command(self.e, dict(action=action, network="mainnet",
                nonce=f"{n:032x}", value=value, **extra))

        info = submit("ln-invoice", 1, 21)
        self.assertEqual((info["invoice"], info["network"], info["fee"]), (MAIN, "mainnet", 2))
        self.assertIsNone(snapshot(self.e, 0)["lightning_auto"])
        self.assertEqual(self.e.db.execute("SELECT count(*) FROM lightning_watch").fetchone()[0], 0)
        self.e.db.close()
        self.open()
        self.assertEqual(command(self.e, ["ln-status"])[0]["state"], "waiting")
        with self.assertRaises(ValueError):
            submit("ln-sync", 2)
        with self.assertRaises(ValueError):
            command(self.e, ["ln-sync"])
        def syncs():
            return sum(c.args[0]=="wallet/sync" for c in self.wallet.call.call_args_list)
        self.assertEqual(syncs(), 0)
        self.assertEqual(submit("ln-sync", 3, confirm="MAINNET")[0]["state"], "settled")
        self.assertEqual(command(self.e, ["ln-sync", "--confirm-mainnet"])[0]["state"], "settled")
        self.assertEqual(syncs(), 1)
        self.assertEqual(self.sent, 0)
        for secret in (MAIN, KEY, "sensitive"):
            self.assertNotIn(secret, json.dumps(snapshot(self.e, 0)))

    def test_reject_signet_invoice_returned_to_mainnet_station(self):
        os.environ["BM_NETWORK"] = "mainnet"
        with self.assertRaisesRegex(ValueError, "this network"):
            command(self.e, ["ln-invoice", "21"])
        self.assertEqual(self.e.lightning.activity(), [])
        self.assertEqual(self.sent, 0)

    def test_mainnet_and_demo_limits(self):
        os.environ["BM_NETWORK"]="mainnet"
        self.invoice = MAIN
        with self.assertRaises(ValueError):
            command(self.e,["ln-sync"])
        def submit(action,value,n,**extra):
            return demo_command(self.e,dict(action=action,value=value,nonce=f"{n:032x}",network="mainnet",**extra))
        with self.assertRaises(ValueError):
            submit("ln-invoice",101,1)
        with self.assertRaises(ValueError):
            submit("ln-review",MAIN.replace("210n","1010n"),2)
        ticket = submit("ln-review",MAIN,3)["ticket"]
        with self.assertRaises(ValueError):
            command(self.e,["ln-pay",ticket])
        with self.assertRaises(ValueError):
            submit("ln-pay",ticket,4)
        self.assertEqual(self.sent,0)
        self.reply = "paid"
        self.assertEqual(submit("ln-pay",ticket,5,confirm="MAINNET")["state"],"paid")
        with self.assertRaises(ValueError):
            submit("ln-pay",ticket,5,confirm="MAINNET")
        self.assertEqual(self.sent,1)
