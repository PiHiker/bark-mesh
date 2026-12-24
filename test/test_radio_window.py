"""Aggregate public monitor readings, using only invented data."""
from io import StringIO
import json
import unittest
from unittest.mock import patch

import radio_window as w


def status(at=100):
    def side(role):
        return dict(balance=12345, events=["private"], transport=dict(
            at=at, role=role, status="hybrid", flight=None, stage=None,
            queued_events=0, peer_busy=False, reconnects=0, **dict.fromkeys(w.COUNTERS, 10)))
    return dict(network="signet", egress="tor", now=at, preview=False,
                a=side("offline"), b=side("gateway"))


class RadioWindowTests(unittest.TestCase):
    @patch("radio_window.http.client.HTTPConnection")
    def test_reads_only_loopback_status_and_closes_on_failure(self, connection):
        client = connection.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(status()).encode()
        self.assertEqual(w.read(), w.snapshot(status()))
        connection.assert_called_once_with("127.0.0.1", 8780, timeout=4)
        client.request.assert_called_once_with("GET", "/api/status")
        client.close.assert_called_once()
        response.status = 302
        with self.assertRaises(ValueError):
            w.read()
        self.assertEqual(client.close.call_count, 2)
        response.read.assert_called_once()

    def test_ack_measurement_ignores_unrelated_data(self):
        start, end = w.snapshot(status()), w.snapshot(status(102))
        end[0].update(tx_packets=15, rx_packets=18, tx_bytes=191, rx_bytes=222, bundled_acks=13)
        end[1].update(tx_packets=18, rx_packets=15, tx_bytes=222, rx_bytes=191)
        w.check(start, end)
        r = w.result(start, end)
        self.assertTrue(r["counts_match"])
        self.assertEqual((r["transmissions"], r["bytes_sent"], r["combined_acks"]), (13, 393, 3))
        self.assertEqual(set(r["a"]), set(w.COUNTERS))
        end[0]["rx_packets"] -= 1
        self.assertFalse(w.result(start, end)["counts_match"])

    def test_rejects_wrong_profile_or_invalid_report(self):
        for changes in (dict(network="mainnet"), dict(egress="direct"),
                        dict(preview=True), dict(now=107)):
            with self.assertRaises(ValueError):
                w.snapshot(status() | changes)
        for changes in (dict(status="pairing"), dict(tx_bytes=True),
                        dict(rx_packets=-1), dict(role="direct")):
            d = status()
            d["b"]["transport"].update(changes)
            with self.assertRaises(ValueError):
                w.snapshot(d)

    def test_rejects_reconnects_report_gaps_and_decreasing_counters(self):
        for changes in (dict(reconnects=1), dict(at=99), dict(at=109),
                        dict(tx_bytes=0), dict(bundled_acks=0)):
            start, end = w.snapshot(status()), w.snapshot(status(102))
            end[1].update(changes)
            with self.assertRaises(ValueError):
                w.check(start, end)

    @patch("radio_window.sys.stderr")
    def test_requires_clean_boundaries_and_counts_intermediate_activity(self, _stderr):
        busy = w.snapshot(status(102))
        busy[0]["idle"] = False
        with patch.object(w, "read", return_value=busy), self.assertRaises(ValueError):
            w.measure(6)
        samples = [w.snapshot(status()), busy, w.snapshot(status(104)),
                   w.snapshot(status(106)), w.snapshot(status(108))]
        for sample in samples[-2:]:
            sample[0]["tx_packets"] += 1
            sample[1]["rx_packets"] += 1
        with patch.object(w, "read", side_effect=samples), patch.object(w.time, "sleep"), \
                patch.object(w.time, "monotonic", side_effect=[0, 2, 4, 6, 8]):
            result = w.measure(6)
        self.assertEqual((result["seconds"], result["transmissions"]), (8, 1))

    @patch("radio_window.sys.stderr")
    def test_no_idle_boundary_before_timeout(self, _stderr):
        start, end = w.snapshot(status()), w.snapshot(status(106))
        end[0]["idle"] = False
        with patch.object(w, "read", side_effect=[start, end]), patch.object(w.time, "sleep"), \
                patch.object(w.time, "monotonic", side_effect=[0, 21]):
            with self.assertRaisesRegex(ValueError, "idle boundary"):
                w.measure(6)

    def test_verification_filters_status_and_discards_amounts(self):
        d = status()
        d["a"].update(as_of=100, external=[
            dict(role="receive", state="received", updated=87, sats=12345),
            dict(role="pay", state="sent", updated=88, sats=45678),
            dict(role="pay", state="sent", updated=90, gateway_fee=True),
            dict(role="receive", state="waiting", updated=99),
            dict(role="pay", state="submitted", updated=99),
            dict(role="receive", state="sent", updated=99)])
        self.assertEqual(w.verified_snapshot(d),
                         (w.snapshot(d), 100, [(87, "received"), (88, "sent")]))
        d["a"]["as_of"] = 93
        self.assertIsNone(w.verified_snapshot(d)[2])
        for at, updated in ((101, 87), (100, 101), (100, True)):
            d["a"]["as_of"] = at
            d["a"]["external"][0]["updated"] = updated
            with self.assertRaises(ValueError):
                w.verified_snapshot(d)

    @patch("radio_window.sys.stderr")
    def test_verification_waits_for_idle_after_a_new_event(self, _stderr):
        early = [(95, "received"), (100, "sent")]
        samples = [(w.snapshot(status(t)), t, early if t < 104 else [(103, "received")] + early)
                   for t in (100, 102, 104, 106, 108)]
        samples[1] = (samples[1][0], 102, None)
        for pair, _, _ in samples[-2:]:
            pair[1]["tx_packets"] += 1
            pair[0]["rx_packets"] += 1
        with patch.object(w, "read", side_effect=samples) as read, patch.object(w.time, "sleep"), \
                patch.object(w.time, "monotonic", side_effect=[0, 2, 4, 6, 8]):
            result = w.measure(6, until_verified=True)
        read.assert_called_with(external=True)
        self.assertEqual((result["seconds"], result["observed_after_s"]), (8, 4))
        self.assertEqual((result["external_state"], result["transmissions"]), ("received", 1))
        self.assertEqual(result["verification"], "verified")

    @patch("radio_window.sys.stderr")
    def test_verification_rejects_ambiguous_or_stale_activity(self, _stderr):
        event = [(101, "sent")]
        for reports, error in (([event * 2], "Ambiguous"),
                               ([event, []], "Ambiguous"),
                               ([event, None], "Stale"), ([None], "Stale")):
            samples = [(w.snapshot(status()), 100, [])]
            samples.extend((w.snapshot(status(t)), t, rows)
                           for t, rows in zip((106, 108), reports))
            with patch.object(w, "read", side_effect=samples), patch.object(w.time, "sleep"), \
                    patch.object(w.time, "monotonic", side_effect=[0, 6, 8]):
                with self.assertRaisesRegex(ValueError, error):
                    w.measure(6, until_verified=True)

    @patch("radio_window.sys.stderr")
    def test_bursts_separate_background_and_tolerate_staggered_updates(self, _stderr):
        samples = []
        for i, (tx, rx) in enumerate(((0, 0), (1, 0), (1, 1), (1, 1), (1, 1),
                                     (3, 3), (3, 3), (3, 3), (3, 3))):
            at = 100 + 2*i
            pair = w.snapshot(status(at))
            pair[0].update(tx_packets=tx, tx_bytes=tx*40)
            pair[1].update(rx_packets=rx, rx_bytes=rx*40)
            pair[0]["idle"] = i != 6
            rows = None if i == 5 else [(113, "sent")] if i >= 7 else []
            samples.append((pair, at, rows))
        with patch.object(w, "read", side_effect=samples), patch.object(w.time, "sleep"), \
                patch.object(w.time, "monotonic", side_effect=range(0, 17, 2)):
            summary = w.measure(30, until_verified=True, bursts=True)
        self.assertEqual(summary["transmissions"], 3)
        self.assertEqual(summary["observed_after_s"], 14)
        self.assertEqual([(b["first_change_s"], b["idle_after_s"], b["transmissions"],
                           b["bytes_sent"], b["counts_match"]) for b in summary["bursts"]],
                         [(2, 6, 1, 40, True), (10, 16, 2, 80, True)])
        self.assertNotIn("12345", json.dumps(summary))

    @patch("radio_window.sys.stderr")
    def test_bursts_do_not_invent_traffic_or_hide_loss(self, _stderr):
        for lost in (False, True):
            samples = [w.snapshot(status(t)) for t in (100, 102, 104, 106)]
            if lost:
                for pair in samples[1:]:
                    pair[0].update(tx_packets=11, retries=11)
            with patch.object(w, "read", side_effect=samples), patch.object(w.time, "sleep"), \
                    patch.object(w.time, "monotonic", side_effect=[0, 2, 4, 6]):
                result = w.measure(6, bursts=True)
            if lost:
                self.assertEqual(len(result["bursts"]), 1)
                self.assertFalse(result["bursts"][0]["counts_match"])
                self.assertEqual(result["bursts"][0]["retries"], 1)
            else:
                self.assertEqual(result["bursts"], [])

    @patch("radio_window.sys.stderr")
    def test_quiet_timeout_retains_counts_and_ignores_post_deadline_events(self, _stderr):
        for last in ([], [(107, "sent")]):
            samples = [(w.snapshot(status(t)), t, [(100, "received")]) for t in (100, 106, 108)]
            samples[-1][2].extend(last)
            for pair, _, _ in samples[1:]:
                pair[0]["tx_packets"] += 2
                pair[1]["rx_packets"] += 2
            with patch.object(w, "read", side_effect=samples), patch.object(w.time, "sleep"), \
                    patch.object(w.time, "monotonic", side_effect=[0, 6, 8]):
                report = w.measure(6, until_verified=True, bursts=True)
            self.assertEqual(report["verification"], "timeout")
            self.assertEqual(report["transmissions"], 2)
            self.assertEqual(report["bursts"][0]["transmissions"], 2)
            self.assertNotIn("external_state", report)
            self.assertNotIn("observed_after_s", report)

    @patch("radio_window.sys.stderr")
    def test_confirmation_at_deadline_can_settle_afterwards(self, _stderr):
        samples = [(w.snapshot(status(t)), t, [(106, "sent")] if t > 100 else [])
                   for t in (100, 106, 108)]
        with patch.object(w, "read", side_effect=samples), patch.object(w.time, "sleep"), \
                patch.object(w.time, "monotonic", side_effect=[0, 6, 8]):
            report = w.measure(6, until_verified=True)
        self.assertEqual((report["verification"], report["external_state"]), ("verified", "sent"))

    def test_exit_codes_distinguish_timeout_from_bad_samples(self):
        for response, code in (({}, 0), ({"verification": "verified"}, 0),
                               ({"verification": "timeout"}, 3), (ValueError("private"), 1)):
            with patch.object(w.sys, "argv", ["radio_window"]), patch.object(w, "measure", side_effect=[response]), \
                    patch.object(w.sys, "stdout", StringIO()) as out, patch.object(w.sys, "stderr", StringIO()) as err:
                self.assertEqual(w.main(), code)
            self.assertNotIn("private", err.getvalue())
            if code == 1:
                self.assertEqual(out.getvalue(), "")
            else:
                self.assertEqual(json.loads(out.getvalue()), response)
