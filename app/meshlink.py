"""Ordered, bounded Meshtastic fragments under a mutually authenticated TLS stream."""
from collections import deque
import os
import queue
import secrets
import socket
import struct
import subprocess
import threading
import time

from protocol import pack_message, unpack_message
from radio import FRAME_BYTES
from routes import network, wire_prefix

HEADER = struct.Struct("!3s8sIB")
CHUNK = FRAME_BYTES - HEADER.size
MESSAGE = struct.Struct("!BII")
LIMIT = 16384
CHAT, CALL, RESULT, FAILURE, PACKED_RESULT, COMPACT = range(6)
UNCHANGED = 6
FRESH_RESULT = 7
FLOW = 8
# Leave space for events already on the wire and payment responses while
# the peer stops accepting new offers. RPC traffic never uses this queue.
EVENT_HIGH, EVENT_LOW, EVENT_LIMIT = 32, 16, 64
# TLS 1.3 header, inner content type and AEAD tag on an unpadded record.
SINGLE = CHUNK - MESSAGE.size - 22
# Window data carries (count - 1, index) in the low four bits. An ACK
# carries (count - 1) above a four-bit receipt mask and names the base seq.
WINDOW_DATA, ACK_REQUEST, WINDOW_ACK = 0x10, 0x20, 0x40
# Negotiated by both TLS helpers. Only a data fragment can carry a complete
# receipt for the other direction. The TLS byte stream itself is unchanged.
PIGGYBACK = 0x80


def ack_window(value):
    if type(value) not in (str, int) or str(value) not in ("1", "2", "3", "4"):
        raise ValueError("BM_ACK_WINDOW must be 1, 2, 3 or 4")
    return int(value)


def piggyback_enabled(value):
    if value not in ("0", "1"):
        raise ValueError("BM_PIGGYBACK must be 0 or 1")
    return value == "1"


def client_hello(packet):
    """A routing hint only. Authentication is always the TLS helper's job."""
    if not HEADER.size+6 <= len(packet) <= FRAME_BYTES:
        return False
    magic, _, seq, op = HEADER.unpack_from(packet)
    prefix = packet[HEADER.size:HEADER.size+6]
    return (magic == b"PQ2" and seq == op == 0 and prefix[5] == 1
            and prefix[:3] in (b"\x16\x03\x01", b"\x16\x03\x03"))


def exact(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise EOFError("Link closed")
        data.extend(part)
    return bytes(data)


def wire_block(wire):
    """Drain only complete TLS records already queued on the local socket."""
    header = exact(wire, 5)
    size = int.from_bytes(header[3:], "big")
    if size > LIMIT+256:
        raise ValueError("Oversize TLS record")
    block = bytearray(header+exact(wire,size))
    # A partial following record must never hold up this flight.
    room = LIMIT+512-len(block)
    try:
        queued = wire.recv(room, socket.MSG_DONTWAIT | socket.MSG_PEEK)
    except BlockingIOError:
        queued = b""
    count = 0
    while count+5 <= len(queued):
        size = int.from_bytes(queued[count+3:count+5], "big")
        if size > LIMIT+256 or count+5+size > len(queued):
            break
        count += 5+size
    if count:
        block.extend(exact(wire,count))
    return bytes(block)


class MeshLink:
    """One TLS session. Every replacement has fresh state and its own RPCs."""

    def __init__(self, radio, side, directory="/transport", binary="/usr/local/bin/mesh-tls",
                 ack_seconds=10, retired=(), relay=True, inbox=None, tx_lock=None, window=1,
                 events=None, piggyback=False):
        self.window = ack_window(window)
        self.offer_piggyback = piggyback
        self.piggyback = False
        self.mailbox_delta = False
        self.mailbox_compact = False
        self.pending_ack = None
        self.bundled_acks = 0
        self.incoming_window = self.last_window = self.outgoing_window = None
        self.radio, self.side = radio, side
        self.inbox = radio.events if inbox is None else inbox
        self.relay = relay
        self.protocol = None
        self.network_flag = (128 if network() == "mainnet" else 0) | (0 if relay else 64)
        self.model, self.firmware, self.preset = radio.model, radio.firmware, radio.preset
        self.nonce = secrets.token_bytes(8) if side == "a" else None
        self.retired = retired
        self.events = events if events is not None else queue.Queue(EVENT_LIMIT)
        self.peer_busy = False
        self.calls = queue.Queue(4)
        self.close_lock = threading.Lock()
        self.waiters = {}
        self.call_lock, self.send_lock = threading.Lock(), threading.Lock()
        self.tx_lock = tx_lock if tx_lock is not None else threading.Lock()
        self.connected, self.stopped, self.ack = (threading.Event() for _ in range(3))
        self.next_rx = self.next_tx = self.retries = 0
        self.ack_seconds = ack_seconds
        self.started = time.monotonic()
        self.signal = None, None
        self.setup_seconds = None
        self.flight = self.stage = self.stage_since = None
        self.stats = {"tx_bytes": 0, "rx_bytes": 0, "tx_packets": 0, "rx_packets": 0}
        self.wire, wire = socket.socketpair()
        self.app, app = socket.socketpair()
        with wire, app:
            fds = (wire.fileno(), app.fileno())
            self.child = subprocess.Popen([binary, side, str(directory), *map(str, fds)],
                                          pass_fds=fds, stdin=subprocess.DEVNULL,
                                          env=dict(os.environ, BARKMESH_PROTOCOL="3",
                                                   BARKMESH_MAILBOX_DELTA="1" if relay else "0",
                                                   BARKMESH_MAILBOX_COMPACT="1" if relay else "0",
                                                   BARKMESH_PIGGYBACK="1" if piggyback else "0"))
        self.listener = threading.Thread(target=self._run, args=(self._listen,), daemon=True)
        self.listener.start()
        for fn in (self._transmit, self._decode):
            threading.Thread(target=self._run, args=(fn,), daemon=True).start()

    def _run(self, fn):
        try:
            fn()
        except Exception as error:
            if not self.stopped.is_set():
                print("Link stopped", fn.__name__, type(error).__name__)
        finally:
            self.close()

    def close(self):
        with self.close_lock:
            if self.stopped.is_set():
                return
            self.stopped.set()
        self.connected.clear()
        self.ack.set()
        for conn in (self.wire, self.app):
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
        if self.child.poll() is None:
            self.child.terminate()
        try:
            self.child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()

    def ready(self):
        return self.connected.is_set() and not self.stopped.is_set() and self.radio.ready()

    def handshake_position(self):
        # A pair may still be waiting for its last fragment. Count distinct
        # parts and acknowledged fragments, never retries or duplicate ACKs.
        parts = self.incoming_window or ()
        flight = self.flight or {}
        return (self.next_rx, self.next_tx, sum(p is not None for p in parts),
                flight.get("acked", 0) if self.outgoing_window else 0)

    def report(self):
        flight = self.flight
        rssi, snr = self.signal
        if flight and flight["acked"] == flight["total"] and time.time()-flight["at"] > 4:
            flight = None
        return dict(self.stats, retries=self.retries, setup_seconds=self.setup_seconds,
                    ack_window=self.window, frame_bytes=FRAME_BYTES, protocol=self.protocol,
                    piggyback=self.piggyback, bundled_acks=self.bundled_acks,
                    mailbox_delta=self.mailbox_delta,
                    mailbox_compact=self.mailbox_compact,
                    oversized_frames=getattr(self.radio, "oversized_frames", 0),
                    peer_busy=self.peer_busy, queued_events=self.events.qsize(),
                    rssi=rssi, snr=snr,
                    flight=flight if not self.stopped.is_set() else None, stage=self.stage,
                    stage_since=self.stage_since,
                    status="down" if self.stopped.is_set() else "hybrid" if self.ready() else "pairing",
                    role="direct" if not self.relay else "offline" if self.side == "a" else "gateway")

    def _emit(self, seq, op, chunk=b"", *, last=None):
        with self.tx_lock:
            if chunk and last is None and self.pending_ack and seq <= 0xffff:
                last = self.pending_ack[2]
                self.pending_ack = None
            if last is not None:
                # Encode two absolute sequence numbers. Never wrap or infer
                # acknowledgement from unrelated traffic or TLS contents.
                seq = (seq << 16) | last
                op |= PIGGYBACK
                self.bundled_acks += 1
            elif not chunk and self.pending_ack and self.pending_ack[:2] == (seq, op):
                self.pending_ack = None
            self._send_packet(seq, op, chunk)
            return last

    def _send_packet(self, seq, op, chunk=b""):
        packet = HEADER.pack(b"PQ2", self.nonce, seq, op) + chunk
        self.radio.send(packet)
        self.stats["tx_bytes"] += len(packet)
        self.stats["tx_packets"] += 1

    def _deliver(self, data, base, op, last, size):
        # A short final fragment is a chance to combine a reply with the
        # receipt. Publish the receipt before the helper can generate a
        # response, without holding the transmit lock across socket I/O.
        if (self.piggyback and size < CHUNK and last <= 0xffff
                and self.next_tx <= 0xffff):
            with self.tx_lock:
                delay = min(.8, self.ack_seconds / 4)
                self.pending_ack = (base, op, last, time.monotonic()+delay)
            self.wire.sendall(data)
        else:
            self.wire.sendall(data)
            self._emit(base, op)

    def _ack_timeout(self):
        if not self.piggyback:
            return .25
        with self.tx_lock:
            if self.pending_ack:
                base, op, _, deadline = self.pending_ack
                left = deadline - time.monotonic()
                if left > 0:
                    return min(.25, left)
                self.pending_ack = None
                self._send_packet(base, op)
        return .25

    def _complete_ack(self, last):
        current = self.outgoing_window
        if current is None:
            if last == self.next_tx:
                self.ack.set()
        elif last == current[0] + current[1] - 1:
            try:
                current[2].put_nowait((1 << current[1]) - 1)
            except queue.Full:
                pass  # Same probe recovery as a dropped window ACK.

    def _listen(self):
        while not self.stopped.is_set():
            try:
                packet, rssi, snr, _ = self.inbox.get(timeout=self._ack_timeout())
            except queue.Empty:
                continue
            if not HEADER.size <= len(packet) <= FRAME_BYTES:
                continue
            magic, nonce, seq, op = HEADER.unpack_from(packet)
            if magic != b"PQ2":
                continue
            if self.side == "b" and self.nonce is None:
                if nonce in self.retired or not client_hello(packet):
                    continue
                self.nonce = nonce
            if nonce != self.nonce:
                continue
            self.stats["rx_packets"] += 1
            self.stats["rx_bytes"] += len(packet)
            chunk = packet[HEADER.size:]
            last = None
            if op & PIGGYBACK:
                op &= ~PIGGYBACK
                if not self.piggyback or not chunk or op == 1:
                    continue
                seq, last = seq >> 16, seq & 0xffff
            if op > 1:
                # The larger profile supports windows during the TLS handshake.
                # Only the TLS wire sees reassembled bytes before authentication.
                if self.connected.is_set() or FRAME_BYTES == 208:
                    self._receive_window(seq, op, chunk, (rssi, snr), last)
                continue
            if (op == 0) != bool(chunk):
                continue
            if op == 1:
                if self.outgoing_window is None and seq == self.next_tx:
                    self.ack.set()
                continue
            if seq == self.next_rx and self.incoming_window is None:
                if last is not None:
                    self._complete_ack(last)
                self.signal = (rssi, snr)
                self.last_window = None
                self.next_rx += 1
                self._deliver(chunk, seq, 1, seq, len(chunk))
            elif seq == self.next_rx - 1 and self.last_window is None:
                self._emit(seq, 1)

    def _receive_window(self, seq, op, chunk, signal, last=None):
        if op & 0xc0 == WINDOW_ACK:
            current = self.outgoing_window
            count, bits = ((op >> 4) & 3) + 1, op & 15
            if (current and current[:2] == (seq, count) and not chunk
                    and 0 < bits < 1 << count):
                try:
                    current[2].put_nowait(bits)
                except queue.Full:
                    pass  # A dropped ACK is recoverable by probing.
            return
        if op & 0xf0 not in (WINDOW_DATA, WINDOW_DATA | ACK_REQUEST):
            return
        count, index = ((op >> 2) & 3) + 1, op & 3
        if (count < 2 or index >= count or not chunk
                or (index < count-1 and len(chunk) != CHUNK)):
            return
        base = seq - index
        ack = WINDOW_ACK | ((count-1) << 4)
        full = (1 << count) - 1
        if base != self.next_rx:
            if self.last_window == (base, count) and op & ACK_REQUEST:
                self._emit(base, ack | full)
            return
        if self.incoming_window is None:
            self.incoming_window = [None] * count
        parts = self.incoming_window
        if len(parts) != count:
            return
        if parts[index] is not None and parts[index] != chunk:
            raise ValueError("Conflicting radio fragment")
        if last is not None:
            self._complete_ack(last)
        parts[index] = chunk
        bits = sum(1 << i for i, part in enumerate(parts) if part is not None)
        if bits == full:
            self.signal = signal
            self.next_rx += count
            self.incoming_window = None
            self.last_window = base, count
            self._deliver(b"".join(parts), base, ack | full, base+count-1, len(parts[-1]))
        elif op & ACK_REQUEST:
            self._emit(base, ack | bits)

    def _transmit(self):
        while not self.stopped.is_set():
            self._record(wire_block(self.wire))

    def _record(self, record):
        total = (len(record) + CHUNK - 1) // CHUNK
        retries = 0
        width = self.window if self.connected.is_set() or FRAME_BYTES == 208 else 1
        start = 0
        while start < total:
            offset = start * CHUNK
            # A single ClientHello fragment establishes a new session nonce.
            first = self.side == "a" and self.next_tx == 0
            count = 1 if first else min(width, total-start)
            if count > 1:
                chunks = [record[i*CHUNK:(i+1)*CHUNK] for i in range(start, start+count)]
                retries = self._send_window(chunks, start, total, retries)
                self.next_tx += count
                start += count
                continue
            chunk = record[offset:offset+CHUNK]
            self.ack.clear()
            last = None
            for attempt in range(5):
                if self.stopped.is_set():
                    return
                if not self.radio.ready():
                    if time.monotonic() - self.started > 360 or self.connected.is_set():
                        raise ConnectionError("Peer unavailable")
                    while not self.radio.ready() and time.monotonic()-self.started < 360:
                        if self.stopped.wait(1):
                            return
                self.flight = dict(acked=offset//CHUNK, total=total, retries=retries, at=int(time.time()))
                last = self._emit(self.next_tx, 0, chunk, last=last)
                if self.ack.wait(self.ack_seconds):
                    if self.stopped.is_set():
                        return
                    break
                retries += 1
                self.retries += 1
            else:
                raise TimeoutError("Radio fragment unacknowledged")
            self.next_tx += 1
            start += 1
            self.flight = dict(acked=offset//CHUNK+1, total=total, retries=retries, at=int(time.time()))

    def _send_window(self, chunks, start, total, retries):
        count, base = len(chunks), self.next_tx
        data = WINDOW_DATA | ((count-1) << 2)
        full, confirmed = (1 << count) - 1, 0
        receipts = queue.Queue(8)
        self.outgoing_window = base, count, receipts

        def progress():
            self.flight = dict(acked=start+confirmed.bit_count(), total=total,
                               retries=retries, at=int(time.time()))

        pending = list(range(count))
        # A dropped data fragment also loses its receipt. Repeat it only on
        # retries of the original fragment, even after a partial window ACK.
        bundled = [None] * count
        try:
            for attempt in range(5):
                for i in pending:
                    if self.stopped.is_set() or not self.radio.ready():
                        raise ConnectionError("Peer unavailable")
                    if attempt:
                        retries += 1
                        self.retries += 1
                    progress()
                    request = ACK_REQUEST if i == pending[-1] else 0
                    bundled[i] = self._emit(base+i, data | i | request, chunks[i], last=bundled[i])
                # A replacement handshake expires after three idle intervals.
                # Probe a lost trigger before then, even in a four-packet group.
                intervals = len(pending) if self.connected.is_set() else min(2, len(pending))
                deadline = time.monotonic() + self.ack_seconds * intervals
                while not self.stopped.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        # If the receipt was lost, retry just its trigger. A
                        # partial response will tell us which gaps to fill.
                        pending = pending[-1:]
                        break
                    try:
                        bits = receipts.get(timeout=min(.25, remaining))
                    except queue.Empty:
                        continue
                    if not bits & ~confirmed:
                        continue
                    confirmed |= bits
                    progress()
                    if confirmed == full:
                        return retries
                    pending = [i for i in range(count) if not confirmed & (1 << i)]
                    break
            raise TimeoutError("Radio window unacknowledged")
        finally:
            self.outgoing_window = None

    def enqueue(self, text):
        event = (text, *self.signal, int(time.time()))
        # Never block the sole TLS reader. A peer that overruns even the
        # reserve terminates this session instead of stranding RPC waiters.
        self.events.put_nowait(event)

    def _flow(self):
        # Send only transitions. Run outside the reader and station threads
        # so neither slow socket writes nor wallet calls can stall the other.
        paused = False
        while not self.stopped.is_set():
            depth = self.events.qsize()
            if (not paused and depth >= EVENT_HIGH) or (paused and depth <= EVENT_LOW):
                paused = not paused
                self.write(FLOW, 0, bytes([paused]))
            self.stopped.wait(.25)

    def _decode(self):
        ready = exact(self.app, 1)[0]
        if (ready not in (1, 3, 0x83, 0x43, 0xc3, 0x63, 0xe3) or
                (ready & 0x80 and not self.offer_piggyback) or
                (ready & 0x40 and not self.relay)):
            raise ConnectionError("TLS was not established")
        self.piggyback = bool(ready & 0x80)
        self.mailbox_delta = bool(ready & 0x40)
        self.mailbox_compact = bool(ready & 0x20)
        self.protocol = 2 if ready == 1 else 3
        self.setup_seconds = round(time.monotonic()-self.started, 1)
        self.connected.set()
        if self.protocol == 3:
            threading.Thread(target=self._run, args=(self._flow,), daemon=True).start()
        while not self.stopped.is_set():
            op, ident, size = MESSAGE.unpack(exact(self.app, MESSAGE.size))
            if op & 192 != self.network_flag:
                raise ValueError("Peer network or wallet mode mismatch")
            op &= 63
            if size > LIMIT:
                raise ValueError("Frame too large")
            body = exact(self.app, size)
            if op == CHAT and ident == 0 and body.startswith((wire_prefix()+"|").encode()) and size <= 200:
                self.enqueue(body.decode("ascii"))
            elif op == COMPACT and ident == 0 and size <= SINGLE:
                self.enqueue(unpack_message(body))
            elif self.protocol == 3 and op == FLOW and ident == 0 and body in (b"\x00", b"\x01"):
                self.peer_busy = body == b"\x01"
            elif self.relay and self.side == "b" and op == CALL and ident:
                self.calls.put_nowait((ident, body))
            elif self.relay and self.side == "a" and op in (
                    RESULT, FAILURE, PACKED_RESULT, UNCHANGED, FRESH_RESULT) and ident:
                waiter = self.waiters.get(ident)
                if waiter is not None:
                    waiter.put_nowait((op, body))
            else:
                raise ValueError("Unexpected link direction")

    def write(self, op, ident, body):
        if not self.ready() or len(body) > LIMIT:
            raise ConnectionError("Link unavailable or frame too large")
        with self.send_lock:
            self.app.sendall(MESSAGE.pack(op | self.network_flag, ident, len(body)) + body)

    def send(self, text):
        if text.startswith(tuple(wire_prefix()+"|"+op+"|" for op in "RCADGS")) or (
                len(text) > SINGLE and text.startswith(wire_prefix()+"|T|")):
            return self.write(COMPACT, 0, pack_message(text))
        self.write(CHAT, 0, text.encode("ascii"))

    def call(self, body, timeout=480, stage="chain"):
        if not self.relay:
            raise ConnectionError("This session carries no wallet RPCs")
        # One in-flight RPC. Only TLS fragments are retried, never an application request.
        with self.call_lock:
            if not self.connected.wait(1):
                raise ConnectionError("Pairing in progress")
            ident = secrets.randbelow(0xffffffff) + 1
            waiter = self.waiters[ident] = queue.Queue(1)
            try:
                self.stage_since = int(time.time())
                self.stage = stage
                self.write(CALL, ident, body)
                deadline = time.monotonic() + timeout
                while self.ready() and time.monotonic() < deadline:
                    try:
                        return waiter.get(timeout=.5)
                    except queue.Empty:
                        pass
                raise TimeoutError("No relay response")
            finally:
                self.stage = self.stage_since = None
                self.waiters.pop(ident, None)


class ReconnectingLink:
    """Keep the serial device and station sockets while replacing a dead TLS session."""

    def __init__(self, radio, side, on_session, delay=3, **options):
        self.side, self.on_session = side, on_session
        self.model, self.firmware, self.preset = radio.model, radio.firmware, radio.preset
        self.stopped = threading.Event()
        self.reconnects = 0
        self.retired = deque(maxlen=32)
        self.tx_lock = threading.Lock()
        # Only authenticated application events survive. Calls, pending
        # replies, encrypted fragments and compression state are per session.
        self.events = queue.Queue(EVENT_LIMIT)
        self.current = self._new(radio, options)
        self.on_session(self.current)
        self.worker = threading.Thread(target=self._watch, args=(radio, delay, options), daemon=True)
        self.worker.start()

    def _new(self, radio, options):
        inbox = queue.Queue(32) if self.side == "b" else None
        return MeshLink(radio, self.side, inbox=inbox, tx_lock=self.tx_lock, events=self.events,
                        retired=tuple(self.retired), **options)

    def _serve_b(self, radio, options):
        """One serial reader. At most one private handshake alongside the live session."""
        pending = proposed = progress = None
        deadline = 0
        while not self.stopped.is_set() and not self.current.stopped.is_set():
            live = self.current
            if pending is not None:
                if pending.connected.is_set() and not pending.stopped.is_set():
                    # The helper verified the pinned client. Only now can this
                    # session replace the old one or have a gateway attached.
                    if live.nonce is not None:
                        self.retired.append(live.nonce)
                    self.current, pending = pending, None
                    live.close()
                    if self.stopped.is_set():
                        self.current.close()
                        return
                    self.on_session(self.current)
                    self.reconnects += 1
                    continue
                position = pending.handshake_position()
                if position != progress:
                    progress, deadline = position, time.monotonic()+3*pending.ack_seconds
                if pending.stopped.is_set() or time.monotonic() >= deadline:
                    # A legitimate retry starts with a fresh session nonce.
                    self.retired.append(proposed)
                    pending.close()
                    pending = None
            try:
                event = radio.events.get(timeout=.025 if pending else .2)
            except queue.Empty:
                continue
            packet = event[0]
            if not HEADER.size <= len(packet) <= FRAME_BYTES:
                continue
            nonce = HEADER.unpack_from(packet)[1]
            target = live
            if live.nonce is not None and nonce != live.nonce:
                if pending is None:
                    if nonce in self.retired or not client_hello(packet):
                        continue
                    try:
                        pending = self._new(radio, options)
                    except OSError:
                        continue
                    proposed, progress = nonce, None
                if nonce != proposed:
                    continue
                target = pending
            try:
                target.inbox.put_nowait(event)
            except queue.Full:
                pass  # The sender retries unacknowledged radio fragments.
        if pending is not None:
            pending.close()
        if self.stopped.is_set():
            self.current.close()

    def _watch(self, radio, delay, options):
        backoff = delay
        while not self.stopped.is_set():
            if self.side == "b":
                self._serve_b(radio, options)
            old = self.current
            old.stopped.wait()
            old.listener.join()
            if old.nonce is not None:
                self.retired.append(old.nonce)
            if old.setup_seconds is not None:
                backoff = delay
            while not self.stopped.wait(backoff):
                backoff = min(120, backoff*2)
                try:
                    link = self._new(radio, options)
                except OSError as exc:
                    print("Pairing unavailable", type(exc).__name__)
                    continue
                self.current = link
                if self.stopped.is_set():
                    link.close()
                    return
                self.on_session(link)
                self.reconnects += 1
                break

    def close(self):
        self.stopped.set()
        self.current.close()
        self.worker.join(timeout=6)

    def ready(self):
        return self.current.ready()

    @property
    def peer_busy(self):
        return self.current.peer_busy

    def send(self, text):
        self.current.send(text)

    def call(self, body, timeout=480, stage="chain"):
        return self.current.call(body,timeout=timeout,stage=stage)

    def report(self):
        return dict(self.current.report(), reconnects=self.reconnects)
