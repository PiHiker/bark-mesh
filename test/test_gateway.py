"""Integration checks use disposable TLS identities and a lossy serial substitute."""
import os
from importlib.util import find_spec
from pathlib import Path
import queue
import subprocess
import tempfile
import time
import unittest

from meshlink import (CALL, CHAT, RESULT, ACK_REQUEST, HEADER, WINDOW_ACK, WINDOW_DATA, WIDE_ACK,
                      WIDE_REQUEST, CHUNK, FRAME_BYTES,
                      MeshLink, ReconnectingLink, ack_window)
from protocol import chat_frame, frame

BINARY = Path(os.environ.get("MESH_TLS", "output/mesh-tls")).resolve()


class Serial:
    model = firmware = "test"
    preset = 0

    def __init__(self):
        self.frames = []
        self.events = queue.Queue()

    def ready(self):
        return True

    def send(self, frame):
        self.frames.append(frame)
        # First transmission drops. Duplicate the next frame at each end.
        if len(self.frames) == 1:
            return
        self.peer.events.put((frame, -12, 7, int(time.time())))
        if len(self.frames) == 2:
            self.peer.events.put((frame, -12, 7, int(time.time())))


@unittest.skipUnless(BINARY.is_file(), "build gateway/ into output/mesh-tls first")
class RelayTest(unittest.TestCase):
    def test_208_byte_profile_uses_hybrid_tls_and_shorter_flights(self):
        import meshlink
        from unittest.mock import patch
        with patch.multiple(meshlink,FRAME_BYTES=208,CHUNK=192,SINGLE=161):
            self.pair(window=2)
            self.assertTrue(self.a.connected.wait(5))
            self.assertTrue(self.b.connected.wait(5))
            self.assertEqual(self.b.report()["frame_bytes"],208)
            frames = self.b.radio.frames
            self.assertIn(208,map(len,frames))
            self.assertLessEqual(max(map(len,frames)),208)
            self.drain_acks()
            self.assertEqual(self.a.radio.frames[0][15],0)
            self.assertTrue(any(p[15] & WINDOW_DATA and len(p)>16 for p in frames))
            self.assertTrue(any(p[15] & WINDOW_ACK for p in self.a.radio.frames))
            self.assertLess(sum(len(p)==16 for p in frames+self.a.radio.frames),
                            self.a.next_tx+self.b.next_tx)
            self.a.send("BM1|"+"x"*157)
            self.assertEqual(self.b.events.get(timeout=2)[0],"BM1|"+"x"*157)
            self.assertEqual(self.a.report()["flight"]["total"],1)
            self.a.send("BM1|"+"y"*190)
            self.assertEqual(self.b.events.get(timeout=2)[0],"BM1|"+"y"*190)
            self.assertEqual(self.a.report()["flight"]["total"],2)

    def test_coalesce_queued_tls_records_without_waiting_for_a_tail(self):
        import socket
        from meshlink import wire_block, LIMIT
        read, write = socket.socketpair()
        with read, write:
            read.settimeout(.2)
            def record(n):
                return bytes([23,3,3])+n.to_bytes(2,"big")+bytes(n)
            first, second, last = record(1),record(120),record(300)
            write.sendall(first+second+last[:7])
            self.assertEqual(wire_block(read), first+second)
            write.sendall(last[7:])
            read.settimeout(None)
            self.assertEqual(wire_block(read),last)
            large = record(LIMIT+256)
            write.sendall(large+last)
            self.assertEqual(wire_block(read),large)
            self.assertEqual(wire_block(read),last)
            write.sendall(record(LIMIT+257)[:5])
            with self.assertRaises(ValueError):
                wire_block(read)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        subprocess.run([BINARY, "provision", self.root], check=True)

    def pair(self, wrong=False, relay=True, window=1, piggyback=""):
        first, second = Serial(), Serial()
        first.peer, second.peer = second, first
        root = self.root
        if wrong:
            root = self.root / "other"
            root.mkdir()
            subprocess.run([BINARY, "provision", root], check=True)
        self.b = MeshLink(second, "b", root / "b", BINARY, .08, relay=relay, window=window,
                          piggyback="b" in piggyback)
        self.addCleanup(self.b.close)
        self.a = MeshLink(first, "a", self.root / "a", BINARY, .08, relay=relay, window=window,
                          piggyback="a" in piggyback)
        self.addCleanup(self.a.close)

    def test_closing_link_releases_watches_before_relay_returns(self):
        from unittest.mock import Mock, patch
        from concurrent.futures import Future
        import lnwatch
        with patch.dict(os.environ,BM_MAILBOX_WATCH="1",BM_EGRESS="tor",BM_LIGHTNING_AUTO="1",BM_LIGHTNING="1"):
            self.pair()
            self.assertTrue(self.b.connected.wait(5))
            watch = self.b.subscription
            stream = watch.stream = Mock()
            channel = Mock()
            prefetch = channel.unary_unary.return_value.future.return_value = Future()
            watch.prefetch(stream,channel,b"read",[])
            waits = self.b.ln_waits = lnwatch.Waits(self.b)
            pending = waits.pending[4] = Future()
            self.b.close()
            self.b.close()
            stream.cancel.assert_called_once()
            self.assertTrue(prefetch.cancelled())
            self.assertTrue(pending.cancelled())
            waits.start(channel,lnwatch.START,b"\x0a\x20"+bytes(32),[],b"")
            self.assertEqual(waits.metrics()["started"],0)

    def receipt_pair(self, sides="ab"):
        self.pair(window=4, piggyback=sides)
        for link in (self.a,self.b):
            self.assertTrue(link.connected.wait(5))
            self.assertEqual(link.protocol, 3)
            self.assertEqual(link.piggyback, sides == "ab")
            link.ack_seconds = .6
        self.drain_acks()
        return len(self.a.radio.frames), len(self.b.radio.frames)

    def test_piggyback_requires_both_peers(self):
        for sides in ("a","b"):
            a, b = self.receipt_pair(sides)
            self.a.write(CALL,1,b"request")
            self.assertEqual(self.b.calls.get(timeout=2), (1,b"request"))
            self.drain_acks()
            self.assertEqual(len(self.a.radio.frames)-a,1)
            self.assertEqual(len(self.b.radio.frames)-b,1)
            self.assertEqual(len(self.b.radio.frames[-1]),HEADER.size)
            self.a.close()
            self.b.close()

    def test_piggyback_turns_and_idle_flush(self):
        from meshlink import PIGGYBACK, RESULT
        a, b = self.receipt_pair()
        for i, size in enumerate((25,300,600),1):
            self.a.waiters[i] = queue.Queue(1)
            self.a.write(CALL,i,b"x"*size)
            self.assertEqual(self.b.calls.get(timeout=2), (i,b"x"*size))
            self.b.write(RESULT,i,b"y"*size)
            self.assertEqual(self.a.waiters[i].get(timeout=2),(RESULT,b"y"*size))
        self.drain_acks()
        frames = self.a.radio.frames[a:]+self.b.radio.frames[b:]
        # 1, 2 and 4 fragments per direction. Only the last idle receipt
        # still needs a dedicated packet, down from six without combining.
        self.assertEqual(len(frames),15)
        self.assertEqual(sum(len(p)==HEADER.size for p in frames),1)
        self.assertEqual(sum(bool(p[15]&PIGGYBACK) for p in frames),5)
        self.assertEqual(sum(x.report()["bundled_acks"] for x in (self.a,self.b)),5)

    def test_reply_can_start_before_local_socket_write_returns(self):
        from threading import Event
        from unittest.mock import Mock
        from meshlink import RESULT
        self.receipt_pair()
        wire, emit = self.b.wire, self.b.radio.send
        sent = Event()
        def deliver(data):
            wire.sendall(data)
            if not sent.wait(1):
                raise TimeoutError("Response blocked on local delivery")
        def transmit(frame):
            emit(frame)
            sent.set()
        self.b.wire = Mock(wraps=wire)
        self.b.wire.sendall = deliver
        self.b.radio.send = transmit
        self.a.waiters[1] = queue.Queue(1)
        self.a.write(CALL,1,b"query")
        self.assertEqual(self.b.calls.get(timeout=2),(1,b"query"))
        self.b.write(RESULT,1,b"reply")
        self.assertEqual(self.a.waiters[1].get(timeout=2),(RESULT,b"reply"))
        self.drain_acks()
        self.assertEqual(self.b.bundled_acks,1)

    def test_lost_combined_reply_and_duplicate_never_repeat_the_call(self):
        from meshlink import PIGGYBACK, RESULT
        self.receipt_pair()
        # B can retry its reply before A would probe the original request.
        self.a.ack_seconds = 1.2
        first = self.a.retries
        lost = []
        send = self.b.radio.send
        def drop(packet):
            if packet[15]&PIGGYBACK and not lost:
                lost.append(packet)
                return
            send(packet)
        self.b.radio.send = drop
        self.a.waiters[7] = queue.Queue(1)
        self.a.write(CALL,7,b"once")
        self.assertEqual(self.b.calls.get(timeout=2),(7,b"once"))
        self.b.write(RESULT,7,b"result")
        self.assertEqual(self.a.waiters[7].get(timeout=3),(RESULT,b"result"))
        self.drain_acks()
        self.assertEqual(len(lost),1)
        self.assertIn(lost[0], self.b.radio.frames)
        self.assertEqual(self.a.retries,first)
        send(lost[0])
        self.a.write(CALL,8,b"next")
        self.assertEqual(self.b.calls.get(timeout=2),(8,b"next"))
        self.drain_acks()
        self.assertTrue(self.b.calls.empty() and self.a.waiters[7].empty())

    def test_window_retry_keeps_receipt_on_the_original_fragment(self):
        from meshlink import PIGGYBACK, RESULT
        self.receipt_pair()
        first = self.a.retries
        sent = []
        emit = self.b.radio.send
        def lose_first(frame):
            sent.append(frame)
            if len(sent)>1:
                emit(frame)
        self.b.radio.send = lose_first
        self.a.waiters[3] = queue.Queue(1)
        self.a.write(CALL,3,b"test")
        self.assertEqual(self.b.calls.get(timeout=2),(3,b"test"))
        self.b.write(RESULT,3,b"x"*500)
        self.assertEqual(self.a.waiters[3].get(timeout=2),(RESULT,b"x"*500))
        self.drain_acks()
        self.assertEqual(self.a.retries,first)
        self.assertEqual([bool(p[15]&PIGGYBACK) for p in sent], [True,False,False,True])
        self.assertEqual(HEADER.unpack_from(sent[0])[2],HEADER.unpack_from(sent[-1])[2])

    def test_piggyback_sequence_limit_and_unrelated_ack(self):
        from meshlink import PIGGYBACK
        a, b = self.receipt_pair()
        self.a.next_tx = self.b.next_rx = 65535
        self.a.write(CALL,8,b"last")
        self.assertEqual(self.b.calls.get(timeout=2),(8,b"last"))
        self.b.send("BM1|reply")
        self.assertEqual(self.a.events.get(timeout=2)[0],"BM1|reply")
        self.drain_acks()
        self.assertTrue(self.b.radio.frames[b][15]&PIGGYBACK)
        self.assertEqual(self.a.next_tx,65536)
        self.a.ack.clear()
        self.a._complete_ack(0)
        self.assertFalse(self.a.ack.is_set())
        self.a.write(CALL,9,b"after")
        self.assertEqual(self.b.calls.get(timeout=2),(9,b"after"))
        self.drain_acks()
        self.assertEqual(HEADER.unpack(self.b.radio.frames[-1])[2:],(65536,1))

    def test_tls_negotiates_current_protocol_and_legacy_fallback(self):
        from unittest.mock import patch
        launch = subprocess.Popen
        for older in (None, "a", "b"):
            def helper(args, **kwargs):
                if args[1] == older:
                    kwargs["env"].pop("BARKMESH_PROTOCOL", None)
                return launch(args, **kwargs)
            with self.subTest(older=older), patch.object(subprocess, "Popen", side_effect=helper):
                self.pair()
                self.assertTrue(self.a.connected.wait(5) and self.b.connected.wait(5))
                expected = 2 if older else 3
                self.assertEqual([x.report()["protocol"] for x in (self.a,self.b)], [expected]*2)
                self.assertEqual([x.mailbox_delta for x in (self.a,self.b)], [not older]*2)
                self.a.close()
                self.b.close()

    def test_mailbox_negotiation_keeps_v3_ack_compatibility(self):
        from unittest.mock import patch
        launch = subprocess.Popen
        for older in ("a","b"):
            def helper(args, **kwargs):
                if args[1] == older:
                    kwargs["env"].pop("BARKMESH_MAILBOX_DELTA")
                return launch(args, **kwargs)
            with self.subTest(older=older), patch.object(subprocess, "Popen", side_effect=helper):
                self.receipt_pair()
                for link in (self.a,self.b):
                    self.assertFalse(link.mailbox_delta)
                    self.assertFalse(link.mailbox_compact)
                    self.assertTrue(link.piggyback)
                    link.close()

    def test_compact_mailbox_requires_both_helpers_and_keeps_old_delta(self):
        from unittest.mock import patch
        launch = subprocess.Popen
        for older, sides in ((None,"ab"),(None,""),("a","ab"),("b","ab")):
            def helper(args, **kwargs):
                if args[1] == older:
                    kwargs["env"].pop("BARKMESH_MAILBOX_COMPACT")
                return launch(args, **kwargs)
            with self.subTest(older=older,sides=sides), patch.object(subprocess,"Popen",side_effect=helper):
                self.receipt_pair(sides)
                for link in (self.a,self.b):
                    self.assertTrue(link.mailbox_delta)
                    self.assertEqual(link.mailbox_compact,older is None)
                    link.close()

    def test_direct_wallet_mode_still_requires_tls_and_disallows_relay(self):
        self.pair(relay=False)
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        for link in (self.a, self.b):
            self.assertEqual(link.report()["role"], "direct")
            self.assertFalse(link.mailbox_delta)
            self.assertEqual(link.report()["status"], "hybrid")
            with self.assertRaises(ConnectionError):
                link.call(b"no relay")
        text = chat_frame("c"*32, 1800000000, "direct TLS fixture")
        self.a.send(text)
        self.assertEqual(self.b.events.get(timeout=2)[0], text)
        self.assertFalse(any(text.encode() in f for f in self.a.radio.frames))

    def test_fragmented_handshake_and_chat(self):
        self.pair()
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        for src, dst in ((self.a, self.b), (self.b, self.a)):
            text = "BM1|" + "test-payload-"*15
            src.send(text)
            self.assertEqual(dst.events.get(timeout=2)[0], text)
            self.assertTrue(dst.events.empty())
            self.assertTrue(all(len(frame) <= FRAME_BYTES and b"test-payload" not in frame
                                for frame in src.radio.frames))
        self.assertGreater(self.a.retries, 0)
        print("Fixture handshake and chat", self.a.report())

    def test_long_messages_fit_one_data_fragment(self):
        self.pair()
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))

        def sent():
            return sum(packet[15] == 0 for packet in self.a.radio.frames)

        for text in (frame("R", "a"*32, 75, 1800000000, "tark1"+"q"*126),
                     chat_frame("b"*32, 1800000000, "雪"*36)):
            before = sent()
            self.a.write(CHAT, 0, text.encode("ascii"))
            self.assertEqual(self.b.events.get(timeout=2)[0], text)
            plain = sent()
            self.a.send(text)
            self.assertEqual(self.b.events.get(timeout=2)[0], text)
            self.assertEqual((plain-before, sent()-plain), (2, 1))

    def test_short_offers_and_notices_are_compact_under_tls(self):
        self.pair()
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        for op in "DGS":
            text = frame(op,"a"*32,75,1800000000)
            start = len(self.a.radio.frames)
            self.a.send(text)
            self.assertEqual(self.b.events.get(timeout=2)[0],text)
            sizes = [len(p) for p in self.a.radio.frames[start:] if p[15] == 0]
            self.assertEqual(sizes,[16+9+22+27])

    def test_progress_only_counts_acknowledged_fragments(self):
        self.pair()
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        original = self.a.radio.send
        reports = []

        def intercept(packet):
            if packet[15] == 0:
                status = self.a.report()
                reports.append(status["flight"])
                if len(reports) == 2:  # lose the second data fragment once
                    return
            original(packet)

        self.a.radio.send = intercept
        self.a.send("BM1|"+"z"*190)
        self.assertTrue(self.b.events.get(timeout=2)[0].startswith("BM1|"))
        for _ in range(100):
            if self.a.report()["flight"]["acked"] == 2:
                break
            time.sleep(.01)
        final = self.a.report()["flight"]
        report = self.b.report()
        self.assertEqual((report["rssi"],report["snr"]),(-12,7))
        self.assertGreaterEqual(report["rx_bytes"],report["rx_packets"]*16)
        self.assertEqual([(f["acked"], f["retries"]) for f in reports],
                         [(0, 0), (1, 0), (1, 1)])
        self.assertEqual((final["acked"], final["total"], final["retries"]), (2, 2, 1))
        self.assertEqual(set(final), {"acked", "total", "retries", "at"})

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_large_mailbox_spans_tls_records_and_echoes_a_short_reference(self):
        from random import Random
        from unittest.mock import patch
        import arkrelay as r
        import grpc
        from test_packing import PackingTests
        raw, registration = PackingTests.mailbox(Random(21).randbytes(96450))
        opts = (("grpc.max_receive_message_length",131072),("grpc.max_send_message_length",131072))
        seen = []
        def rpc(method):
            def invoke(payload, **kwargs):
                seen.append((method,payload))
                return raw if method==r.READ else b""
            return invoke
        with patch("meshlink.RPC_LIMIT",131072), patch.object(r,"RPC_LIMIT",131072), \
                patch.object(r,"LOCAL_OPTIONS",opts), patch.object(grpc,"secure_channel") as upstream, \
                patch.object(r,"checked_host",return_value="fixture.invalid"):
            upstream.return_value.__enter__.return_value.unary_unary.side_effect = rpc
            a, _, _ = self.managed_pair(r.attach,window=4)
            server, chain = r.start(a,0,0)
            self.addCleanup(server.stop,0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            meta = (("x-user-agent","barkd/0.9.3"),("pver","6"))
            with grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}") as c:
                self.assertEqual(c.unary_unary(r.READ)(b"request",metadata=meta,timeout=15),raw)
                before = a.current.next_tx
                c.unary_unary(r.REGISTRATIONS[0])(registration,metadata=meta,timeout=10)
                self.assertEqual(a.current.next_tx-before,1)
            self.assertEqual(seen,[(r.READ,b"request"),(r.REGISTRATIONS[0],registration)])

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_registration_and_mailbox_reconstruct_originals(self):
        from unittest.mock import patch
        import arkrelay
        import grpc
        observed = []
        from test_packing import PackingTests
        mailbox, output = PackingTests.mailbox(bytes(range(256))*12)
        before, after = PackingTests.related_outputs()

        def rpc(method):
            def invoke(payload, **kwargs):
                observed.append((method, payload))
                return mailbox if method == arkrelay.READ else b""
            return invoke

        # Only the external Signet RPC endpoint is replaced.
        with patch.object(grpc, "secure_channel") as upstream, patch.object(
                arkrelay, "checked_host", return_value="fixture.invalid"):
            upstream.return_value.__enter__.return_value.unary_unary.side_effect = rpc
            a, _, paired = self.managed_pair(arkrelay.attach)
            server, chain = arkrelay.start(a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            meta = (("x-user-agent","barkd/0.9.3"), ("pver","6"))
            prefix = bytes(range(256))*10
            registration = prefix + b"a"*400 + prefix + b"b"*400
            delivery = b"m"*40 + prefix + b"a"*400
            inputs = [(arkrelay.REGISTRATIONS[0], registration), (arkrelay.POST, delivery),
                      (arkrelay.REGISTRATIONS[0], before), (arkrelay.REGISTRATIONS[0], after),
                      (arkrelay.READ, bytes(range(152))),
                      *((m, bytes(range(180))) for m in arkrelay.ROUND_METHODS),
                      (arkrelay.REGISTRATIONS[0], output)]
            def sent_packets():
                # Count actual data fragments from the TLS helper, excluding ACKs.
                return sum(frame[15] == 0 for frame in a.current.radio.frames)

            with grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}") as c:
                for method, payload in inputs:
                    start = sent_packets()
                    self.assertEqual(c.unary_unary(method)(payload, metadata=meta, timeout=5),
                                     mailbox if method == arkrelay.READ else b"")
                    if payload == after:
                        hot = sent_packets() - start
                    if method == arkrelay.READ:
                        self.assertEqual(sent_packets()-start, 1)
                # Keep the local RPC socket open across a complete re-pair.
                # A stale registration reference would fail at the new gateway.
                a.current.close()
                paired(1)
                self.assertEqual(c.unary_unary(method)(payload, metadata=meta, timeout=5), b"")
                start = sent_packets()
                self.assertEqual(c.unary_unary(method)(after, metadata=meta, timeout=5), b"")
                cold = sent_packets() - start
                print("Synthetic TLS registration packets without/with history", cold, hot)
                self.assertEqual(hot, 4)
                self.assertLess(hot, cold)
            self.assertEqual(observed, inputs + [inputs[-1], (method, after)])

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_split_registration_uses_one_hybrid_tls_data_packet(self):
        import arkrelay as relay
        import meshlink
        from test_packing import PackingTests
        from unittest.mock import patch
        before, after = PackingTests.boundary_outputs(85)
        a, b = relay.RecentRegistrations(), relay.RecentRegistrations()
        a.remember(before)
        b.remember(before)
        meta = {"x-user-agent":"barkd/0.9.3", "pver":"6"}
        method = relay.REGISTRATIONS[0]
        with patch.multiple(meshlink,FRAME_BYTES=208,CHUNK=192,SINGLE=161), \
                patch.object(relay,"CHUNK",192):
            self.receipt_pair()
            def encode():
                return relay.encode(method,after,meta,a,protocol=self.a.protocol,compact=True)
            with patch.object(relay,"split_blocks",lambda data, packed, *args: packed):
                prior = encode()
            for expected, request in ((2,prior),(1,encode())):
                start = self.a.next_tx
                self.a.write(CALL, expected, request)
                ident, received = self.b.calls.get(timeout=3)
                self.drain_acks()
                self.assertEqual(self.a.next_tx-start, expected)
                self.assertEqual(ident, expected)
                self.assertEqual(relay.decode(received,b,protocol=self.b.protocol)[:2],(method,after))

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_warm_mailbox_over_negotiated_link_preserves_one_ark_call(self):
        import arkrelay as relay
        import grpc
        import meshlink
        from test_packing import PackingTests
        from unittest.mock import Mock, patch
        from vtxocache import Outputs
        old, new = PackingTests.related_outputs()
        reply, _ = PackingTests.mailbox(Outputs.FromString(new).vtxos[0])
        meta = {"x-user-agent":"barkd/0.9.3", "pver":"6"}
        query = bytes(152)
        context = Mock()
        context.invocation_metadata.return_value = list(meta.items())
        with patch.multiple(meshlink, FRAME_BYTES=208, CHUNK=192, SINGLE=161), \
                patch.object(relay, "CHUNK", 192), patch.object(grpc, "secure_channel") as channel, \
                patch.object(relay, "checked_host", return_value="fixture.invalid"):
            self.receipt_pair()
            self.assertTrue(self.a.mailbox_delta and self.b.mailbox_delta)
            rpc = channel.return_value.__enter__.return_value.unary_unary.return_value
            rpc.side_effect = [b"", reply, reply]
            relay.attach(self.b)
            handler = relay.LocalArk(self.a)
            register = handler.service(Mock(method=relay.REGISTRATIONS[0])).unary_unary
            read = handler.service(Mock(method=relay.READ)).unary_unary
            self.assertEqual(register(old, context), b"")
            self.drain_acks()
            for count in (4, 16):
                start = self.a.next_tx, self.b.next_tx
                self.assertEqual(read(query, context), reply)
                self.drain_acks()
                self.assertEqual((self.a.next_tx-start[0], self.b.next_tx-start[1]), (1, count))
                handler.recent.remember(new)  # Only one side has it. Fall back.
            stats = self.a.report()["mailbox_compression"]
            self.assertEqual(sum(stats["methods"].values()), 2)
            self.assertEqual(stats["raw_bytes"], len(reply))
            self.assertIn(stats["last"], ("raw", "deflate", "lzma2"))
            self.assertEqual([c.args[0] for c in rpc.call_args_list], [old, query, query])
            self.assertEqual(dict(rpc.call_args.kwargs["metadata"]), meta)
            context.abort.assert_not_called()

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_gateway_cache_miss_sends_two_status_packets_with_v3(self):
        from unittest.mock import patch
        import arkrelay as relay
        import grpc
        self.pair()
        self.assertTrue(self.a.connected.wait(5) and self.b.connected.wait(5))
        self.drain_acks()
        old = b"y"*3072
        reply = bytes(range(256))*12
        meta = {"x-user-agent":"barkd/0.9.3", "pver":"6"}
        query = bytes(98)
        msg = relay.compact_rpc(relay.encode(relay.ROUND_STATUS, query, meta))
        request, prior = relay.conditional_status(msg, old)
        self.assertEqual(prior, old)
        with patch.object(grpc, "secure_channel") as channel, patch.object(
                relay, "checked_host", return_value="fixture.invalid"):
            rpc = channel.return_value.__enter__.return_value.unary_unary.return_value
            rpc.return_value = reply
            relay.attach(self.b)
            start = self.b.next_tx
            op, data = self.a.call(request, timeout=3)
            self.drain_acks()
            self.assertEqual(self.b.next_tx-start, 2)
            self.assertEqual(relay.restore_status(op, data, prior, protocol=self.a.protocol), reply)
            self.assertEqual(rpc.call_count, 1)
            self.assertEqual(rpc.call_args.args[0], query)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_status_always_polls_and_reduces_repeated_radio_reply(self):
        from unittest.mock import patch
        import arkrelay as relay
        import grpc
        response = bytes(range(256))*12
        answers = [response, response, response[:-1]+b"z", response]
        with patch.object(grpc, "secure_channel") as channel, patch.object(
                relay, "checked_host", return_value="fixture.invalid"):
            rpc = channel.return_value.__enter__.return_value.unary_unary.return_value
            a, b, paired = self.managed_pair(relay.attach)
            server, chain = relay.start(a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            meta = (("x-user-agent","barkd/0.9.3"), ("pver","6"))
            def packets():
                return sum(f[15] == 0 for f in b.current.radio.frames)
            counts = []
            def answer(*args, **kwargs):
                report = a.report()
                self.assertEqual(report["stage"],"renew")
                self.assertIsInstance(report["stage_since"],int)
                return answers[len(counts)]
            rpc.side_effect = answer
            with grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}") as c:
                for i, expected in enumerate(answers):
                    if i == 3:
                        a.current.close()
                        paired(1)
                    start = packets()
                    query = bytes(99) + bytes([i])
                    result = c.unary_unary(relay.ROUND_STATUS)(query, metadata=meta, timeout=5)
                    self.assertEqual(result, expected)
                    self.assertEqual(rpc.call_args.args[0], query)
                    self.assertIsNone(a.report()["stage_since"])
                    counts.append(packets()-start)
            self.assertEqual(rpc.call_count, 4)
            print("Synthetic round response data packets", counts)
            # The TLS helper may split a cold response across multiple records.
            self.assertEqual(counts[1], 1)
            self.assertEqual(counts[2], 1)
            for i in (0, 3):
                self.assertGreaterEqual(counts[i], relay.fragments(len(relay.pack_fresh(response))))
                self.assertLess(counts[i], relay.fragments(len(response)))

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_mesh_request_gateway_payment_and_receipt_after_reconnect(self):
        self.request_flow("signet")

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_simulated_mainnet_request_requires_confirmation_after_disconnect(self):
        from unittest.mock import patch
        with patch.dict(os.environ,BM_NETWORK="mainnet"):
            self.request_flow("mainnet")

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_grouped_mainnet_mailbox_after_reconnecting(self):
        from unittest.mock import patch
        with patch.dict(os.environ,BM_NETWORK="mainnet"):
            self.request_flow("mainnet", window=4)

    def request_flow(self, network, window=1):
        """Real encrypted request and mailbox path, simulated Bark and Ark."""
        from random import Random
        from unittest.mock import patch
        import arkrelay as relay
        from bark import Bark
        from engine import Engine
        import grpc
        from station import demo_command
        from test_packing import PackingTests

        mainnet = network == "mainnet"
        address = ("ark1" if mainnet else "tark1") + "q"*126
        destination = dict(type="ark", value=address)
        sends, reads = [], []
        mailbox, _ = PackingTests.mailbox(Random(7).randbytes(620))

        def rpc(method):
            def answer(payload, **kwargs):
                reads.append((method, payload))
                return mailbox
            return answer

        with patch.object(grpc, "secure_channel") as upstream, patch.object(
                relay, "checked_host", return_value="fixture.invalid"):
            upstream.return_value.__enter__.return_value.unary_unary.side_effect = rpc
            a, b, paired = self.managed_pair(relay.attach, window=window)
            server, chain = relay.start(a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            client = grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}")
            self.addCleanup(client.close)

            def wallet(incoming):
                def call(path, body=None):
                    if path == "wallet/ark-info":
                        return {"network":"bitcoin" if mainnet else "signet"}
                    if path == "wallet/addresses/next" and incoming:
                        return {"address":address}
                    if path == "wallet/sync/mailbox" and incoming:
                        meta = (("x-user-agent","barkd/0.9.3"), ("pver","6"))
                        body = client.unary_unary(relay.READ)(b"mailbox", metadata=meta, timeout=5)
                        self.assertEqual(body, mailbox)
                        return {"checkpoint":len(reads)}
                    if path == "wallet/parse-destination" and not incoming:
                        self.assertEqual(body, {"destination":address})
                        return {"options":[dict(kind="ark", errors=[])]}
                    if path == "wallet/balance" and not incoming:
                        return {"spendable_sat":100}
                    if path == "wallet/send" and not incoming:
                        sends.append(body)
                        return {"movement_id":2}
                    if path == "history?type=ark&value=" + address:
                        if not incoming and not sends:
                            return []
                        # A notification with a different amount is insufficient.
                        amount = 41 if incoming and len(reads) < 2 else 42
                        key = "received_on" if incoming else "sent_to"
                        return [{"id":3 if incoming else 2, "status":"successful",
                                 key:[dict(destination=destination, amount_sat=amount)]}]
                    self.fail("Unexpected fixture call " + path)
                w = Bark()
                w.call = call
                return w

            requester = Engine(":memory:", wallet(True), a)
            payer = Engine(":memory:", wallet(False), b, gateway=True)
            self.addCleanup(requester.db.close)
            self.addCleanup(payer.db.close)
            frames = a.current.radio.frames
            start = len(frames)
            ref = demo_command(requester, dict(action="request", value=42, network=network, nonce="1"*32))["id"]
            request = b.events.get(timeout=2)
            payer.receive(*request)
            self.assertEqual(sum(packet[15] == 0 for packet in frames[start:]), 1)
            self.assertFalse(any(address.encode() in packet for packet in frames[start:]))
            self.assertFalse(sends)
            self.assertEqual(payer.get(ref)["state"], "review")
            with patch.object(b, "ready", return_value=False):
                approval = dict(action="approve", value=ref, nonce="2"*32,network=network)
                if mainnet:
                    with self.assertRaisesRegex(ValueError,"Confirm real bitcoin"):
                        demo_command(payer,approval)
                    self.assertFalse(sends)
                    approval["confirm"] = "MAINNET"
                demo_command(payer,approval)
            self.assertEqual(payer.get(ref)["state"], "sent")
            self.assertFalse(reads)
            a.current.close()
            paired(1)
            replies = b.current.radio.frames
            first = len(replies)
            payer.flush_notice()
            requester.receive(*a.events.get(timeout=2))
            self.assertEqual(requester.get(ref)["state"], "requested")
            demo_command(requester, dict(action="check-receipt", value=ref, network=network, nonce="3"*32))
            self.assertEqual(requester.get(ref)["state"], "received")
            self.assertEqual(reads, [(relay.READ, b"mailbox")]*2)
            grouped = [p for p in replies[first:] if p[15] & WINDOW_DATA and len(p) > HEADER.size]
            self.assertEqual(len(grouped), 8 if window == 4 else 0)
            payer.receive(*request)
            with self.assertRaises(ValueError):
                demo_command(payer, dict(approval, nonce="4"*32))
            self.assertEqual(sends, [dict(destination=address, amount_sat=42, method="ark")])

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_pay_both_ways_while_scheduled_then_reconcile_change_over_radio(self):
        """Real paired TLS and radio queues with simulated wallet and upstream."""
        import json
        import grpc
        from unittest.mock import patch
        from engine import Engine
        from preview import Wallet
        from renewal import Renewal
        import arkrelay as relay

        clock = [int(time.time())]
        ledger, plans, held, movements = [], [], [], []
        current = ["original"]
        def rpc(method):
            def answer(payload, **kwargs):
                self.assertEqual(method, relay.ARK+"SubmitRoundParticipation")
                plans.append(json.loads(payload))
                return b"accepted"
            return answer

        with patch.dict(os.environ, SIDE="a", LINK_MODE="hybrid", BM_NETWORK="signet"), patch.object(
                grpc, "secure_channel") as upstream, patch.object(
                relay, "checked_host", return_value="fixture.invalid"):
            upstream.return_value.__enter__.return_value.unary_unary.side_effect = rpc
            a, b, paired = self.managed_pair(relay.attach, window=4)
            server, chain = relay.start(a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            client = grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}")
            self.addCleanup(client.close)
            wa, wb = Wallet("a", ledger), Wallet("c", ledger)
            wa.initialized = True
            def rest(path, body=None):
                if path == "wallet/refresh/delegated/vtxos":
                    meta = (("x-user-agent","barkd/0.9.3"), ("pver","6"))
                    result = client.unary_unary(relay.ARK+"SubmitRoundParticipation")(
                        json.dumps(body).encode(), metadata=meta, timeout=5)
                    self.assertEqual(result, b"accepted")
                    held.append(dict(id=len(plans), scheduled_height=body["height"],
                                     participation=dict(inputs=body["vtxos"]),
                                     state="delegated-pending", status=dict(status="pending")))
                    return held[-1]
                coins = [dict(id=current[0], amount_sat=wa.balance(), expiry_height=200,
                              state={"type":"spendable"})]
                return {"bitcoin/tip":dict(tip_height=100), "wallet/vtxos":coins,
                        "wallet/rounds":held, "history":movements}[path]
            wa.call = rest
            ea = Engine(":memory:",wa,a,lambda:clock[0])
            eb = Engine(":memory:",wb,b,lambda:clock[0],gateway=True)
            self.addCleanup(ea.db.close)
            self.addCleanup(eb.db.close)
            ea.renewal = job = Renewal(ea, automatic=True)
            self.assertTrue(job.tick())
            self.assertEqual(job.report()["state"], "scheduled")
            def payment(payer, receiver, amount):
                ref = payer.start("send", amount)
                receiver.receive(*receiver.radio.events.get(timeout=3))
                payer.receive(*payer.radio.events.get(timeout=3))
                receiver.receive(*receiver.radio.events.get(timeout=3))
                self.assertEqual(payer.get(ref)["state"], "sent")
                self.assertEqual(receiver.get(ref)["state"], "received")
            payment(ea, eb, 11)
            self.assertEqual((wa.balance(),wb.balance()),(989,1011))
            held.clear()
            current[0] = "change"
            movements.append(dict(status="successful",subsystem=dict(name="bark.arkoor",kind="send"),
                                  input_vtxos=["original"]))
            a.current.close()
            paired(1)
            payment(eb, ea, 7)
            self.assertEqual((wa.balance(),wb.balance()),(996,1004))
            clock[0] += 301
            self.assertTrue(job.tick())
            self.assertEqual(job.report()["state"], "changed")
            clock[0] += 301
            self.assertTrue(job.tick())
            self.assertEqual(job.report()["state"], "scheduled")
            self.assertEqual(plans,[{"vtxos":["original"],"height":176},
                                    {"vtxos":["change"],"height":176}])
            self.assertEqual(len(ledger),2)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_renewal_across_a_new_tls_session(self):
        self.renewal_flow("signet")

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_simulated_mainnet_renewal_waits_for_approval_and_confirmation(self):
        from unittest.mock import patch
        with patch.dict(os.environ,BM_NETWORK="mainnet"):
            self.renewal_flow("mainnet")

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_grouped_mainnet_renewal_across_a_new_tls_session(self):
        from unittest.mock import patch
        with patch.dict(os.environ,BM_NETWORK="mainnet"):
            self.renewal_flow("mainnet", window=4)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_scheduled_refresh_recovers_lost_submission_through_new_tls_session(self):
        from unittest.mock import patch
        with patch.dict(os.environ, BM_NETWORK="signet", SIDE="a", LINK_MODE="hybrid"):
            self.renewal_flow("signet", window=4, automatic=True)

    def renewal_flow(self, network, window=1, automatic=False):
        """Simulate Bark and Ark around the real journal and radio relay."""
        import http.client
        import json
        from test_packing import funding_fixture
        from unittest.mock import patch, Mock
        from bark import Bark
        from engine import Engine
        from renewal import Renewal
        from station import command
        import arkrelay as relay
        import grpc

        calls = []
        def rpc(method):
            def answer(payload, **kwargs):
                calls.append(method)
                return b"simulated"
            return answer

        funding_path, _ = funding_fixture()
        confirmed = submitted = False
        tip = 105
        def esplora(path):
            if path == b"/blocks/tip/height":
                return relay.HTTP_OK + str(tip).encode()
            if path == b"/block-height/100":
                return relay.HTTP_OK + json.loads(funding_fixture(True)[1])["status"]["block_hash"].encode()
            self.assertEqual(path, funding_path)
            return relay.HTTP_OK + funding_fixture(confirmed)[1]

        def read(path):
            conn = http.client.HTTPConnection("127.0.0.1", chain.server_port, timeout=5)
            try:
                conn.request("GET", path.decode())
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                return json.loads(response.read())
            finally:
                conn.close()

        with patch.object(grpc, "secure_channel") as upstream, patch.object(
                relay, "checked_host", return_value="fixture.invalid"), patch.object(
                relay, "chain_get", side_effect=esplora) as chain_reads:
            upstream.return_value.__enter__.return_value.unary_unary.side_effect = rpc
            a, b, paired = self.managed_pair(relay.attach, window=window)
            server, chain = relay.start(a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            with grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}") as client:
                def request(method):
                    meta = (("x-user-agent","barkd/0.9.3"), ("pver","6"))
                    return client.unary_unary(relay.ARK+method)(b"fixture", metadata=meta, timeout=5)

                finished = False
                def simulated_bark(path, body=None):
                    nonlocal finished, submitted
                    if path == "wallet/refresh/delegated/vtxos":
                        expected = {"vtxos":["old"]}
                        if automatic:
                            expected["height"] = 136
                        self.assertEqual(body, expected)
                        request("SubmitRoundParticipation")
                        submitted = True
                        raise TimeoutError("Lost local reply after submission")
                    if path == "wallet/rounds":
                        if not submitted:
                            return []
                        if automatic and tip < 136:
                            return [dict(id=1, participation={"inputs":["old"]}, state="delegated-pending",
                                         scheduled_height=136, status={"status":"pending"})]
                        self.assertEqual(request("RoundParticipationStatus"), b"simulated")
                        # Bark uses get_tx_info, which reads /tx/<id>, before forfeiting.
                        frames = b.current.radio.frames
                        start = len(frames)
                        status = read(funding_path)["status"]
                        packets = [p for p in frames[start:] if len(p) > HEADER.size]
                        # The fresh height and block ID share the confirmed reply.
                        self.assertEqual(len(packets), 1 if status["confirmed"] else 3)
                        self.assertEqual(any(p[15] & WINDOW_DATA for p in packets),
                                         window == 4 and not status["confirmed"])
                        if not status["confirmed"]:
                            return [dict(participation={"inputs":["old"]}, state="awaiting-confirmations",
                                         status={"status":"unconfirmed"})]
                        for method in ("RequestLeafVtxoCosign", "RequestForfeitNonces", "ForfeitVtxos"):
                            self.assertEqual(request(method), b"simulated")
                        finished = True
                        return []
                    if path == "bitcoin/tip":
                        return {"tip_height":read(b"/blocks/tip/height")}
                    movement = dict(status="successful", subsystem=dict(name="bark.round", kind="refresh"),
                                    input_vtxos=["old"], output_vtxos=["new"])
                    return {"wallet/ark-info":{"network":"bitcoin" if network=="mainnet" else "signet"},
                            "wallet/vtxos":[dict(id="new" if finished else "old", amount_sat=500,
                                                 expiry_height=600 if finished else 160,
                                                 state={"type":"spendable"})],
                            "history":[movement] if finished else []}[path]

                wallet = Bark()
                wallet.call = Mock(side_effect=simulated_bark)
                engine = Engine(":memory:", wallet, a)
                self.addCleanup(engine.db.close)
                wallet.initialized = True
                engine.renewal = job = Renewal(engine, automatic=automatic)
                args = ["refresh","--delegate-all"]
                if network == "mainnet":
                    with self.assertRaisesRegex(ValueError,"confirm-mainnet"):
                        command(engine,args)
                    self.assertFalse(calls)
                    args.append("--confirm-mainnet")
                if automatic:
                    self.assertTrue(job.tick())
                    self.assertEqual(job.report()["state"], "review")
                else:
                    self.assertEqual(command(engine,args)["state"], "review")
                a.current.close()
                paired(1)
                if automatic:
                    self.assertEqual(job.poll()["state"], "scheduled")
                    self.assertEqual(job.report()["scheduled_height"],136)
                    tip = 136
                self.assertEqual(job.poll()["state"], "pending")
                self.assertNotIn(relay.ARK+"ForfeitVtxos", calls)
                confirmed = True
                self.assertEqual(job.poll()["state"], "renewed")
                self.assertEqual(job.report()["new_expiry"], 600)
                height_path = b"/blocks/tip/height"
                expected_reads = [height_path, funding_path, funding_path,
                                  height_path, b"/block-height/100", height_path]
                if automatic:
                    expected_reads[1:2] = [height_path, funding_path, height_path]
                self.assertEqual([c.args[0] for c in chain_reads.call_args_list],expected_reads)
                self.assertEqual(calls.count(relay.ARK+"SubmitRoundParticipation"), 1)

    def test_wrong_peer_fails_closed(self):
        self.pair(wrong=True)
        self.assertTrue(self.a.stopped.wait(4))
        self.assertFalse(self.b.ready())
        with self.assertRaises(ConnectionError):
            self.a.send("BM1|test")

    def window_pair(self, width):
        self.pair(window=width)
        for link in self.a, self.b:
            self.assertTrue(link.connected.wait(5))
            self.assertEqual(link.report()["ack_window"], width)
            ops = [p[15] for p in link.radio.frames]
            if FRAME_BYTES >= 208 and width > 1:
                # Each direction can finish a flight with a smaller group.
                data = {WINDOW_DATA | ((n-1)<<2) | i | flag for n in range(2,width+1)
                        for i in range(n) for flag in (0, ACK_REQUEST)}
                acks = {WINDOW_ACK | ((n-1)<<4) | bits for n in range(2,width+1)
                        for bits in range(1, 1<<n)}
                self.assertTrue(set(ops) <= {0, 1} | data | acks)
                self.assertTrue(any(op in data and (op >> 2 & 3)+1 == width for op in ops))
            else:
                self.assertTrue(all(op in (0, 1) for op in ops))
        self.drain_acks()

    def test_wide_window_selective_retry_and_exact_delivery(self):
        self.pair(window=16)
        for link in (self.a, self.b):
            self.assertTrue(link.connected.wait(5))
            self.assertTrue(link.wide)
            self.assertEqual(link.report()["ack_window"], 16)
        self.drain_acks()
        start = self.a.next_tx
        retries = self.a.retries
        send = self.a.radio.send
        dropped = []

        def lose_one(packet):
            _, _, seq, op = HEADER.unpack_from(packet)
            if 4 <= (op & ~WIDE_REQUEST) <= 15 and seq == start+2 and not dropped:
                dropped.append(packet)
                return
            send(packet)

        self.a.radio.send = lose_one
        request = b"w"*2900
        self.a.write(CALL, 11, request)
        self.assertEqual(self.b.calls.get(timeout=4), (11, request))
        self.drain_acks()
        self.assertGreaterEqual(self.a.next_tx-start, 5)
        self.assertEqual(len(dropped), 1)
        self.assertEqual(self.a.retries-retries, 1)
        self.assertTrue(any(p[15] == WIDE_ACK and len(p) == HEADER.size+2
                            for p in self.b.radio.frames))

    def stage_wide_burst(self):
        # Go can emit this message as multiple TLS records. The local socket
        # sometimes drains after just seven packets. These two tests require
        # one 16-packet flight to exercise a specific ACK bitmap and deadline.
        from unittest.mock import patch
        emit = MeshLink._record
        buffered = bytearray()
        armed = False

        def collect(link, record):
            nonlocal armed
            if not armed or link is not self.a:
                return emit(link, record)
            buffered.extend(record)
            if len(buffered) > 15*CHUNK:
                armed = False
                emit(link, bytes(buffered))

        self.enterContext(patch.object(MeshLink, "_record", collect))
        self.pair(window=16)
        for link in (self.a,self.b):
            self.assertTrue(link.connected.wait(5) and link.wide)
        self.drain_acks()
        armed = True

    def test_long_fast_wide_burst_allows_queue_drain(self):
        import threading
        self.stage_wide_burst()
        send = self.b.radio.send
        self.a.ack_seconds = .1
        self.a.preset = 0
        delayed = []

        def slow_ack(packet):
            if HEADER.unpack_from(packet)[3] == WIDE_ACK and not delayed:
                timer = threading.Timer(.26, send, args=(packet,))
                delayed.append(timer)
                self.addCleanup(timer.cancel)
                timer.start()
            else:
                send(packet)

        self.b.radio.send = slow_ack
        retries = self.a.retries
        request = b"q"*(15*CHUNK)
        self.a.write(CALL, 7, request)
        self.assertEqual(self.b.calls.get(timeout=2), (7,request))
        self.drain_acks()
        self.assertTrue(delayed)
        self.assertEqual(self.a.retries, retries)

    def test_wide_probe_after_lost_gap_repair_ack(self):
        self.stage_wide_burst()
        start = self.a.next_tx
        data, receipts = [], []
        send_data, send_ack = self.a.radio.send, self.b.radio.send

        def lose_third(packet):
            seq = HEADER.unpack_from(packet)[2]
            data.append(seq-start)
            if seq != start+2 or data.count(2) > 1:
                send_data(packet)

        def lose_completion(packet):
            if HEADER.unpack_from(packet)[3] == WIDE_ACK:
                receipts.append(int.from_bytes(packet[HEADER.size:], "big"))
                if len(receipts) == 2:
                    return
            send_ack(packet)

        self.a.radio.send, self.b.radio.send = lose_third, lose_completion
        request = b"q"*(15*CHUNK)
        self.a.write(CALL, 7, request)
        self.assertEqual(self.b.calls.get(timeout=2), (7, request))
        self.wait_sent(self.a, start+16)
        self.assertEqual(data, list(range(16))+[2, 2])
        self.assertEqual(receipts, [0xfffb, 0xffff, 0xffff])
        self.assertTrue(self.b.calls.empty() and self.a.ready() and self.b.ready())

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_restart_proof_inventory_and_one_sided_loss(self):
        from unittest.mock import Mock, patch
        from random import Random
        import arkrelay as r
        import grpc
        from test_packing import PackingTests
        rng = Random(736)
        data = rng.randbytes(5100)
        _, registration = PackingTests.mailbox(data)
        seen = []
        def upstream(method):
            def invoke(payload, **kwargs):
                seen.append((method, payload))
                return b""
            return invoke
        with patch.dict(os.environ, BM_PROOF_CACHE="1", BM_SLIM_HEADER="1"), \
                patch("proofstore.ROOT", self.root), patch.object(grpc,"secure_channel") as server, \
                patch.object(r,"checked_host",return_value="fixture.invalid"):
            server.return_value.__enter__.return_value.unary_unary.side_effect = upstream
            for mode in ("cold", "hit", "lost", "missing-a"):
                if mode == "lost":
                    (self.root/"proofs-v1-signet-b.bin").unlink()
                if mode == "missing-a":
                    (self.root/"proofs-v1-signet-a.bin").unlink()
                self.pair(window=16)
                for link in (self.a,self.b):
                    self.assertTrue(link.connected.wait(5))
                    link.ack_seconds = .5
                self.drain_acks()
                r.attach(self.b)
                handler = r.LocalArk(self.a)
                ctx = Mock()
                ctx.invocation_metadata.return_value = (("x-user-agent","barkd/0.9.3"),("pver","6"))
                rpc = handler.service(Mock(method=r.REGISTRATIONS[0])).unary_unary
                before = self.a.next_tx
                with patch.object(self.a, "call", wraps=self.a.call) as calls:
                    self.assertEqual(rpc(registration,ctx),b"")
                self.drain_acks()
                requests = [call.args[0] for call in calls.call_args_list]
                self.assertEqual(len(requests),1+int(mode in ("hit","lost")))
                if mode == "hit":
                    self.assertEqual(self.a.next_tx-before,2)  # inventory plus registration
                    self.assertEqual(len(requests[-1]),35)
                elif mode == "cold":
                    cold = requests[-1]
                    self.assertGreater(self.a.next_tx-before,20)
                else:
                    # TLS record splits can change the number of cold frames.
                    self.assertEqual(requests[-1],cold)
                self.a.close()
                self.b.close()
        self.assertEqual(seen,[(r.REGISTRATIONS[0],registration)]*4)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_signet_lightning_long_poll_wakes_over_link(self):
        self.lightning_wait("signet","1")

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_mainnet_lightning_receive_only_over_link(self):
        self.lightning_wait("mainnet","receive")

    def lightning_wait(self,chain,mode):
        import grpc, arkrelay as r, lnwatch
        from concurrent.futures import Future
        from unittest.mock import Mock, patch
        ctx = Mock()
        meta = [("x-user-agent","barkd/0.9.3"),("pver","6")]
        ctx.invocation_metadata.return_value = tuple(meta)
        with patch.dict(os.environ,BM_NETWORK=chain,LINK_MODE="hybrid",BM_LIGHTNING="1",BM_EGRESS="tor",BM_LIGHTNING_AUTO=mode), patch.object(
                grpc,"secure_channel") as server, patch.object(r,"checked_host",return_value="fixture.invalid"):
            self.pair(window=4)
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
            channel = server.return_value.__enter__.return_value
            r.attach(self.b)
            handler = r.LocalArk(self.a)
            for i,method in enumerate((lnwatch.START,lnwatch.CHECK)):
                key = bytes([i])*32
                request = b"\x0a\x20"+key
                wait = Future()
                rpc = channel.unary_unary.return_value
                rpc.return_value = b"invoice" if not i else b"\x0a\x00"
                rpc.future.return_value = wait
                fn = handler.service(Mock(method=method)).unary_unary
                if mode=="receive":
                    self.assertEqual(fn(request,ctx),rpc.return_value)
                    if i:
                        self.assertEqual(rpc.future.call_count,2)
                        self.assertEqual(self.b.ln_waits.metrics()["started"],1)
                        continue
                    rpc.future.assert_not_called()
                    lnwatch.issuing.set()
                try:
                    self.assertEqual(fn(request,ctx),rpc.return_value)
                finally:
                    lnwatch.issuing.clear()
                channel.unary_unary.assert_called_with(lnwatch.RECEIVE if not i else method)
                rpc.future.assert_called_with(request+b"\x10\x01",metadata=meta,timeout=900)
                self.assertTrue(self.a.ln_ready.empty())
                if mode=="receive":
                    error = RuntimeError()
                    error.code = Mock(return_value=grpc.StatusCode.UNAVAILABLE)
                    retry = rpc.future.return_value = Future()
                    wait.set_exception(error)
                    self.assertEqual(self.b.ln_waits.metrics()["retries"],1)
                    self.assertTrue(self.a.ln_ready.empty())
                    wait = retry
                wait.set_result(b"private")
                self.assertEqual(self.a.ln_ready.get(timeout=4),lnwatch.token(key))
                self.assertEqual(self.a.report()["lightning_notices"],i+1)
                counts = self.b.report()["lightning_waits"]
                self.assertEqual((counts["started"],counts["completed"],counts["active"]),(i+1,i+1,0))

    def test_lightning_unary_calls_are_opt_in_and_uncached(self):
        import grpc
        import arkrelay as r
        from unittest.mock import Mock, patch
        ctx = Mock()
        meta = {"x-user-agent":"barkd/0.9.3","pver":"6"}
        ctx.invocation_metadata.return_value = tuple(meta.items())
        method = r.LIGHTNING[0]
        with patch.dict(os.environ, BM_LIGHTNING="1", BM_EGRESS="tor"), \
                patch.object(grpc,"secure_channel") as server, \
                patch.object(r,"checked_host",return_value="fixture.invalid"):
            self.pair(window=4)
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
            channel = server.return_value.__enter__.return_value
            channel.unary_unary.return_value.return_value = b"answer"
            r.attach(self.b)
            handler = r.LocalArk(self.a)
            for name in (*r.LIGHTNING,method):
                fn = handler.service(Mock(method=name)).unary_unary
                self.assertEqual(fn(b"fixture",ctx),b"answer")
                channel.unary_unary.assert_called_with(name)
                channel.unary_unary.return_value.assert_called_with(b"fixture",metadata=list(meta.items()),timeout=30)
            self.assertEqual(channel.unary_unary.call_count,len(r.LIGHTNING)+1)
            self.assertFalse(handler.recent.entries)
            wire = r.encode(method,b"fixture",meta,protocol=3)
            for bad in (wire[:-8], wire[:-8]+b"\xff",bytes([wire[0]|r.PACKED])+wire[1:]):
                with self.assertRaises(ValueError):
                    r.decode(bad,protocol=3)
            with self.assertRaises(ValueError):
                r.decode(wire,protocol=2)
            for option, route in (("0","tor"),("1","direct")):
                with patch.dict(os.environ,BM_LIGHTNING=option,BM_EGRESS=route):
                    self.assertIsNone(handler.service(Mock(method=method)))
                    with self.assertRaises(ValueError):
                        r.decode(wire,protocol=3)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_isolated_inbox_channel_keeps_payments_on_ark(self):
        import grpc
        import arkrelay as r
        from contextlib import nullcontext
        from unittest.mock import MagicMock, Mock, patch
        # Prepare the exact channel objects before the relay thread enters them.
        ark, inbox = Mock(), Mock()
        inbox.unary_unary.return_value.return_value = b""
        inbox.unary_stream.return_value.return_value = MagicMock()
        ark.unary_unary.return_value.return_value = b""
        with patch.dict(os.environ,BM_TOR_ISOLATE="1",BM_EGRESS="tor",BM_MAILBOX_WATCH="1"), \
                patch.object(grpc,"secure_channel",side_effect=[nullcontext(ark),nullcontext(inbox)]) as channels, \
                patch.object(r,"checked_host",return_value="fixture.invalid"):
            self.pair(window=12)
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
                link.ack_seconds = .5
            self.drain_acks()
            r.attach(self.b)
            ctx = Mock()
            ctx.invocation_metadata.return_value = (("x-user-agent","barkd/0.9.3"),("pver","6"))
            client = r.LocalArk(self.a)
            self.a.mailwatch.request()
            self.assertEqual(self.a.mailwatch.take(),"open")
            for method in (r.READ,r.ARK+"GetArkInfo"):
                self.assertEqual(client.service(Mock(method=method)).unary_unary(b"",ctx),b"")
            inbox.unary_unary.assert_called_once_with(r.READ)
            inbox.unary_stream.assert_called_once_with(r.mailwatch.SUBSCRIBE)
            ark.unary_unary.assert_called_once_with(r.ARK+"GetArkInfo")
            ark.unary_stream.assert_not_called()
            self.assertEqual([c.args[0] for c in channels.call_args_list],
                             ["fixture.invalid:443","fixture.invalid:7443"])
            self.assertEqual(dict(channels.call_args.kwargs["options"])["grpc.default_authority"],"fixture.invalid")

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_stream_wakes_once_over_one_hybrid_radio_fragment(self):
        import grpc
        import arkrelay as r
        import mailwatch
        from unittest.mock import Mock,patch
        from threading import Event
        event = Event()
        class Stream:
            def initial_metadata(self):
                return ()
            def is_active(self):
                return True
            def cancel(self):
                event.set()
            def __iter__(self):
                if event.wait(4):
                    yield b"synthetic"*5000
                    yield b"duplicate"
        with patch.dict(os.environ,BM_MAILBOX_WATCH="1",BM_MAILBOX_PREFETCH="1",BM_EGRESS="tor",BM_SLIM_HEADER="1"), \
                patch.object(grpc,"secure_channel") as server, \
                patch.object(r,"checked_host",return_value="fixture.invalid"):
            channel = server.return_value.__enter__.return_value
            channel.unary_unary.return_value.return_value = b""
            channel.unary_stream.return_value.return_value = Stream()
            self.pair(window=16)
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
                link.ack_seconds = .5
            self.drain_acks()
            r.attach(self.b)
            watch = self.a.mailwatch
            watch.request()
            self.assertEqual(watch.take(),"open")
            ctx = Mock()
            ctx.invocation_metadata.return_value = (("x-user-agent","barkd/0.9.3"),("pver","6"))
            read = r.LocalArk(self.a).service(Mock(method=r.READ)).unary_unary
            self.assertEqual(read(b"synthetic-read",ctx),b"")
            deadline = time.monotonic()+3
            while watch.status() != "active" and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertEqual(watch.status(),"active")
            self.assertEqual(self.b.report()["mailbox_watch"],"active")
            channel.unary_stream.assert_called_once_with(mailwatch.SUBSCRIBE)
            call = channel.unary_stream.return_value.call_args
            self.assertEqual(call.args,(b"synthetic-read",))
            self.assertEqual(call.kwargs["timeout"],900)
            self.drain_acks()
            before = self.b.next_tx
            time.sleep(.1)
            self.assertEqual(self.b.next_tx,before)
            event.set()
            deadline = time.monotonic()+3
            while watch.status() != "ready" and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertEqual(watch.take(),"sync")
            self.assertIsNone(watch.take())
            self.drain_acks()
            self.assertEqual(self.b.next_tx-before,1)
            self.assertEqual(self.b.report()["mailbox_watch"],"idle")
            self.assertEqual(mailwatch.READ, r.READ)
            rpc = channel.unary_unary.return_value
            rpc.future.assert_called_once_with(b"synthetic-read", metadata=list(ctx.invocation_metadata()), timeout=15)
            rpc.future.return_value.result.return_value = b"fixture"
            self.assertEqual(read(b"synthetic-read",ctx),b"fixture")
            rpc.future.return_value.result.assert_called_once()
            self.assertEqual(self.b.report()["prefetch"]["hits"], 1)
            self.assertEqual(self.a.report()["mailbox_timing"]["wakeups"], 1)
            self.assertEqual(self.a.report()["mailbox_compression"]["methods"], {"raw":1})
            self.assertEqual(rpc.call_count,1)
            self.assertEqual(read(b"synthetic-read",ctx),b"")
            self.assertEqual(rpc.call_count,2)
            watch.request()
            self.assertEqual(watch.take(),"open")
            rpc.return_value = b"already waiting"
            self.assertEqual(read(b"next",ctx),b"already waiting")
            self.assertEqual(watch.status(),"idle")
            self.assertEqual(channel.unary_stream.call_count,1)
            rpc.return_value = b""
            # An explicit downgrade cancels B locally without any Ark RPC.
            event.clear()
            watch.request()
            self.assertEqual(watch.take(), "open")
            self.assertEqual(read(b"synthetic-read",ctx), b"")
            calls = rpc.call_count
            self.assertEqual(self.a.call(mailwatch.STOP, timeout=3), (r.RESULT,b""))
            self.assertTrue(event.wait(1))
            self.assertEqual(self.b.report()["mailbox_watch"], "idle")
            self.assertEqual(rpc.call_count,calls)

    def test_proof_cache_pair_scope_survives_reconnect(self):
        from unittest.mock import patch
        with patch.dict(os.environ, BM_PROOF_CACHE="1", BM_SLIM_HEADER="1"):
            scopes = []
            for _ in range(2):
                self.pair(window=16)
                for link in (self.a, self.b):
                    self.assertTrue(link.connected.wait(5) and link.session_proofs and link.slim)
                    self.assertEqual(len(link.cache_pair), 32)
                scopes.append((self.a.cache_pair, self.b.cache_pair))
                self.a.close()
                self.b.close()
            self.assertEqual(scopes[0], scopes[1])
            self.assertNotEqual(*scopes[0])

    def test_proof_cache_requires_both_stations(self):
        from unittest.mock import patch
        launch = subprocess.Popen
        def legacy(args, **kwargs):
            if args[1] == "b":
                kwargs["env"].pop("BARKMESH_PROOF_CACHE")
            return launch(args, **kwargs)
        with patch.dict(os.environ, BM_PROOF_CACHE="1"), patch.object(subprocess, "Popen", side_effect=legacy):
            self.pair(window=16)
            for link in (self.a, self.b):
                self.assertTrue(link.connected.wait(5) and link.session_proofs)
                self.assertIsNone(link.cache_pair)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_packed_invoices_through_both_relay_workers(self):
        import grpc
        import arkrelay as r
        from unittest.mock import Mock, patch
        from test_lnpack import field
        ctx = Mock()
        meta = {"x-user-agent":"barkd/0.9.3","pver":"6"}
        ctx.invocation_metadata.return_value = tuple(meta.items())
        with patch.dict(os.environ, BM_LIGHTNING="1", BM_EGRESS="tor", BM_LIGHTNING_PACK="1",
                        BM_SLIM_HEADER="1", BM_LIGHTNING_AUTO="0"), \
                patch.object(grpc,"secure_channel") as server, \
                patch.object(r,"checked_host",return_value="fixture.invalid"):
            self.pair(window=12,piggyback="ab")
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5) and link.ln_pack)
            self.drain_acks()
            rpc = server.return_value.__enter__.return_value.unary_unary.return_value
            r.attach(self.b)
            handler = r.LocalArk(self.a)
            invoice = field(b"lntbs1u1"+b"q"*430)+b"\x22\x21"+bytes(33)
            for name in (r.INVOICE_SEND,*r.INVOICE_REPLIES):
                body = field(invoice) if name==r.INVOICE_PREPARE else invoice
                send = name==r.INVOICE_SEND
                request,reply = (body,b"") if send else (b"",body)
                rpc.return_value = reply
                link = self.a if send else self.b
                start = link.next_tx
                fn = handler.service(Mock(method=name)).unary_unary
                self.assertEqual(fn(request,ctx),reply)
                rpc.assert_called_with(request,metadata=list(meta.items()),timeout=30)
                self.drain_acks()
                self.assertEqual(link.next_tx-start,2)
            self.assertEqual(rpc.call_count,4)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_transaction_burst_across_hybrid_relay(self):
        from unittest.mock import patch
        from test_chain_burst import ENV, response
        import grpc
        import arkrelay as r
        with patch.dict(os.environ, ENV), patch.object(grpc,"secure_channel"), \
                patch.object(r,"checked_host", return_value="fixture.invalid"), \
                patch.object(r.http.client,"HTTPSConnection") as connect:
            self.pair(window=4)
            for link in (self.a, self.b):
                self.assertTrue(link.connected.wait(5))
            upstream = connect.return_value
            upstream.getresponse.return_value = response()
            r.attach(self.b)
            for n in range(4):
                if n == 1:
                    # Cross a one-second idle poll in the actual gateway loop.
                    time.sleep(1.2)
                query = b"\x00\x02" + bytes([n])*32
                self.assertEqual(self.a.call(query,timeout=3), (RESULT,b"\x01\x94Transaction not found"))
            self.assertEqual(self.b.report()["chain_reads"],dict(enabled=True,eligible=4,reuse_attempts=3))
            self.assertEqual(upstream.request.call_count,4)
            connect.assert_called_once()
            self.assertEqual(self.a.call(b"\x00\x04",timeout=3), (RESULT,b"\x01\x94Transaction not found"))
            self.assertEqual(connect.call_count,2)
            self.assertEqual(upstream.close.call_count,2)

    def test_invoice_packing_negotiation_preserves_profile(self):
        from unittest.mock import patch
        with patch.dict(os.environ, BM_LIGHTNING="1", BM_EGRESS="tor", BM_LIGHTNING_PACK="1",
                        BM_PROOF_CACHE="1", BM_SLIM_HEADER="1"):
            self.pair(window=12,piggyback="ab")
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
                self.assertTrue(link.ln_pack and link.slim and link.piggyback and link.wide)
                self.assertIsNotNone(link.cache_pair)

    def test_invoice_packing_requires_both_helpers(self):
        from unittest.mock import patch
        launch = subprocess.Popen
        def helper(args, **kwargs):
            if args[1] == "b":
                kwargs["env"].pop("BARKMESH_LN_PACK")
            return launch(args, **kwargs)

        with patch.dict(os.environ, BM_LIGHTNING="1", BM_EGRESS="tor", BM_LIGHTNING_PACK="1",
                        BM_PROOF_CACHE="1", BM_SLIM_HEADER="1"), patch.object(subprocess,"Popen",side_effect=helper):
            self.pair(window=12,piggyback="ab")
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
                self.assertFalse(link.ln_pack)
                self.assertTrue(link.slim and link.piggyback and link.wide)
                self.assertIsNotNone(link.cache_pair)

    def test_session_proofs_need_both_helpers(self):
        from unittest.mock import patch
        launch = subprocess.Popen

        def helper(args, **kwargs):
            if args[1] == "b":
                kwargs["env"].pop("BARKMESH_SESSION_PROOFS")
            return launch(args, **kwargs)

        with patch.object(subprocess, "Popen", side_effect=helper):
            self.pair(window=16)
            for link in (self.a, self.b):
                self.assertTrue(link.connected.wait(5) and link.wide)
                self.assertFalse(link.session_proofs)

    def test_wide_window_falls_back_when_other_helper_is_old(self):
        from unittest.mock import patch
        launch = subprocess.Popen

        def helper(args, **kwargs):
            if args[1] == "b":
                kwargs["env"].pop("BARKMESH_WIDE_WINDOW")
            return launch(args, **kwargs)

        with patch.object(subprocess, "Popen", side_effect=helper):
            self.pair(window=16)
            for link in (self.a, self.b):
                self.assertTrue(link.connected.wait(5))
                self.assertFalse(link.wide)
                self.assertEqual(link.report()["ack_window"], 4)
            self.a.write(CALL, 12, b"f"*900)
            self.assertEqual(self.b.calls.get(timeout=3), (12, b"f"*900))

    def slim_pair(self, sides="ab"):
        from unittest.mock import patch
        with patch.dict(os.environ, BM_SLIM_HEADER="1", BM_PROOF_CACHE="1"):
            self.pair(window=16, piggyback=sides)
        for link in (self.a,self.b):
            self.assertTrue(link.connected.wait(5))
            self.assertTrue(link.slim and link.wide and link.session_proofs)
            self.assertIsNotNone(link.cache_pair)
            self.assertEqual(link.piggyback, sides == "ab")
            link.ack_seconds = .5
        self.drain_acks()

    def test_first_slim_exchange_uses_one_record_per_message(self):
        from random import Random
        self.slim_pair()
        # Fill exactly eight and twelve fragments, including the message
        # header and one TLS record. Extra record overhead spills a packet.
        capacity = FRAME_BYTES - 8
        request = Random(37).randbytes(8*capacity-31)
        reply = Random(38).randbytes(12*capacity-31)
        start = self.a.next_tx, self.b.next_tx
        self.a.waiters[3] = queue.Queue(1)
        self.a.write(CALL, 3, request)
        self.assertEqual(self.b.calls.get(timeout=2), (3, request))
        self.b.write(RESULT, 3, reply)
        self.assertEqual(self.a.waiters[3].get(timeout=2), (RESULT, reply))
        self.drain_acks()
        self.assertEqual((self.a.next_tx-start[0], self.b.next_tx-start[1]), (8, 12))

    def test_short_turbo_final_ack_loss_does_not_repeat_delivery(self):
        self.slim_pair()
        self.a.preset = 8
        self.a.ack_seconds = .1
        first = len(self.a.radio.frames)
        send = self.b.radio.send
        receipts = []

        def lose_five(packet):
            receipts.append(packet)
            if len(receipts) > 5:
                send(packet)

        self.b.radio.send = lose_five
        self.a.write(CALL, 7, b"once")
        self.assertEqual(self.b.calls.get(timeout=2), (7, b"once"))
        self.drain_acks()
        data = self.a.radio.frames[first:]
        self.assertEqual(data, [data[0]] * 6)
        self.assertEqual(receipts, [receipts[0]] * 6)
        self.assertTrue(self.b.calls.empty() and self.a.ready())

    def test_short_turbo_final_repair_fills_one_wide_gap(self):
        self.slim_pair()
        self.a.preset = 8
        self.a.ack_seconds = .1
        send = self.a.radio.send
        missing = self.a.next_tx + 2
        attempts = []

        def lose_gap(packet):
            if int.from_bytes(packet[4:7], "big") == missing:
                attempts.append(packet)
                if len(attempts) <= 5:
                    return
            send(packet)

        self.a.radio.send = lose_gap
        request = bytes(1250)
        self.a.write(CALL, 8, request)
        self.assertEqual(self.b.calls.get(timeout=2), (8, request))
        self.drain_acks()
        self.assertEqual(len(attempts), 6)
        self.assertEqual(attempts[1:], [attempts[1]] * 5)
        self.assertEqual(attempts[0][8:], attempts[1][8:])
        self.assertTrue(self.b.calls.empty() and self.a.ready())

    def test_short_turbo_never_sends_a_sixth_burst(self):
        self.slim_pair()
        self.a.preset = 8
        send = self.a.radio.send
        bursts = []
        sent = []

        def only_deliver_trigger(packet):
            sent.append(packet)
            if packet[7] & WIDE_REQUEST:
                bursts.append(len(sent))
                sent.clear()
                send(packet)

        self.a.radio.send = only_deliver_trigger
        self.a.write(CALL, 9, bytes(1250))
        self.assertTrue(self.a.stopped.wait(3))
        self.assertEqual(bursts, [7, 6, 5, 4, 3])
        self.assertTrue(self.b.calls.empty())

    def test_extra_attempt_is_limited_to_paired_short_turbo(self):
        self.slim_pair()
        for preset in (0, 4, 6, 7, 8, 9):
            self.a.preset = preset
            self.assertEqual(len(self.a._attempts(False)), 5)
            self.assertEqual(len(self.a._attempts(True)), 6 if preset == 8 else 5)

    def test_slim_ack_can_chain_short_turbo_exchanges(self):
        from unittest.mock import patch
        from meshlink import PIGGYBACK
        # Give the helper processes scheduling slack in CI. The real delay
        # is checked separately without relying on a thread deadline.
        self.slim_pair()
        self.a.preset = self.b.preset = 8
        a, b = len(self.a.radio.frames), len(self.b.radio.frames)
        with patch.multiple("meshlink", SLIM_ACK_DELAY=.08, CHAIN_ACK_DELAY=.08):
            for tag in range(1, 5):
                self.a.waiters[tag] = queue.Queue(1)
                self.a.write(CALL, tag, b"read")
                self.assertEqual(self.b.calls.get(timeout=2), (tag, b"read"))
                self.b.write(RESULT, tag, b"reply")
                self.assertEqual(self.a.waiters[tag].get(timeout=2), (RESULT, b"reply"))
            self.drain_acks()
        self.assertEqual([p[7] for p in self.a.radio.frames[a:]], [0]+[PIGGYBACK]*3+[1])
        self.assertEqual([p[7] for p in self.b.radio.frames[b:]], [PIGGYBACK]*4)
        self.assertEqual((self.a.bundled_acks, self.b.bundled_acks), (3, 4))
        self.assertTrue(self.b.calls.empty())

    def test_lost_chained_request_retries_the_same_receipt(self):
        from unittest.mock import patch
        from meshlink import PIGGYBACK
        self.slim_pair()
        self.a.preset = self.b.preset = 8
        self.b.ack_seconds = 1.5
        sent = []
        send = self.a.radio.send

        def drop_next_call(packet):
            if packet[7] == PIGGYBACK:
                sent.append(packet)
                if len(sent) == 1:
                    return
            send(packet)

        self.a.radio.send = drop_next_call
        with patch.multiple("meshlink", SLIM_ACK_DELAY=.08, CHAIN_ACK_DELAY=.08):
            for tag in (1, 2):
                self.a.waiters[tag] = queue.Queue(1)
                self.a.write(CALL, tag, bytes([tag]))
                self.assertEqual(self.b.calls.get(timeout=2), (tag, bytes([tag])))
                self.b.write(RESULT, tag, b"done")
                self.assertEqual(self.a.waiters[tag].get(timeout=2), (RESULT, b"done"))
            self.drain_acks()
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], sent[1])
        self.assertTrue(self.b.calls.empty())

    def test_only_short_turbo_defers_an_already_bundled_receipt(self):
        import threading
        from unittest.mock import Mock, patch
        import meshlink
        link = Mock(piggyback=True, slim=True, preset=8, ack_seconds=10, pending_ack=None,
                    side="a", last_data_bundled=False)
        link.tx_lock = threading.Lock()
        with patch.object(meshlink.time, "monotonic", return_value=1):
            MeshLink._deliver(link, b"x", 5, 1, 5, 1, compact=True, bundled=True)
            self.assertEqual(link.pending_ack, (5, 1, 5, 1.004))
            link._emit.assert_not_called()
            link.side = "b"
            for preset, size, prior in ((0, 1, True), (7, 1, True),
                                        (8, FRAME_BYTES-8, True), (8, 1, False)):
                link.last_data_bundled = prior
                link.pending_ack = None
                link.preset = preset
                MeshLink._deliver(link, b"x"*size, 6, 1, 6, size, compact=True, bundled=True)
                self.assertIsNone(link.pending_ack)
                link._emit.assert_called_once_with(6, 1, compact=True)
                link._emit.reset_mock()

    def test_slim_ack_full_sequences_and_three_packets(self):
        from meshlink import PIGGYBACK
        self.slim_pair()
        self.a.next_tx = self.b.next_rx = 0xabcdef
        self.b.next_tx = self.a.next_rx = 0x123456
        a,b = len(self.a.radio.frames),len(self.b.radio.frames)
        self.a.waiters[1] = queue.Queue(1)
        self.a.write(CALL,1,b"read")
        self.assertEqual(self.b.calls.get(timeout=2),(1,b"read"))
        self.b.write(RESULT,1,b"reply")
        self.assertEqual(self.a.waiters[1].get(timeout=2),(RESULT,b"reply"))
        self.drain_acks()
        self.assertEqual(len(self.a.radio.frames)-a,2)
        self.assertEqual(len(self.b.radio.frames)-b,1)
        self.assertEqual(self.b.radio.frames[b][4:11],
                         bytes.fromhex("123456")+bytes([PIGGYBACK])+bytes.fromhex("abcdef"))
        self.assertEqual(self.b.bundled_acks,1)

    def test_slim_ack_requires_both_and_preserves_proof_cache(self):
        self.slim_pair("a")
        self.a.write(CALL,2,b"read")
        self.assertEqual(self.b.calls.get(timeout=2),(2,b"read"))
        self.drain_acks()
        self.assertEqual(len(self.b.radio.frames[-1]),8)

    def test_slim_ack_old_helper_falls_back_to_original_slim_profile(self):
        from unittest.mock import patch
        launch = subprocess.Popen
        def previous_helper(args, **kwargs):
            if args[1] == "b":
                kwargs["env"].pop("BARKMESH_SLIM_ACK")
            return launch(args, **kwargs)
        with patch.dict(os.environ, BM_SLIM_HEADER="1"), \
                patch("meshlink.subprocess.Popen", side_effect=previous_helper):
            self.pair(window=12, piggyback="ab")
        for link in (self.a,self.b):
            self.assertTrue(link.connected.wait(5))
            self.assertTrue(link.slim and link.wide and link.session_proofs)
            self.assertFalse(link.piggyback)
        self.drain_acks()

    def test_slim_ack_ignores_incomplete_and_wrong_kind_before_delivery(self):
        from meshlink import PIGGYBACK, SLIM_HEADER
        self.slim_pair()
        for op,body in ((0,bytes(3)),(1,bytes(4)),(WIDE_ACK,bytes(5)),
                        (WINDOW_DATA,bytes(4))):
            packet = SLIM_HEADER.pack(self.b.tag,self.b.next_rx.to_bytes(3,"big"),
                                      PIGGYBACK | op) + body
            self.b.inbox.put((packet,-12,7,int(time.time())))
        self.a.write(CALL,6,b"intact")
        self.assertEqual(self.b.calls.get(timeout=2),(6,b"intact"))
        self.drain_acks()

    def test_slim_ack_idle_full_reply_and_wide_window(self):
        self.slim_pair()
        self.a.write(CALL,3,b"idle")
        self.assertEqual(self.b.calls.get(timeout=2),(3,b"idle"))
        self.drain_acks()
        self.assertEqual(len(self.b.radio.frames[-1]),8)
        for size in (FRAME_BYTES-8-31, 4500):
            self.a.waiters[4] = queue.Queue(1)
            self.a.write(CALL,4,b"read")
            self.assertEqual(self.b.calls.get(timeout=2),(4,b"read"))
            self.b.write(RESULT,4,b"x"*size)
            self.assertEqual(self.a.waiters[4].get(timeout=2),(RESULT,b"x"*size))
            self.drain_acks()
        self.assertEqual(max(map(len,self.b.radio.frames)),FRAME_BYTES)
        self.assertEqual(self.b.bundled_acks,0)

    def test_slim_ack_lost_reply_retries_identical_frame_once(self):
        from meshlink import PIGGYBACK
        self.slim_pair()
        self.a.ack_seconds = 1.5
        frames = []
        send = self.b.radio.send
        def lose_first(packet):
            frames.append(packet)
            if len(frames) > 1:
                send(packet)
        self.b.radio.send = lose_first
        self.a.waiters[5] = queue.Queue(1)
        self.a.write(CALL,5,b"once")
        self.assertEqual(self.b.calls.get(timeout=2),(5,b"once"))
        self.b.write(RESULT,5,b"done")
        self.assertEqual(self.a.waiters[5].get(timeout=2),(RESULT,b"done"))
        self.drain_acks()
        self.assertEqual(frames[0][7],PIGGYBACK)
        self.assertEqual(frames,[frames[0]]*2)
        self.assertTrue(self.b.calls.empty())

    def test_slim_header_with_wide_window_exact_bytes_and_old_session_rejection(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"BM_SLIM_HEADER": "1"}):
            self.pair(window=16, piggyback="ab")
        for link in (self.a, self.b):
            self.assertTrue(link.connected.wait(5))
            self.assertTrue(link.slim and link.wide)
            self.assertTrue(link.piggyback)
        self.drain_acks()
        before = len(self.a.radio.frames)
        request = b"c"*5100
        self.a.write(CALL, 13, request)
        self.assertEqual(self.b.calls.get(timeout=3), (13, request))
        self.drain_acks()
        frames = self.a.radio.frames[before:]
        self.assertTrue(frames)
        self.assertTrue(all(frame[0] >= 0x80 for frame in frames))
        self.assertTrue(any(len(frame) == FRAME_BYTES for frame in frames))
        self.assertTrue(any(frame[0] >= 0x80 and len(frame) == 10
                            for frame in self.b.radio.frames))
        position = self.b.next_rx
        stale = bytes([self.a.tag[0] ^ 1]) + self.a.tag[1:] + bytes(4)
        self.b.inbox.put((stale, -12, 7, int(time.time())))
        time.sleep(.02)
        self.assertEqual(self.b.next_rx, position)

    def test_slim_header_waits_for_client_before_server_switches(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"BM_SLIM_HEADER": "1"}):
            self.pair(window=16)
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        self.drain_acks()
        self.assertFalse(self.b.compact_tx_ready)
        self.assertTrue(all(frame.startswith(b"PQ2") for frame in self.b.radio.frames))
        self.a.waiters[15] = queue.Queue(1)
        self.a.write(CALL, 15, b"client ready")
        self.assertEqual(self.b.calls.get(timeout=3), (15, b"client ready"))
        self.assertTrue(self.b.compact_tx_ready)
        before = len(self.b.radio.frames)
        self.b.write(RESULT, 15, b"server ready")
        self.assertEqual(self.a.waiters[15].get(timeout=3), (RESULT, b"server ready"))
        self.assertTrue(any(frame[0] >= 0x80 for frame in self.b.radio.frames[before:]))

    def test_slim_header_falls_back_when_peer_does_not_offer_it(self):
        from unittest.mock import patch
        launch = subprocess.Popen

        def helper(args, **kwargs):
            if args[1] == "b":
                kwargs["env"].pop("BARKMESH_SLIM_HEADER")
            return launch(args, **kwargs)

        with patch.dict(os.environ, {"BM_SLIM_HEADER": "1"}), \
                patch.object(subprocess, "Popen", side_effect=helper):
            self.pair(window=16)
            for link in (self.a, self.b):
                self.assertTrue(link.connected.wait(5))
                self.assertFalse(link.slim)
                self.assertTrue(link.wide)
            self.a.write(CALL, 14, b"g"*900)
            self.assertEqual(self.b.calls.get(timeout=3), (14, b"g"*900))

    def drain_acks(self):
        # The helper can deliver to the app before the last ACK arrives.
        deadline = time.monotonic()+2
        while time.monotonic() < deadline:
            if all(link.flight["acked"] == link.flight["total"] and link.next_tx == peer.next_rx
                   for link, peer in ((self.a,self.b),(self.b,self.a))):
                return
            time.sleep(.005)
        self.fail("Outstanding ACKs did not arrive")

    def wait_sent(self, link, end):
        deadline = time.monotonic()+2
        while link.next_tx < end and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertEqual(link.next_tx, end)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_four_message_mailbox_across_a_warm_hybrid_link(self):
        import arkrelay as r
        import meshlink
        from test_packing import PackingTests
        from unittest.mock import patch
        with patch.multiple(meshlink,FRAME_BYTES=208,CHUNK=192,SINGLE=161),patch.object(r,"CHUNK",192):
            self.receipt_pair()
            history, raw = PackingTests.mailbox_batch(4)
            old, new = r.RecentRegistrations(), r.RecentRegistrations()
            for payload in history:
                old.remember(payload)
                new.remember(payload)
            self.a.waiters[3] = queue.Queue(1)
            counts = []
            # Older helpers can still split the third batch into two
            # records. Start the warm comparison after three full batches.
            for compact in (False,False,False,False,True):
                start = self.b.next_tx
                op, body = r.encode_reply(r.READ,raw,old,protocol=3,mailbox_sources=old.mailbox_sources(),
                                          compact=compact and self.b.mailbox_compact)
                self.b.write(op,3,body)
                reply, wire = self.a.waiters[3].get(timeout=3)
                self.assertEqual(r.decode_reply(r.READ,reply,wire,new,protocol=3,
                    mailbox_sources=new.mailbox_sources(),compact=self.a.mailbox_compact),raw)
                self.drain_acks()
                counts.append(self.b.next_tx-start)
            self.assertEqual(counts[-2:], [49,6])

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_count_warm_mailbox_reply_with_each_window(self):
        from random import Random
        import arkrelay
        from test_packing import PackingTests
        data = Random(3).randbytes(2500)
        reply, _ = PackingTests.mailbox(data+data[:512])
        op, body = arkrelay.encode_reply(arkrelay.READ, reply, arkrelay.RecentRegistrations())
        # Include 31 bytes of message and TLS overhead. The split stream
        # saves one packet at 200 and 216, but loses ties to the original.
        self.assertEqual(len(arkrelay.pack_fresh(reply)), 2570)
        self.assertEqual(len(body), 2526 if FRAME_BYTES in (200, 216) else 2570)
        count = 14 if FRAME_BYTES <= 208 else 13
        for width in (1, 2, 3, 4):
            expected = (count+width-1)//width
            self.window_pair(width)
            self.a.waiters[3] = queue.Queue(1)
            # Warm Go's adaptive record sizing before measuring the reply.
            for _ in range(2):
                self.b.write(op, 3, body)
                self.assertEqual(self.a.waiters[3].get(timeout=2), (op, body))
            self.drain_acks()
            end = self.b.next_tx + count
            start = len(self.b.radio.frames)
            back = len(self.a.radio.frames)
            self.b.write(op, 3, body)
            self.assertEqual(self.a.waiters[3].get(timeout=2), (op, body))
            self.wait_sent(self.b, end)
            packets = self.b.radio.frames[start:]
            self.assertEqual((len(packets),len(self.a.radio.frames)-back), (count,expected))
            self.assertTrue(all(HEADER.size < len(p) <= FRAME_BYTES for p in packets))
            self.a.close()
            self.b.close()

    def test_selective_retry_with_loss_duplicates_and_reordering(self):
        self.window_pair(4)
        send, sent, held = self.a.radio.send, [], []
        start = self.a.next_tx

        def intercept(packet):
            index = packet[15] & 3
            sent.append((index, self.a.flight["acked"]))
            if len(sent) == 1:
                held.append(packet)
            elif len(sent) == 2:
                return  # Lose only index 1.
            elif len(sent) == 3:
                send(packet)
                send(packet)
                send(held.pop())
            else:
                send(packet)

        self.a.radio.send = intercept
        self.a.write(CALL, 4, b"p"*620)
        self.assertEqual(self.b.calls.get(timeout=2), (4, b"p"*620))
        self.wait_sent(self.a, start+4)
        self.assertEqual(sent, [(0,0),(1,0),(2,0),(3,0),(1,3)])
        self.assertEqual(self.a.flight["retries"], 1)
        self.assertTrue(self.b.calls.empty())

    def test_missing_trigger_and_an_earlier_gap(self):
        self.window_pair(4)
        send, sent = self.a.radio.send, []
        start = self.a.next_tx

        def intercept(packet):
            sent.append(packet[15] & 3)
            if len(sent) not in (1, 4):
                send(packet)

        self.a.radio.send = intercept
        self.a.write(CALL, 6, b"s"*620)
        self.assertEqual(self.b.calls.get(timeout=2), (6, b"s"*620))
        self.wait_sent(self.a, start+4)
        self.assertEqual(sent, [0,1,2,3,3,0])
        self.assertEqual(self.a.flight["retries"], 2)

    def test_malformed_data_and_conflicting_duplicates(self):
        self.window_pair(4)
        link = self.b
        start = link.next_rx
        fragment = b"f"*CHUNK
        op = WINDOW_DATA | ACK_REQUEST | (2 << 2)
        for seq, flag, body in ((start, WINDOW_DATA, fragment), (start, op, b""),
                                (start, op, b"short"), (start+3, op|3, fragment),
                                (start+8, op, fragment), (start, op|128, fragment)):
            link._receive_window(seq, flag, body, (0, 0))
        self.assertIsNone(link.incoming_window)
        initial = link.handshake_position()
        link._receive_window(start, op, fragment, (0, 0))
        partial = link.handshake_position()
        self.assertNotEqual(initial, partial)
        link._receive_window(start, op, fragment, (0, 0))
        self.assertEqual(link.handshake_position(), partial)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            link._receive_window(start, op, b"g"*CHUNK, (0, 0))
        self.assertEqual(link.next_rx, start)

    def test_lost_complete_ack_only_probes_last_fragment(self):
        self.window_pair(4)
        send = self.b.radio.send
        start, sent, dropped = self.a.next_tx, len(self.a.radio.frames), []

        def intercept(packet):
            if packet[15] & WINDOW_ACK and not dropped:
                dropped.append(packet)
                return
            send(packet)

        self.b.radio.send = intercept
        self.a.write(CALL, 7, b"q"*620)
        self.assertEqual(self.b.calls.get(timeout=2), (7, b"q"*620))
        self.wait_sent(self.a, start+4)
        self.assertEqual([p[15] & 3 for p in self.a.radio.frames[sent:]], [0,1,2,3,3])
        self.assertTrue(self.b.calls.empty())
        self.assertEqual(self.a.flight["retries"], 1)

    def test_invalid_receipts_cannot_advance_a_window(self):
        for value in (0, 17, -1, True, 2.5, "", "04", "ten"):
            with self.assertRaises(ValueError):
                ack_window(value)
        self.window_pair(3)
        start = self.a.next_tx
        send = self.b.radio.send

        def intercept(packet):
            magic, nonce, seq, op = HEADER.unpack(packet)
            for base, response, junk in ((seq+1,op,b""), (seq,op|8,b""), (seq,op,b"x"),
                                         (seq,1,b""), (seq,op^16,b""), (seq,op & 0xf0,b"")):
                send(HEADER.pack(magic, nonce, base, response)+junk)

        self.b.radio.send = intercept
        self.a.write(CALL, 9, b"r"*450)
        self.assertEqual(self.b.calls.get(timeout=2), (9, b"r"*450))
        self.assertTrue(self.a.stopped.wait(3))
        self.assertEqual(self.a.next_tx, start)
        self.assertEqual(self.a.flight["acked"], 0)
        self.assertEqual(self.a.flight["retries"], 4)
        self.assertTrue(self.b.calls.empty())

    def managed_pair(self, on_session, window=1, wake=None):
        first, second = Serial(), Serial()
        first.peer, second.peer = second, first
        def managed(serial, side):
            link = ReconnectingLink(serial, side, on_session, delay=.035,
                                    directory=self.root/side, binary=BINARY, ack_seconds=.1,
                                    window=window, wake=wake if side=="a" else None)
            self.addCleanup(link.close)
            return link

        b, a = managed(second, "b"), managed(first, "a")
        self.assertIs(a.radio, first)
        self.assertIs(b.radio, second)

        def paired(n):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if a.ready() and b.ready() and a.reconnects >= n and b.reconnects >= n:
                    return
                time.sleep(.01)
            self.fail("Pair did not recover")

        paired(0)
        return a, b, paired

    def test_station_wakes_for_valid_hints_and_messages_across_reconnect(self):
        import selectors, mailwatch, lnwatch
        from unittest.mock import patch
        from station import StationWake
        self.enterContext(patch.dict(os.environ,BM_MAILBOX_WATCH="1",BM_EGRESS="tor",
                                     BM_NETWORK="signet",BM_LIGHTNING="1",BM_LIGHTNING_AUTO="1"))
        wake = StationWake()
        self.addCleanup(wake.reader.close)
        self.addCleanup(wake.writer.close)
        selector = self.enterContext(selectors.DefaultSelector())
        selector.register(wake.reader, selectors.EVENT_READ)
        a,b,paired = self.managed_pair(lambda link: None,window=12,wake=wake.signal)
        for generation in range(2):
            watch = a.current.mailwatch
            watch.request()
            self.assertEqual(watch.take(),"open")
            watch.wrap(b"read",100)
            token = watch.token
            b.current.write(mailwatch.NOTICE,token,mailwatch.ACTIVE)
            b.current.write(mailwatch.NOTICE,token % 0xffffffff+1,mailwatch.READY)
            b.current.write(mailwatch.NOTICE,token,mailwatch.READY)
            self.assertTrue(selector.select(2))
            self.assertEqual(watch.take(),"sync")
            wake.drain()
            b.current.write(mailwatch.NOTICE,token,mailwatch.READY)
            b.current.write(mailwatch.NOTICE,19,lnwatch.READY)
            self.assertTrue(selector.select(2))
            self.assertEqual(a.current.ln_ready.get_nowait(),19)
            wake.drain()
            b.send("BM1|hello")
            self.assertTrue(selector.select(2))
            self.assertEqual(a.events.get_nowait()[0],"BM1|hello")
            wake.drain()
            self.assertFalse(selector.select(0))
            if not generation:
                a.current.close()
                paired(1)

    def test_managed_slim_traffic_survives_reconnect(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"BM_SLIM_HEADER": "1"}):
            a, b, paired = self.managed_pair(lambda link: None, window=16)
            for generation in range(2):
                self.a, self.b = a.current, b.current
                self.drain_acks()
                self.assertTrue(all(link.slim and link.wide for link in (self.a, self.b)))
                self.assertTrue(self.a.session_proofs and self.b.session_proofs)
                self.assertEqual(self.a.tag, self.b.tag)
                if generation:
                    self.assertNotEqual(old_tag, self.b.tag)
                    b.radio.events.put((stale, -12, 7, int(time.time())))
                old_tag = self.a.tag
                start = len(a.radio.frames)
                request = bytes([generation])*2400
                self.a.write(CALL, 1, request)
                self.assertEqual(self.b.calls.get(timeout=2), (1, request))
                self.drain_acks()
                stale = a.radio.frames[start]
                self.assertTrue(stale.startswith(old_tag))
                # B must receive both the short single ACK and the wide bitmap.
                b.send("BM1|ready")
                self.assertEqual(a.events.get(timeout=2)[0], "BM1|ready")
                self.drain_acks()
                self.a.waiters[1] = queue.Queue(1)
                self.b.write(RESULT, 1, request)
                self.assertEqual(self.a.waiters[1].get(timeout=2), (RESULT, request))
                self.drain_acks()
                self.assertTrue({8, 10} <= {len(p) for p in a.radio.frames[start:]})
                self.assertEqual((a.reconnects, b.reconnects), (generation, generation))
                if not generation:
                    self.a.close()
                    paired(1)

    def test_fresh_session_after_failure_at_either_end_without_replay(self):
        sessions = []
        a, b, paired = self.managed_pair(sessions.append)
        initial = a.current.nonce
        a.send("BM1|before-reconnect")
        until = time.monotonic()+2
        while b.events.empty() and time.monotonic()<until:
            time.sleep(.01)
        self.assertFalse(b.events.empty())
        a.current.close()
        paired(1)
        self.assertEqual(b.events.get_nowait()[0],"BM1|before-reconnect")
        self.assertNotEqual(initial, a.current.nonce)
        # Replaying the old first fragment must not replace the fresh session.
        b.current.radio.events.put((a.current.radio.frames[0], -10, 8, 1))
        a.send("BM1|after-first")
        self.assertEqual(b.events.get(timeout=2)[0], "BM1|after-first")
        b.current.close()
        with self.assertRaises((TimeoutError, ConnectionError)):
            a.call(b"interrupted")
        paired(2)
        self.assertTrue(b.current.calls.empty())
        self.assertEqual(len(sessions), 6)
        b.send("BM1|after-second")
        self.assertEqual(a.events.get(timeout=2)[0], "BM1|after-second")

    def test_full_event_queue_keeps_ark_reply_and_payment_notices_moving(self):
        from concurrent.futures import ThreadPoolExecutor
        from meshlink import RESULT, EVENT_HIGH, EVENT_LOW
        self.pair()
        self.assertTrue(self.a.connected.wait(5) and self.b.connected.wait(5))
        expiry = int(time.time()) + 60
        messages = [chat_frame(f"{i+1:032x}", expiry, str(i)) for i in range(EVENT_HIGH)]
        for text in messages:
            self.a.enqueue(text)
        def wait_pressure(expected):
            deadline = time.monotonic()+2
            while self.b.peer_busy != expected and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(self.b.peer_busy, expected)
        wait_pressure(True)
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.a.call, b"query", 3)
            ident, query = self.b.calls.get(timeout=1)
            self.assertEqual(query, b"query")
            notice = frame("S", "a"*32, 11, expiry)
            self.b.send(notice)
            self.b.write(RESULT, ident, b"answer")
            self.assertEqual(future.result(timeout=1), (RESULT, b"answer"))
        self.assertEqual(self.a.events.qsize(), EVENT_HIGH+1)
        messages.append(notice)
        while len(messages) > EVENT_LOW:
            self.assertEqual(self.a.events.get_nowait()[0], messages.pop(0))
        wait_pressure(False)
        self.assertEqual([self.a.events.get_nowait()[0] for _ in messages], messages)
        self.assertTrue(self.a.ready() and self.b.ready())

    def test_application_queue_pressure_preserves_the_link(self):
        a,b,_ = self.managed_pair(lambda link: None)
        for n in range(32):
            b.current.enqueue(str(n))
        a.send("BM1|last")
        time.sleep(.3)
        self.assertTrue(b.ready())
        self.assertEqual([b.events.get(timeout=2)[0] for _ in range(32)],list(map(str,range(32))))
        self.assertEqual(b.events.get(timeout=2)[0],"BM1|last")
        self.assertEqual(b.reconnects,0)

    def test_reconnect_keeps_a_late_partial_pair_for_the_retry(self):
        import meshlink
        from unittest.mock import patch
        with patch.multiple(meshlink, FRAME_BYTES=208, CHUNK=192, SINGLE=161):
            a, b, paired = self.managed_pair(lambda link: None, window=2)
            radio = a.current.radio
            deliver = radio.send
            delayed, lost = [], []
            def congested(frame):
                _, nonce, seq, op = HEADER.unpack_from(frame)
                if seq == 1 and op & WINDOW_DATA and not delayed:
                    delayed.append(nonce)
                    # The first half arrives 1.6 ACK intervals late. Losing
                    # the second half adds two more intervals before retry.
                    time.sleep(.16)
                if seq == 2 and op & WINDOW_DATA and delayed == [nonce] and not lost:
                    lost.append(seq)
                    return
                deliver(frame)
            radio.send = congested
            a.current.close()
            paired(1)
            self.assertEqual(lost, [2])
            self.assertEqual(delayed, [a.current.nonce])
            self.assertEqual((a.reconnects, b.reconnects), (1, 1))
            self.assertNotIn(a.current.nonce, b.retired)

    def test_wide_reconnect_probes_a_lost_trigger_before_candidate_expires(self):
        import meshlink
        from unittest.mock import patch
        with patch.multiple(meshlink, FRAME_BYTES=208, CHUNK=192, SINGLE=161):
            a, b, paired = self.managed_pair(lambda link: None, window=4)
            radio = a.current.radio
            send = radio.send
            triggers = []
            def drop_last(packet):
                _, nonce, seq, op = HEADER.unpack_from(packet)
                if seq == 4 and op == (WINDOW_DATA | ACK_REQUEST | 15):
                    triggers.append(nonce)
                    if len(triggers) == 1:
                        return
                send(packet)
            radio.send = drop_last
            a.current.close()
            paired(1)
            self.assertEqual(triggers, [a.current.nonce]*2)
            self.assertEqual((a.reconnects, b.reconnects), (1, 1))
            self.assertEqual(a.current.retries, 1)
            a.send("BM1|paired")
            self.assertEqual(b.events.get(timeout=2)[0], "BM1|paired")

    def test_delayed_handshake_does_not_replace_active_authenticated_session(self):
        sessions = []
        a, b, paired = self.managed_pair(sessions.append)
        first = a.current.radio.frames[0]
        a.current.close()
        paired(1)
        current = b.current
        # Simulate loss of B's retired list at process restart.
        b.retired.clear()
        # A partial handshake may be repeated during an idle period. It
        # must never gain an RPC worker or interrupt authenticated traffic.
        original = len(sessions)
        for _ in range(3):
            current.radio.events.put((first, -10, 8, 1))
            time.sleep(.09)
        self.assertTrue(current.ready())
        for message in ("BM1|still-here", "BM1|still-connected"):
            for _ in range(2):
                current.radio.events.put((first, -10, 8, 1))
            a.send(message)
            self.assertEqual(current.events.get(timeout=2)[0], message)
            time.sleep(.11)
        self.assertIs(b.current, current)
        self.assertTrue(current.ready())
        self.assertEqual(len(sessions), original)
        # An incomplete candidate must release its slot for a real reconnect.
        a.current.close()
        paired(2)
        self.assertEqual(len(sessions), original+2)

    def test_stalled_handshake_is_retired_before_replay(self):
        from unittest.mock import patch
        from meshlink import HEADER

        a, b, paired = self.managed_pair(lambda link: None)
        first = a.current.radio.frames[0]
        a.current.close()
        paired(1)
        b.retired.clear()
        live = b.current
        nonce = HEADER.unpack_from(first)[1]
        with patch.object(b, "_new", wraps=b._new) as create:
            live.radio.events.put((first, -10, 8, 1))
            deadline = time.monotonic() + 3
            while nonce not in b.retired and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertIn(nonce, b.retired)
            live.radio.events.put((first, -10, 8, 1))
            a.send("BM1|still-active")
            self.assertEqual(live.events.get(timeout=2)[0], "BM1|still-active")
            create.assert_called_once()
        self.assertIs(b.current, live)
        a.current.close()
        paired(2)

    def test_reconnect_count_waits_for_station_attachment(self):
        from threading import Event
        blocked, release = Event(), Event()
        def attach(link):
            if link.side == "b" and link.connected.is_set():
                blocked.set()
                release.wait(4)

        a, b, paired = self.managed_pair(attach)
        a.current.close()
        try:
            self.assertTrue(blocked.wait(4))
            self.assertEqual(b.reconnects, 0)
        finally:
            release.set()
        paired(1)
        self.assertEqual(b.reconnects, 1)

    def test_failed_candidate_leaves_the_authenticated_peer_available(self):
        sessions = []
        a, b, _ = self.managed_pair(sessions.append)
        live = b.current
        other = self.root / "unpaired"
        other.mkdir()
        subprocess.run([BINARY, "provision", other], check=True)
        # This client knows B's test certificate, but B does not trust the client.
        (other/"a"/"peer.pem").write_bytes((self.root/"b"/"cert.pem").read_bytes())
        radio = Serial()
        radio.peer = live.radio
        # Route the candidate replies to the other disposable client.
        deliver = live.radio.send
        def route(packet):
            if packet[3:11] == live.nonce:
                deliver(packet)
            else:
                radio.events.put((packet, -10, 8, 1))
        live.radio.send = route
        candidate = MeshLink(radio, "a", other/"a", BINARY, .08)
        self.addCleanup(candidate.close)
        # B may close its helper before the TLS alert reaches the client.
        # Observe the rejection at B and check that A never authenticated.
        deadline = time.monotonic()+4
        while candidate.nonce not in b.retired and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertIn(candidate.nonce,b.retired)
        self.assertIsNone(candidate.setup_seconds)
        self.assertFalse(candidate.ready())
        self.assertIs(b.current, live)
        self.assertEqual(len(sessions), 2)
        a.send("BM1|authenticated")
        self.assertEqual(b.events.get(timeout=2)[0], "BM1|authenticated")

    @unittest.skipUnless(find_spec("grpc"), "install gateway/requirements.txt to test RPCs")
    def test_rpc_allowlist(self):
        import arkrelay
        for path in (b"/", b"/tx/not-a-tx/raw", b"//host", b"/blocks/tip/height?x=1"):
            with self.assertRaises(ValueError):
                arkrelay.chain_get(path)
        for method in ("/bark_server.WalletAdminService/WalletStatus", "/other", "/api/v1/wallet"):
            with self.assertRaises(ValueError):
                arkrelay.encode(method, b"", {"x-user-agent": "bark/0.9.3"})
        for data in (b"", b"\x00\x00\x00", b"\x01\x06\x01\x00"):
            with self.assertRaises(ValueError):
                arkrelay.decode(data)

    @unittest.skipUnless(os.environ.get("SIGNET_PUBLIC_PROBE") == "yes", "online test disabled")
    def test_public_signet_over_relay(self):
        import grpc
        import arkrelay
        import http.client
        self.pair()
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        arkrelay.start(self.b)
        server, chain = arkrelay.start(self.a, 0, 0)
        self.addCleanup(server.stop, 0)
        self.addCleanup(chain.server_close)
        self.addCleanup(chain.shutdown)
        with grpc.insecure_channel(f"127.0.0.1:{chain.rpc_port}") as c:
            meta = (("x-user-agent","bark/0.9.3"),)
            hello = c.unary_unary(arkrelay.ARK+"Handshake")(b"", metadata=meta, timeout=15)
            self.assertGreater(len(hello), 0)
            info = c.unary_unary(arkrelay.ARK+"GetArkInfo")(b"", metadata=meta+(("pver","6"),), timeout=15)
            self.assertIn(b"signet", info)
        def read(path):
            conn = http.client.HTTPConnection("127.0.0.1", chain.server_port, timeout=35)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                return response.read()
            finally:
                conn.close()

        self.assertGreater(int(read("/blocks/tip/height")), 0)
        tip = read("/blocks/tip/hash")
        self.assertRegex(tip, rb"^[0-9a-f]{64}$")
        frames = len(self.b.radio.frames)
        header = read("/block/" + tip.decode("ascii") + "/header")
        self.assertRegex(header, rb"^[0-9a-f]{160}$")
        from hashlib import sha256
        digest = sha256(sha256(bytes.fromhex(header.decode("ascii"))).digest()).digest()
        self.assertEqual(digest[::-1].hex().encode("ascii"), tip)
        self.assertEqual(sum(f[15] == 0 for f in self.b.radio.frames[frames:]), 1)
        import json
        self.assertIsInstance(json.loads(read("/fee-estimates")), dict)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_large_mainnet_funding_lookup_over_a_disposable_radio_pair(self):
        import http.client
        import json
        import grpc
        import arkrelay as relay
        from test_packing import funding_fixture
        from unittest.mock import patch

        with patch.dict(os.environ,BM_NETWORK="mainnet"), patch.object(
                grpc,"secure_channel"), patch.object(relay,"checked_host",return_value="fixture.invalid"), patch.object(
                relay,"chain_get") as source:
            a, _, _ = self.managed_pair(relay.attach, window=4)
            server, chain = relay.start(a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            path, body = funding_fixture()
            tx = json.loads(body)
            tx["vout"] *= 12
            large = json.dumps(tx,separators=(",",":")).encode()
            self.assertGreater(len(large),relay.LIMIT)
            source.side_effect = [relay.HTTP_OK+large,relay.TransactionTooLarge(),relay.HTTP_OK+body]
            for code, expected in ((200,large),(502,None),(200,body)):
                conn = http.client.HTTPConnection("127.0.0.1", chain.server_port, timeout=5)
                try:
                    conn.request("GET",path.decode())
                    reply = conn.getresponse()
                    self.assertEqual(reply.status,code)
                    if expected:
                        self.assertEqual(reply.read(),expected)
                    else:
                        self.assertGreater(a.tx_limit_hit,0)
                        self.assertNotIn(path[4:],reply.read())
                finally:
                    conn.close()
            self.assertEqual(source.call_count,3)
            self.assertTrue(a.ready())

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_paired_chain_reads_save_a_round_trip(self):
        import http.client
        import grpc
        import arkrelay as relay
        from unittest.mock import patch
        with patch.object(grpc, "secure_channel"), patch.object(
                relay,"checked_host",return_value="fixture.invalid"), patch.object(
                relay,"chain_get") as fetch:
            a,b,_ = self.managed_pair(relay.attach,window=2)
            server,chain = relay.start(a, 0, 0)
            self.addCleanup(server.stop,0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            calls=[]
            def read(path):
                conn=http.client.HTTPConnection("127.0.0.1", chain.server_port, timeout=4)
                try:
                    conn.request("GET",path.decode())
                    res=conn.getresponse()
                    self.assertEqual(res.status,200)
                    return res.read()
                finally:
                    conn.close()
            counts=[]
            def frames():
                return sum(p[15]==0 for link in (a,b) for p in link.current.radio.frames)
            for n in range(3):
                height=str(100+n).encode()
                block=bytes([97+n])*64
                fetch.side_effect=[relay.HTTP_OK+height,relay.HTTP_OK+block]
                start=frames()
                path=relay.BLOCK_AT+height
                self.assertEqual(read(relay.TIP_HEIGHT),height)
                self.assertEqual(read(path),block)
                counts.append(frames()-start)
                calls.extend([relay.TIP_HEIGHT,path])
            self.assertEqual([c.args[0] for c in fetch.call_args_list],calls)
            print("Synthetic tip and block ID data packets",counts)
            self.assertEqual(counts,[4,2,2])

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_recent_blocks_use_live_reads_over_tls(self):
        import grpc, http.client, arkrelay as r
        from unittest.mock import patch
        from test_packing import blocks_fixture
        with patch.dict(os.environ,BM_ONCHAIN="1",BM_EGRESS="tor",BM_NETWORK="signet"), \
                patch.object(grpc,"secure_channel"), patch.object(r,"checked_host",return_value="fixture.invalid"), \
                patch.object(r,"chain_get") as upstream:
            self.pair()
            for link in (self.a,self.b):
                self.assertTrue(link.connected.wait(5))
            r.start(self.b)
            server,chain = r.start(self.a,0,0)
            self.addCleanup(server.stop,0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            def frames():
                return sum(p[15]==0 for link in (self.a,self.b) for p in link.radio.frames)
            self.drain_acks()
            counts=[]
            for height,fork in ((200,0),(200,0),(201,0),(201,123),(200,0),(201,0),(201,0)):
                body=blocks_fixture(height,fork)
                upstream.return_value=r.HTTP_OK+body
                # A single upstream error, then a fresh full read and an unchanged tip.
                if len(counts)==5:
                    upstream.side_effect = [OSError("temporary outage"),upstream.return_value,
                                            upstream.return_value]
                start=frames()
                conn=http.client.HTTPConnection("127.0.0.1",chain.server_port,timeout=5)
                try:
                    conn.request("GET","/blocks")
                    response=conn.getresponse()
                    self.assertEqual((response.status,response.read()),(200,body))
                finally:
                    conn.close()
                self.drain_acks()
                counts.append(frames()-start)
            self.assertEqual([c.args for c in upstream.call_args_list],[(b"/blocks",)]*8)
            print("Synthetic recent-block TLS data packets",counts)
            self.assertGreater(counts[0],2)
            self.assertEqual(counts[1:5],[2,2,2,2])
            self.assertGreater(counts[5],2)
            self.assertEqual(counts[6],2)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_onchain_signet_only_and_binary_broadcast(self):
        import grpc, http.client, arkrelay as r
        from unittest.mock import patch
        meta = {"x-user-agent":"barkd/0.9.3","pver":"6"}
        raw = bytes.fromhex("02000000")+bytes(116)
        with patch.dict(os.environ,BM_NETWORK="signet",BM_ONCHAIN="1",BM_EGRESS="tor"), patch.object(
                grpc,"secure_channel"), patch.object(r,"checked_host",return_value="fixture.invalid"), patch.object(
                http.client,"HTTPSConnection") as remote:
            self.pair()
            for link in self.a,self.b:
                self.assertTrue(link.connected.wait(5))
            for method in r.OFFBOARD:
                wire = r.encode(method,b"test",meta,protocol=3,compact=True)
                self.assertEqual(r.decode(wire,protocol=3)[:2],(method,b"test"))
                with self.assertRaises(ValueError):
                    r.decode(wire,protocol=2)
            r.start(self.b)
            server,chain = r.start(self.a,0,0)
            self.addCleanup(server.stop,0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            def post(path,data):
                conn = http.client.HTTPConnection("127.0.0.1",chain.server_port,timeout=4)
                conn.request("POST",path,data)
                res = conn.getresponse()
                result = res.status,res.read()
                conn.close()
                return result
            for gate in (dict(BM_NETWORK="mainnet"),dict(BM_ONCHAIN="0"),dict(BM_EGRESS="direct")):
                with patch.dict(os.environ,**gate):
                    self.assertEqual(post("/tx",raw.hex())[0],404)
                    with self.assertRaises(ValueError):
                        r.decode(wire,protocol=3)
                    with self.assertRaises(ValueError):
                        r.broadcast(raw)
            self.assertEqual(post("/other",raw.hex())[0],404)
            self.assertEqual(post("/tx","xx"*100)[0],400)
            remote.assert_not_called()
            response = remote.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=b"a"*64
            self.assertEqual(post("/tx",raw.hex()),(200,b"a"*64))
            remote.return_value.request.assert_called_once_with(
                "POST","/tx",raw.hex().encode(),{"Content-Type":"text/plain"})
            response.status=400
            self.assertEqual(post("/tx",raw.hex())[0],503)
            self.assertEqual(remote.return_value.request.call_count,2)

    def test_chain_replies_reach_http_without_changing_a_byte(self):
        import http.client
        import grpc
        import arkrelay as relay
        from unittest.mock import patch
        self.pair()
        self.assertTrue(self.a.connected.wait(5))
        self.assertTrue(self.b.connected.wait(5))
        from test_packing import header_fixture
        header, body = header_fixture()
        fee = b"/fee-estimates"
        raw = b"/tx/"+b"a"*64+b"/raw"
        with patch.object(grpc, "secure_channel"), patch.object(
                relay, "checked_host", return_value="fixture.invalid"), patch.object(
                relay, "chain_get") as source:
            relay.start(self.b)
            server, chain = relay.start(self.a, 0, 0)
            self.addCleanup(server.stop, 0)
            self.addCleanup(chain.server_close)
            self.addCleanup(chain.shutdown)
            for path, status, payload, count in (
                    (header, 200, body, 1),
                    (fee, 200, b'{"1":1.0,'+b' '*310+b'"2":2.0}', 1),
                    (fee, 404, b"Unavailable"*20, 2),
                    (raw, 200, bytes(range(200)), 2)):
                source.return_value = status.to_bytes(2, "big")+payload
                start = len(self.b.radio.frames)
                conn = http.client.HTTPConnection("127.0.0.1", chain.server_port, timeout=4)
                try:
                    conn.request("GET", path.decode("ascii"))
                    reply = conn.getresponse()
                    self.assertEqual((reply.status, reply.read()), (status, payload))
                finally:
                    conn.close()
                source.assert_called_with(path)
                self.assertEqual(sum(f[15] == 0 for f in self.b.radio.frames[start:]), count)

    @unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
    def test_gateway_survives_unexpected_request_failure_without_replay(self):
        import grpc
        import arkrelay as relay
        from unittest.mock import patch
        with patch.object(grpc, "secure_channel") as channel, patch.object(
                relay, "checked_host", return_value="fixture.invalid"):
            rpc = channel.return_value.__enter__.return_value.unary_unary.return_value
            rpc.side_effect = [RuntimeError("internal-only"), b"ok"]
            a, b, _ = self.managed_pair(relay.attach)
            meta = {"x-user-agent":"barkd/0.9.3", "pver":"6"}
            error = a.current.call(relay.encode(relay.ROUND_METHODS[1], b"once", meta), timeout=3)
            self.assertEqual(error, (relay.FAILURE, bytes([grpc.StatusCode.UNAVAILABLE.value[0]])))
            result = a.current.call(relay.encode(relay.ROUND_STATUS, b"check", meta), timeout=3)
            self.assertEqual(result, (relay.RESULT,b"ok"))
            self.assertEqual([c.args[0] for c in rpc.call_args_list], [b"once",b"check"])
            self.assertEqual(b.reconnects, 0)
