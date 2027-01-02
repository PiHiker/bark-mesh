"""Synthetic Esplora reads. No Internet, radios, real transactions or wallets."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import arkrelay as r
import doctor


def response(body=b"Transaction not found", status=404, close=False):
    return Mock(status=status, will_close=close, length=0, read=Mock(return_value=body))


ENV = dict(SIDE="b", LINK_MODE="hybrid", BM_NETWORK="signet", BM_EGRESS="tor", BM_CHAIN_BURST="1")


class BurstTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV))
        self.enterContext(patch.object(r, "checked_host", return_value="fixture.invalid"))
        self.connect = self.enterContext(patch.object(r.http.client, "HTTPSConnection"))
        self.sockets = []

        def connect(*args, **kwargs):
            sock = Mock()
            sock.getresponse.return_value = response()
            self.sockets.append(sock)
            return sock

        self.connect.side_effect = connect
        self.link = SimpleNamespace()
        self.burst = r.ChainBurst(self.link)
        self.addCleanup(self.burst.close)

    def read(self, n=0, tag=b"\x02"):
        return r.relay_chain(self.link, tag+bytes([n])*32, burst=self.burst)

    def test_bounded_burst_still_fetches_every_id(self):
        for i in range(33):
            self.assertEqual(self.read(i), (r.RESULT, b"\x01\x94Transaction not found"))
        self.assertEqual(len(self.sockets), 2)
        first, second = self.sockets
        self.assertEqual(first.request.call_count, 32)
        first.request.assert_called_with("GET", "/tx/"+"1f"*32)
        first.close.assert_called_once()
        second.request.assert_called_once_with("GET", "/tx/"+"20"*32)
        self.assertEqual(self.link.chain_reads, dict(enabled=True,eligible=33,reuse_attempts=31))
        self.assertIsNone(r._chain_batch.get())

    def test_no_cached_negative_or_positive_status(self):
        self.read(tag=b"\x09")
        conn, = self.sockets
        bodies = [b'{"confirmed":false}', b'{"confirmed":true}', b'{"confirmed":false}']
        conn.getresponse.side_effect = [response(body,200) for body in bodies]
        for body in bodies:
            self.assertEqual(self.read(tag=b"\x09"), (r.RESULT, r.HTTP_OK+body))
        self.assertEqual(conn.request.call_count, 4)
        self.assertEqual(self.connect.call_count, 1)

    def test_idle_polls_preserve_socket_until_six_seconds_after_last_read(self):
        with patch.object(r.time, "monotonic", return_value=0) as clock:
            self.read()
            first, = self.sockets
            for second in range(1, 6):
                clock.return_value = second
                self.burst.expire_idle()
                first.close.assert_not_called()
            self.read(1)
            self.assertEqual(first.request.call_count, 2)
            clock.return_value = 6
            self.burst.expire_idle()
            first.close.assert_not_called()
            clock.return_value = 11
            self.burst.expire_idle()
            self.burst.expire_idle()
            first.close.assert_called_once()
            self.assertIsNone(self.burst.conn)
            self.read(2)
            self.assertEqual(len(self.sockets), 2)

    def test_selector_session_and_time_boundaries(self):
        with patch.object(r.time,"monotonic",return_value=3) as clock:
            self.read()
            clock.return_value = 3 + self.burst.IDLE_SECONDS
            self.read()
            self.read(tag=b"\x08")
            r.relay_chain(SimpleNamespace(), b"\x08"+bytes(32), burst=self.burst)
            self.read()
            r.relay_chain(self.link, b"\x04", burst=self.burst)
            self.read()
            self.burst.close()
        self.assertEqual(len(self.sockets),7)
        for sock in self.sockets:
            sock.close.assert_called_once()
        self.assertIsNone(self.burst.conn)

    def test_closed_connection_and_malformed_reply_are_not_retained(self):
        self.read()
        first = self.sockets[0]
        first.getresponse.return_value = response(close=True)
        self.read()
        self.assertIsNone(self.burst.conn)
        self.read()
        second = self.sockets[1]
        second.getresponse.return_value = response(status=503)
        with self.assertRaises(ValueError):
            self.read()
        self.assertIsNone(self.burst.conn)
        self.read()
        self.assertEqual(len(self.sockets),3)
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_stale_read_retried_once_on_new_socket(self):
        self.read()
        self.sockets[0].getresponse.side_effect = r.http.client.RemoteDisconnected()
        self.read(1)
        self.assertEqual(len(self.sockets),2)
        self.sockets[0].close.assert_called_once()
        self.sockets[1].request.assert_called_once_with("GET", "/tx/"+"01"*32)
        self.assertIs(self.burst.conn,self.sockets[1])

    def test_only_tor_gateway_b_can_opt_in(self):
        a = {"environment": dict(SIDE="a", LINK_MODE="hybrid")}
        self.assertTrue(doctor.radio_profile_ok([a,{"environment":ENV}]))
        for changes in [dict(SIDE="a"),dict(BM_EGRESS="direct"),dict(LINK_MODE="direct"),
                        dict(BM_CHAIN_BURST="yes")]:
            with self.assertRaises(ValueError):
                doctor.radio_profile_ok([a,{"environment":dict(ENV,**changes)}])
        del os.environ["BM_CHAIN_BURST"]
        self.burst = r.ChainBurst(self.link)
        self.read()
        self.read()
        self.assertEqual(len(self.sockets),2)
        self.assertIsNone(self.burst.conn)
        self.assertEqual(self.link.chain_reads, dict(enabled=False,eligible=2,reuse_attempts=0))
