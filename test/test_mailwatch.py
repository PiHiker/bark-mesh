"""Disposable streams only. No network or wallet access."""
import os
import threading
import unittest
from unittest.mock import Mock, patch

import mailwatch as w


class WatchTests(unittest.TestCase):
    def test_disabled_and_direct_never_subscribe(self):
        for flag,route in (("0","tor"),("true","tor"),("1","direct")):
            with self.subTest(flag=flag, route=route), patch.dict(os.environ,BM_MAILBOX_WATCH=flag,BM_EGRESS=route):
                channel = Mock()
                w.Subscription(Mock()).start(channel,1,b"read",[])
                channel.unary_stream.assert_not_called()

    @patch.dict(os.environ, BM_MAILBOX_WATCH="persistent", BM_EGRESS="tor")
    def test_retry_cannot_extend_window_or_cancel_a_later_mode(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        inbox = w.Inbox(db)
        link = Mock(protocol=3)
        link.call.side_effect = TimeoutError()
        with patch.object(w.time,"monotonic",return_value=10) as now:
            with self.assertRaisesRegex(ValueError,"Stop unconfirmed"):
                inbox.select(link,"window")
            now.return_value = 11
            with self.assertRaisesRegex(ValueError,"Stop unconfirmed"):
                inbox.select(link,"retry-stop")
            now.return_value = 10+w.TTL
            self.assertFalse(inbox.report()["stop_pending"])
            with self.assertRaisesRegex(ValueError,"No pending"):
                inbox.select(link,"retry-stop")
            with self.assertRaisesRegex(ValueError,"Stop unconfirmed"):
                inbox.select(link,"scheduled")
            inbox.select(link,"persistent")
            with self.assertRaisesRegex(ValueError,"No pending"):
                inbox.select(link,"retry-stop")
            self.assertEqual(link.call.call_count,3)
            self.assertEqual(inbox.mode,"persistent")

    def test_deadline_and_replacement_reject_late_alerts(self):
        a = w.Receiver()
        with patch.object(w.time,"monotonic",return_value=10):
            a.request()
            a.take()
            self.assertEqual(len(a.wrap(b"read",9)),9)
            first = a.token
            a.request()
            a.take()
            a.wrap(b"read",9)
            a.notice(first,w.READY)
            self.assertIsNone(a.take())
            a.notice(a.token,w.ACTIVE)
            self.assertEqual(a.status(),"active")
        with patch.object(w.time,"monotonic",return_value=910):
            a.notice(a.token,w.READY)
            self.assertEqual(a.status(),"idle")
            self.assertIsNone(a.take())

    def test_matching_notice_interrupts_the_wait_without_consuming_it(self):
        watch = w.Receiver()
        watch.request()
        watch.take()
        watch.wrap(b"read",100)
        watch.notice(watch.token,w.ACTIVE)
        # Launch the sender while holding the condition so it cannot signal
        # before wait_for has released the lock.
        with watch.lock:
            sender = threading.Thread(target=watch.notice,args=(watch.token,w.READY))
            sender.start()
            self.assertTrue(watch.wait_active(1))
            self.assertEqual(watch.status(),"ready")
        sender.join(1)
        self.assertFalse(sender.is_alive())
        self.assertEqual(watch.take(),"sync")

    def test_wait_only_for_an_active_subscription_and_bound_it_by_expiry(self):
        watch = w.Receiver()
        with patch.object(w.time,"monotonic",return_value=10) as now:
            watch.request()
            watch.take()
            watch.wrap(b"read",100)
            self.assertFalse(watch.wait_active(.25))
            watch.notice(watch.token,w.ACTIVE)
            now.return_value = watch.until-.125
            with patch.object(watch.lock,"wait_for") as wait:
                self.assertTrue(watch.wait_active(.25))
                self.assertEqual(wait.call_args.kwargs["timeout"],.125)
            watch.notice(watch.token,w.READY)
            self.assertFalse(watch.wait_active(.25))
            self.assertEqual(watch.take(),"sync")
            self.assertIsNone(watch.take())

    def test_only_one_matching_ready_wakes_the_station(self):
        watch = w.Receiver()
        watch.request()
        watch.take()
        watch.wrap(b"read",100)
        self.assertFalse(watch.notice(watch.token,w.ACTIVE))
        self.assertFalse(watch.notice(watch.token+1,w.READY))
        self.assertTrue(watch.notice(watch.token,w.READY))
        self.assertFalse(watch.notice(watch.token,w.READY))
        self.assertEqual(watch.take(),"sync")
        self.assertIsNone(watch.take())

    def test_station_wake_never_blocks_the_tls_reader(self):
        import selectors
        from station import StationWake
        wake = StationWake()
        with wake.reader, wake.writer, selectors.DefaultSelector() as selector:
            self.assertFalse(wake.writer.getblocking())
            selector.register(wake.reader,selectors.EVENT_READ)
            for _ in range(2000):
                wake.signal()
            self.assertTrue(selector.select(0))
            wake.drain()
            self.assertFalse(selector.select(0))
        wake.signal()  # Late event after shutdown.

    def test_failed_stream_falls_back_and_never_signals_payment(self):
        b = w.Subscription(Mock())
        stream = b.stream = Mock()
        stream.initial_metadata.side_effect = RuntimeError()
        b.listen(7,stream)
        b.link.write.assert_called_once_with(w.NOTICE,7,w.END)
        stream.cancel.assert_called_once()
        self.assertIsNone(b.stream)

    def test_disconnect_cancels_outstanding_watch(self):
        b = w.Subscription(Mock())
        stream = b.stream = Mock()
        b.cancel()
        b.send(stream,4,w.READY)
        stream.cancel.assert_called_once()
        b.link.write.assert_not_called()

    @patch.dict(os.environ, BM_MAILBOX_WATCH="1", BM_EGRESS="tor")
    def test_disconnect_during_subscription_setup_does_not_leave_a_listener(self):
        link, channel = Mock(), Mock()
        b = w.Subscription(link)
        link.ready.side_effect = [True, False]
        stream = channel.unary_stream.return_value.return_value
        with patch.object(w.threading,"Thread") as worker:
            b.start(channel,1,b"read",[])
            worker.assert_not_called()
        self.assertIsNone(b.stream)
        stream.cancel.assert_called_once()

    def test_disconnect_cancels_a_prefetch_already_claimed_by_a_read(self):
        from concurrent.futures import Future
        b = w.Subscription(Mock())
        stream = b.stream = Mock()
        channel = Mock()
        f = channel.unary_unary.return_value.future.return_value = Future()
        def disconnect(timeout):
            b.link.ready.return_value = False
            b.cancel()
            return b"late"
        f.result = disconnect
        b.prefetch(stream,channel,b"read",[])
        self.assertIsNone(b.consume(b"read",[]))
        self.assertTrue(f.cancelled())
        self.assertEqual(b.metrics()["hits"],0)

    def test_oversized_or_absent_read_never_arms_later_calls(self):
        a = w.Receiver()
        a.request()
        a.take()
        self.assertEqual(a.wrap(b"read",8),b"read")
        a.finish_open()
        self.assertEqual(a.wrap(b"read",100),b"read")

    def test_disconnect_before_prefetch_claim_counts_as_discard(self):
        b = w.Subscription(Mock())
        stream = b.stream = Mock()
        channel = Mock()
        future = channel.unary_unary.return_value.future.return_value
        b.prefetch(stream, channel, b"read", [])
        b.link.ready.return_value = False
        self.assertIsNone(b.consume(b"read", []))
        b.cancel()
        self.assertIsNone(b.pending)
        future.cancel.assert_called_once()
        future.result.assert_not_called()
        self.assertEqual(b.metrics(), dict(attempts=1, hits=0, expired=0, mismatches=0,
                                           failed=0, discarded=1))

    def test_prefetch_is_exact_short_lived_and_one_use(self):
        b = w.Subscription(Mock())
        stream = b.stream = Mock()
        channel = Mock()
        future = channel.unary_unary.return_value.future.return_value
        future.result.return_value = b"reply"
        with patch.object(w.time, "monotonic", return_value=1) as clock:
            for payload, meta in [(b"new", []), (b"read", [("pver","6")])]:
                b.prefetch(stream, channel, b"read", [])
                self.assertIsNone(b.consume(payload, meta))
                self.assertIsNone(b.pending)
            b.prefetch(stream, channel, b"read", [])
            clock.return_value = 16
            self.assertIsNone(b.consume(b"read", []))
            future.result.assert_not_called()
            b.prefetch(stream, channel, b"read", [])
            self.assertEqual(b.consume(b"read", []), b"reply")
            self.assertIsNone(b.consume(b"read", []))
            for result in (b"", RuntimeError()):
                future.result.side_effect = [result]
                b.prefetch(stream, channel, b"read", [])
                self.assertIsNone(b.consume(b"read", []))
            b.prefetch(stream, channel, b"read", [])
            b.cancel()
            self.assertIsNone(b.pending)
            self.assertEqual(b.metrics(), dict(attempts=7, hits=1, expired=1, mismatches=2,
                                               failed=2, discarded=1))
