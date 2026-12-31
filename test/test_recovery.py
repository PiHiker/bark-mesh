"""Offline recovery tests. Use a real journal and a simulated Barkd REST boundary."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from bark import Bark
from engine import Engine
from protocol import frame
from recovery import Recovery
from station import command, demo_command, snapshot


ADDR = "tark1" + "q"*126
REF = "ab"*16


def movement(**fields):
    item = dict(id=42, status="pending", subsystem={"name":"bark.arkoor", "kind":"send"},
                sent_to=[{"destination":{"type":"ark", "value":ADDR}, "amount_sat":17}],
                received_on=[])
    item.update(fields)
    return item


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.db"
        self.now = 1800000000
        self.radio = Mock()
        self.radio.ready.return_value = True
        self.wallet = Bark()
        self.wallet.call = Mock(side_effect=self.rest)
        self.wallet.prepare_send = Mock(side_effect=AssertionError("Unexpected spend"))
        self.history = [movement()]
        self.sync = Mock()
        self.reopen()
        self.e.add(REF, "send", "pay", 17, self.now+900, ADDR, "uncertain")
        self.e.db.execute("INSERT INTO peer_preflight VALUES (?)", (REF,))
        self.now += 60

    def reopen(self):
        if hasattr(self, "e"):
            self.e.db.close()
        self.e = Engine(self.path, self.wallet, self.radio, lambda: self.now)
        self.addCleanup(self.e.db.close)
        self.recovery = Recovery(self.e)

    def rest(self, path, body=None):
        if path == "wallet/ark-info":
            return {"network":"signet"}
        if path.split("?")[0] == "history":
            return self.history
        if path.startswith("wallet/sync") and body == {}:
            self.sync(path)
            return {"checkpoint":1} if path.endswith("mailbox") else None
        self.fail("Unexpected request")

    def tearDown(self):
        self.wallet.prepare_send.assert_not_called()

    @patch.dict(os.environ, {"SIDE":"b"})
    def test_wallet_free_gateway_reports_relay_and_rejects_wallet_actions(self):
        self.e.relay_only = True
        self.wallet.call.reset_mock()
        report = command(self.e,["status"])
        self.assertTrue(report["relay_only"])
        self.assertIsNone(report["balance"])
        with self.assertRaisesRegex(ValueError,"gateway has no wallet"):
            command(self.e,["sync"])
        with self.assertRaisesRegex(ValueError,"gateway has no wallet"):
            demo_command(self.e,{"network":"signet","action":"receive-address",
                                 "value":None,"nonce":"a"*32})
        self.wallet.call.assert_not_called()

    @patch.dict(os.environ, {"SIDE":"a"})
    def test_crash_resume_lost_response_and_late_duplicate(self):
        self.e.change(REF, "sending")
        self.reopen()
        self.now += 60
        published = []
        def publish():
            published.append(snapshot(self.e, None)["payments"][0]["state"])
        self.recovery.publish = publish

        def finish(_):
            self.assertEqual(self.e.get(REF)["movement"], 42)
            self.history[0]["status"] = "successful"
            raise TimeoutError

        self.sync.side_effect = finish
        with self.assertRaises(TimeoutError):
            self.recovery.run()
        self.assertEqual(published, ["recovering", "sent"])
        self.reopen()
        self.e.receive(frame("A", REF, 17, self.e.get(REF)["expires"], ADDR))
        self.assertFalse(self.recovery.run())
        self.assertEqual(self.e.get(REF)["state"], "sent")
        self.sync.assert_called_once_with("wallet/sync")
        self.radio.send.assert_called_once()

    def test_legacy_unbound_payment_cannot_claim_history(self):
        self.e.db.execute("DROP TABLE peer_preflight")
        self.reopen()
        # The previous station uses positional inserts, including on rollback.
        self.e.db.execute("INSERT INTO payments VALUES (?,?,?,?,?,?,?,NULL,?)",
                         ("b"*32, "gift", "receive", 2, self.now+60, "", "available", self.now))
        for status in ("pending", "successful"):
            self.history = [movement(status=status)]
            self.now += 60
            self.assertFalse(self.recovery.run())
            self.assertIsNone(self.e.get(REF)["movement"])
        self.sync.assert_not_called()
        self.radio.send.assert_not_called()

    def test_wallet_preflight_rejects_existing_or_malformed_history(self):
        for history in ([movement(status="successful")], [movement()], {}, None):
            self.history = history
            with self.assertRaisesRegex(ValueError, "unused"):
                self.wallet.require_unused(ADDR)
        self.history = []
        self.wallet.require_unused(ADDR)

    def test_conflicts_and_missing_evidence_block_recovery(self):
        p = movement()
        for entries in ([], [movement(status="failed")], [movement(status="unknown")],
                        [p, movement(id=43)], [p, movement(id=43, status="failed")],
                        [p, movement(id=43, sent_to=[])], [movement(id=0)], [movement(id=True)],
                        [movement(subsystem={})], [movement(sent_to=p["sent_to"]*2)],
                        [movement(sent_to=[dict(p["sent_to"][0], amount_sat=12)])],
                        [movement(received_on=p["sent_to"])],
                        [movement(sent_to=[dict(p["sent_to"][0], destination={})])]):
            self.history = entries
            self.now += 60
            self.assertFalse(self.recovery.run())
        self.e.change(REF, "submitted", movement=45)
        for status in ("pending", "successful"):
            self.history = [movement(status=status)]
            self.now += 60
            self.assertFalse(self.recovery.run())
        self.sync.assert_not_called()
        self.assertEqual(self.e.get(REF)["movement"], 45)
        self.radio.send.assert_not_called()

    def test_failure_must_be_unique_terminal_outbound_and_bound(self):
        failure = movement(status="failed")
        self.history = [failure]
        self.assertFalse(self.recovery.run())
        self.assertIsNone(self.e.get(REF)["movement"])
        self.e.change(REF, "submitted", movement=42)
        dest = failure["sent_to"][0]
        for history in ([], [dict(failure, id=43)], [dict(failure, id=True)],
                        [dict(failure, sent_to=[dict(dest, amount_sat=16)])],
                        [dict(failure, sent_to=[dict(dest, destination={})])],
                        [dict(failure, received_on=[dest])], [dict(failure, subsystem={})],
                        [dict(failure, sent_to=[dest, dest])], [failure, failure],
                        [failure, movement(status="successful")], [dict(failure, status="unknown")]):
            self.history = history
            self.e.check_history()
            self.assertEqual(self.e.get(REF)["state"], "submitted")
        self.sync.assert_not_called()
        self.radio.send.assert_not_called()

    def test_last_resume_cannot_overwrite_a_terminal_failure(self):
        def finish(_):
            if self.sync.call_count == 3:
                self.history[0]["status"] = "canceled"
        self.sync.side_effect = finish
        for gap in (0, 120, 300):
            self.now += gap
            self.assertTrue(self.recovery.run())
        self.reopen()
        self.assertEqual(self.e.get(REF)["state"], "failed")
        self.assertFalse(self.e.unresolved())
        self.radio.send.assert_not_called()

    def test_operator_peer_review_releases_only_an_unchanged_destination(self):
        self.history = []
        args = ["peer", "--abandon", REF]
        with self.assertRaisesRegex(ValueError, "ten minutes"):
            command(self.e, args)
        self.now += 540
        self.reopen()
        with self.assertRaises(ValueError):
            command(self.e, args[:2]+[REF[:8]])
        with self.assertRaises(ValueError):
            demo_command(self.e, dict(action="peer", value=REF, nonce="1"*32))
        with patch.dict(os.environ, BM_NETWORK="mainnet"), self.assertRaisesRegex(ValueError, "Signet"):
            command(self.e, args)
        self.radio.ready.return_value = False
        with self.assertRaises(ValueError):
            command(self.e, args)
        self.radio.ready.return_value = True
        self.sync.assert_not_called()
        self.assertEqual(command(self.e, args), {"state":"abandoned"})
        self.sync.assert_called_once_with("wallet/sync/mailbox")
        self.assertFalse(self.e.unresolved())
        self.assertEqual(self.e.pending_debits(), 0)
        self.reopen()
        for action in (args, ["resend", REF], ["approve", REF]):
            with self.assertRaises(ValueError):
                command(self.e, action)
        self.assertEqual(self.e.get(REF)["state"], "abandoned")
        with patch.object(self.wallet, "check"), patch.object(self.wallet, "balance", return_value=100):
            ticket = self.e.review_destination(ADDR, 17)["ticket"]
            with self.assertRaisesRegex(ValueError, "peer payment"):
                self.e.send_external(ticket)
        self.radio.send.assert_not_called()

    def test_peer_review_rejects_missing_evidence_and_detects_late_success(self):
        self.now += 600
        for history in ([movement()], [movement(status="failed")], [movement(status="unknown")],
                        [movement(status="successful",id=0)], [movement(status="canceled")]):
            self.history = history
            with self.assertRaises(ValueError):
                self.e.clear_peer(REF)
            self.assertEqual(self.e.get(REF)["state"], "uncertain")
        self.history = [movement(status="successful")]
        self.assertEqual(self.e.clear_peer(REF), {"state":"sent"})
        self.assertEqual(self.e.get(REF)["movement"],42)
        self.radio.send.assert_called_once()

    def test_peer_review_refuses_legacy_or_bound_debits_and_inconsistent_views(self):
        self.now += 600
        self.history = []
        for full in (None, [movement()], [movement(status="successful")],
                     [dict(status="successful", sent_to=[{}])]):
            self.wallet.call.side_effect = lambda path, body=None: full if path=="history" else self.rest(path,body)
            with self.assertRaises(ValueError):
                self.e.clear_peer(REF)
        def arrives_during_review(path, body=None):
            if path == "history":
                self.history = [movement(status="successful")]
                return []
            return self.rest(path,body)
        self.wallet.call.side_effect = arrives_during_review
        with self.assertRaises(ValueError):
            self.e.clear_peer(REF)
        self.history = []
        self.wallet.call.side_effect = self.rest
        self.sync.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.e.clear_peer(REF)
        self.assertEqual(self.e.get(REF)["state"],"uncertain")
        self.e.db.execute("DELETE FROM peer_preflight")
        with self.assertRaises(ValueError):
            self.e.clear_peer(REF)
        self.e.db.execute("INSERT INTO peer_preflight VALUES (?)", (REF,))
        self.e.change(REF, "uncertain", movement=42)
        self.now += 600
        with self.assertRaises(ValueError):
            self.e.clear_peer(REF)
        self.assertTrue(self.e.unresolved())
        self.radio.send.assert_not_called()

    def test_no_sync_if_history_changes_before_post(self):
        def altered():
            if self.e.recovering:
                self.history.append(movement(id=81, sent_to=[]))
        self.recovery.publish = altered
        self.recovery.run()
        self.sync.assert_not_called()
        self.assertEqual(self.e.get(REF)["state"], "submitted")

    def test_second_unresolved_journal_entry_and_other_network(self):
        self.wallet.check_network = Mock(side_effect=RuntimeError("offline"))
        with self.assertRaises(RuntimeError):
            self.recovery.run()
        self.wallet.check_network = Mock()
        self.e.add("cd"*16, "gift", "pay", 17, self.now+900, ADDR+"q", "uncertain")
        self.now += 100
        self.assertFalse(self.recovery.run())
        self.sync.assert_not_called()

    def test_backoff_survives_restart_and_http_ok_is_not_success(self):
        self.radio.ready.return_value = False
        self.assertFalse(self.recovery.run())
        self.radio.ready.return_value = True
        for seconds, expected in ((0,1), (119,1), (1,2), (299,2), (1,3), (3600,3)):
            self.now += seconds
            self.reopen()
            self.recovery.run()
            self.assertEqual(self.sync.call_count, expected)
            self.assertNotEqual(self.e.get(REF)["state"], "sent")
        self.assertEqual(self.e.get(REF)["state"], "uncertain")
        self.history[0]["status"] = "successful"
        self.now += 60
        self.recovery.run()
        self.assertEqual(self.e.get(REF)["state"], "sent")
        self.radio.send.assert_not_called()  # expired
        self.assertEqual(self.sync.call_count, 3)

    def watch_external(self, *addresses):
        self.history = []
        self.wallet.address = Mock(side_effect=addresses)
        for _ in addresses:
            self.e.receive_address()

    def test_external_watch_shared_read_stops_after_verified_credit(self):
        self.e.db.execute("DELETE FROM payments")
        self.watch_external(ADDR, ADDR+"p")
        self.now += 299
        self.assertFalse(self.recovery.run())
        self.now += 1
        self.reopen()
        self.radio.ready.return_value = False
        self.assertFalse(self.recovery.run())
        self.radio.ready.return_value = True
        self.sync.assert_not_called()
        self.assertTrue(self.recovery.run())
        self.assertEqual([r["state"] for r in self.e.external_activity()], ["waiting"]*2)
        self.history = [movement(id=i+1, status="successful", sent_to=[],
            received_on=[{"destination":{"type":"ark","value":address},"amount_sat":17}])
            for i,address in enumerate((ADDR,ADDR+"p"))]
        self.now += 300
        self.assertTrue(self.recovery.run())
        self.assertEqual([r["state"] for r in self.e.external_activity()], ["received"]*2)
        self.now += 600
        self.assertFalse(self.recovery.run())
        self.assertEqual(self.sync.call_count,2)
        self.wallet.prepare_send.assert_not_called()
        self.radio.send.assert_not_called()

    def test_unused_external_address_stops_auto_polling_after_two_hours(self):
        self.e.db.execute("DELETE FROM payments")
        self.watch_external(ADDR)
        self.now += 7201
        self.reopen()
        self.assertFalse(self.recovery.run())
        self.e.check_external(sync=True)
        self.sync.assert_called_once_with("wallet/sync/mailbox")

    def test_stream_hint_interrupts_backoff_but_does_not_grant_credit(self):
        import mailwatch
        self.e.db.execute("DELETE FROM payments")
        watch = self.radio.current.mailwatch = mailwatch.Receiver()
        self.wallet.address = Mock(return_value=ADDR)
        self.wallet.external_history = Mock(return_value={})
        self.assertEqual(command(self.e,["receive-address"]),{"address":ADDR})
        self.sync.side_effect = lambda _: watch.wrap(b"read", 144)
        self.assertTrue(self.recovery.run())
        watch.notice(watch.token, mailwatch.ACTIVE)
        self.now += 310
        self.assertFalse(self.recovery.run())
        watch.notice(watch.token+1, mailwatch.READY)
        self.assertFalse(self.recovery.run())
        watch.notice(watch.token, mailwatch.READY)
        self.assertTrue(self.recovery.run())
        self.assertEqual(self.e.external_activity()[0]["state"],"waiting")
        watch.notice(watch.token, mailwatch.READY)
        self.assertFalse(self.recovery.run())
        self.assertEqual(self.sync.call_count,2)

    @patch.dict(os.environ, BM_MAILBOX_WATCH="persistent", BM_EGRESS="tor")
    def test_inbox_preference_stops_stream_and_survives_reconnect_and_restart(self):
        import mailwatch
        from meshlink import RESULT
        self.e.db.execute("DELETE FROM payments")
        self.e.inbox = mailwatch.Inbox(self.e.db)
        link = self.radio.current
        link.protocol = 3
        link.call.return_value = (RESULT, b"")
        watch = link.mailwatch = mailwatch.Receiver()
        self.sync.side_effect = lambda _: watch.wrap(b"read", 144)
        self.assertTrue(self.recovery.run())
        old = watch.token
        watch.notice(old, mailwatch.ACTIVE)
        args = dict(action="inbox-mode", value="scheduled", nonce=REF)
        self.assertEqual(demo_command(self.e,args)["mode"],"scheduled")
        link.call.assert_called_once_with(mailwatch.STOP, timeout=30, stage="mailbox")
        watch.notice(old, mailwatch.READY)
        self.assertEqual(watch.status(),"idle")
        with self.assertRaisesRegex(ValueError,"Already submitted"):
            demo_command(self.e,args)
        self.reopen()
        self.e.inbox = mailwatch.Inbox(self.e.db)
        link.mailwatch = mailwatch.Receiver()
        self.now += 300
        self.assertFalse(self.recovery.run())
        self.wallet.address = Mock(return_value=ADDR)
        self.wallet.external_history = Mock(return_value={})
        command(self.e,["receive-address"])
        self.assertEqual(link.mailwatch.status(),"idle")
        self.now += 301
        self.assertTrue(self.recovery.run())
        self.assertEqual(self.sync.call_count,2)
        command(self.e,["inbox-mode","window"])
        self.now += 30
        self.assertFalse(self.recovery.run())
        self.assertFalse(link.mailwatch.persistent)
        self.wallet.address.return_value = ADDR+"p"
        command(self.e,["receive-address"])
        self.assertEqual(link.mailwatch.status(),"queued")
        link.call.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError,"Stop unconfirmed"):
            command(self.e,["inbox-mode","scheduled"])
        self.assertEqual(mailwatch.Inbox(self.e.db).mode,"scheduled")
        self.assertTrue(self.e.inbox.report()["stop_pending"])
        link.call.side_effect = None
        retry = dict(action="inbox-mode", value="retry-stop", nonce="b"*32)
        result = demo_command(self.e,retry)
        self.assertEqual(result["mode"],"scheduled")
        self.assertFalse(result["stop_pending"])
        self.assertEqual(link.call.call_count,3)
        with self.assertRaisesRegex(ValueError,"No pending"):
            demo_command(self.e,dict(retry,nonce="c"*32))
        self.assertEqual(link.call.call_count,3)
        self.assertEqual(self.sync.call_count,2)
        self.wallet.prepare_send.assert_not_called()

    @patch.dict(os.environ, BM_MAILBOX_WATCH="persistent", BM_EGRESS="tor")
    def test_persistent_watch_without_request_rearms_and_bounds_reconnects(self):
        import mailwatch
        self.e.db.execute("DELETE FROM payments")
        watch = self.radio.current.mailwatch = mailwatch.Receiver()
        self.sync.side_effect = lambda _: self.radio.current.mailwatch.wrap(b"read", 144)
        self.assertTrue(self.recovery.run())
        first = watch.token
        watch.notice(first, mailwatch.ACTIVE)
        self.now += 60
        self.assertFalse(self.recovery.run())
        watch.notice(first, mailwatch.READY)
        self.assertTrue(self.recovery.run())
        self.assertFalse(self.recovery.run())
        self.now += 5
        self.assertTrue(self.recovery.run())
        watch.notice(first, mailwatch.READY)
        self.assertEqual(watch.status(), "sent")
        self.radio.current.mailwatch = mailwatch.Receiver()
        self.assertFalse(self.recovery.run())
        self.now += 30
        self.assertTrue(self.recovery.run())
        self.assertEqual(self.sync.call_count, 4)
        self.assertEqual(self.e.external_activity(), [])

    def test_timing_requires_new_credit_even_on_a_reused_address(self):
        import mailwatch
        self.e.db.execute("DELETE FROM payments")
        watch = self.radio.current.mailwatch = mailwatch.Receiver()
        watch.persistent = True
        credit = movement(status="successful", sent_to=[], received_on=movement()["sent_to"])
        self.history = [credit]
        def wake():
            watch.request()
            watch.take()
            watch.wrap(b"read", 9)
            watch.notice(watch.token, mailwatch.READY)
            watch.notice(watch.token, mailwatch.READY)
            self.assertTrue(self.recovery.run())
        wake()
        self.assertIsNone(watch.metrics()["last_credit_ms"])
        self.sync.side_effect = lambda _: self.history.append(dict(credit, id=43))
        with patch.object(mailwatch.time, "monotonic_ns", side_effect=[10**9, 1_000_124_000, 6_012_000_000]):
            wake()
        self.assertEqual(watch.metrics(), dict(wakeups=2, credited_wakes=1, last_dispatch_us=124, last_credit_ms=5012))
        self.history = None
        self.sync.side_effect = None
        wake()
        self.assertEqual(self.sync.call_count, 3)
        self.assertEqual(watch.metrics()["credited_wakes"], 1)

    def test_stream_end_restores_scheduled_polling(self):
        import mailwatch
        self.e.db.execute("DELETE FROM payments")
        watch = self.radio.current.mailwatch = mailwatch.Receiver()
        self.watch_external(ADDR)
        watch.request()
        self.sync.side_effect = lambda _: watch.wrap(b"read", 144)
        self.assertTrue(self.recovery.run())
        watch.notice(watch.token,mailwatch.ACTIVE)
        self.now += 310
        self.assertFalse(self.recovery.run())
        watch.notice(watch.token,mailwatch.END)
        self.now += 31
        self.assertTrue(self.recovery.run())
        self.assertEqual(self.sync.call_count,2)

    def test_new_receive_address_still_polls_with_old_unused_address(self):
        self.e.db.execute("DELETE FROM payments")
        self.watch_external(ADDR)
        self.now += 7201
        self.reopen()
        self.watch_external(ADDR+"p")
        self.assertFalse(self.e.inbox_due())
        self.now += 300
        self.assertTrue(self.e.inbox_due())
        self.assertTrue(self.recovery.run())
        self.sync.assert_called_once_with("wallet/sync/mailbox")
        self.assertFalse(self.e.inbox_due())

    def test_external_timeout_and_manual_check_backoff_survive_restart(self):
        self.e.db.execute("DELETE FROM payments")
        self.watch_external(ADDR)
        self.now += 300
        self.sync.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.recovery.run()
        self.now += 299
        self.reopen()
        self.assertFalse(self.recovery.run())
        self.sync.side_effect = None
        self.e.check_external(sync=True)
        self.now += 299
        self.reopen()
        self.assertFalse(self.recovery.run())
        self.sync.assert_called_with("wallet/sync/mailbox")
        self.assertEqual(self.sync.call_count,2)
        self.wallet.prepare_send.assert_not_called()

    @patch.dict(os.environ, BM_NETWORK="mainnet")
    def test_mainnet_external_watch_only_reads_and_reuses_peer_poll(self):
        self.wallet.check_network = Mock()
        self.e.db.execute("UPDATE payments SET role='receive',state='waiting'")
        self.watch_external(ADDR[1:])
        self.now += 300
        self.assertTrue(self.recovery.run())
        self.assertFalse(self.e.inbox_due())
        self.sync.assert_called_once_with("wallet/sync/mailbox")
        self.wallet.prepare_send.assert_not_called()

    def test_missing_notice_and_duplicate_after_receipt(self):
        self.e.db.execute("UPDATE payments SET role='receive', state='waiting'")
        self.history = []
        self.assertFalse(self.recovery.run())
        def deliver(_):
            self.history = [movement(sent_to=[], received_on=movement()["sent_to"],
                                     status="successful")]
        self.sync.side_effect = deliver
        self.now += 121
        self.assertTrue(self.recovery.run())
        self.assertEqual(self.e.get(REF)["state"], "received")
        self.e.receive(frame("S", REF, 17, self.e.get(REF)["expires"]))
        self.sync.assert_called_once_with("wallet/sync/mailbox")

    def test_no_sync_for_offer_or_unapproved_request(self):
        for state in ("offered", "review", "available"):
            self.e.change(REF, state)
            self.now += 200
            self.assertFalse(self.recovery.run())
        self.sync.assert_not_called()

    @patch("bark.http.client.HTTPConnection")
    def test_empty_success_body(self, conn):
        response = conn.return_value.getresponse.return_value
        response.status, response.read.return_value = 200, b""
        self.assertIsNone(Bark().call("wallet/sync", {}))
        with self.assertRaises(ValueError):
            Bark().call("wallet/sync/mailbox", {})
