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
from routes import network, wire_prefix

HEADER = struct.Struct("!3s8sIB")
CHUNK = 200 - HEADER.size
MESSAGE = struct.Struct("!BII")
LIMIT = 16384
CHAT, CALL, RESULT, FAILURE, PACKED_RESULT, COMPACT = range(6)
UNCHANGED = 6
# TLS 1.3 header, inner content type and AEAD tag on an unpadded record.
SINGLE = CHUNK - MESSAGE.size - 22


def exact(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise EOFError("Link closed")
        data.extend(part)
    return bytes(data)


class MeshLink:
    """One TLS session. Every replacement has fresh state and its own RPCs."""

    def __init__(self, radio, side, directory="/transport", binary="/usr/local/bin/mesh-tls",
                 ack_seconds=10, retired=(), relay=True):
        self.radio, self.side = radio, side
        self.relay = relay
        self.network_flag = (128 if network() == "mainnet" else 0) | (0 if relay else 64)
        self.model, self.firmware, self.preset = radio.model, radio.firmware, radio.preset
        self.nonce = secrets.token_bytes(8) if side == "a" else None
        self.retired = retired
        self.events, self.calls = queue.Queue(32), queue.Queue(4)
        self.waiters = {}
        self.call_lock, self.send_lock, self.tx_lock = (threading.Lock() for _ in range(3))
        self.connected, self.stopped, self.ack = (threading.Event() for _ in range(3))
        self.next_rx = self.next_tx = self.retries = 0
        self.ack_seconds = ack_seconds
        self.last_authenticated = self.started = time.monotonic()
        self.signal = None, None
        self.setup_seconds = None
        self.flight = self.stage = None
        self.stats = {"tx_bytes": 0, "rx_bytes": 0, "tx_packets": 0, "rx_packets": 0}
        self.wire, wire = socket.socketpair()
        self.app, app = socket.socketpair()
        with wire, app:
            fds = (wire.fileno(), app.fileno())
            self.child = subprocess.Popen([binary, side, str(directory), *map(str, fds)],
                                          pass_fds=fds, stdin=subprocess.DEVNULL)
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
        self.child.wait(timeout=5)

    def ready(self):
        return self.connected.is_set() and not self.stopped.is_set() and self.radio.ready()

    def report(self):
        flight = self.flight
        if flight and flight["acked"] == flight["total"] and time.time()-flight["at"] > 4:
            flight = None
        return dict(self.stats, retries=self.retries, setup_seconds=self.setup_seconds,
                    flight=flight if not self.stopped.is_set() else None, stage=self.stage,
                    status="down" if self.stopped.is_set() else "hybrid" if self.ready() else "pairing",
                    role="direct" if not self.relay else "offline" if self.side == "a" else "gateway")

    def _emit(self, seq, op, chunk=b""):
        packet = HEADER.pack(b"PQ2", self.nonce, seq, op) + chunk
        with self.tx_lock:
            self.radio.send(packet)
            self.stats["tx_bytes"] += len(packet)
            self.stats["tx_packets"] += 1

    def _listen(self):
        proposed = None
        while not self.stopped.is_set():
            try:
                packet, rssi, snr, _ = self.radio.events.get(timeout=.25)
            except queue.Empty:
                continue
            if not HEADER.size <= len(packet) <= 200:
                continue
            magic, nonce, seq, op = HEADER.unpack_from(packet)
            if magic != b"PQ2" or op not in (0, 1) or (op == 0) != (len(packet) > HEADER.size):
                continue
            if self.side == "b" and nonce != self.nonce:
                # Only the pinned radio's first TLS ClientHello fragment may
                # signal a new session. Never carry data or RPCs across it.
                chunk = packet[HEADER.size:]
                if (op or seq or nonce in self.retired or len(chunk) < 6
                        or chunk[:3] not in (b"\x16\x03\x01", b"\x16\x03\x03") or chunk[5] != 1):
                    continue
                if self.nonce is not None:
                    if self.connected.is_set():
                        # A first fragment is not authenticated by TLS. Require
                        # a retry spaced like a radio timeout during a quiet
                        # interval. A single late fragment cannot end the session.
                        now = time.monotonic()
                        if (proposed is None or proposed[0] != nonce
                                or self.last_authenticated >= proposed[1]
                                or now-proposed[1] > 3*self.ack_seconds):
                            proposed = (nonce, now)
                            continue
                        if now-proposed[1] < self.ack_seconds/2:
                            continue
                    return  # A will retry this unacknowledged fragment.
                self.nonce = nonce
            if nonce != self.nonce:
                continue
            self.stats["rx_packets"] += 1
            self.stats["rx_bytes"] += len(packet)
            if op == 1:
                if seq == self.next_tx:
                    self.ack.set()
                continue
            if seq == self.next_rx:
                self.signal = (rssi, snr)
                self.wire.sendall(packet[HEADER.size:])
                self.next_rx += 1
            if seq == self.next_rx - 1:
                self._emit(seq, 1)

    def _transmit(self):
        while not self.stopped.is_set():
            # The helper emits a TLS stream. A recv() boundary has no relation
            # to a record boundary. Count fragments of one complete record.
            header = exact(self.wire, 5)
            size = int.from_bytes(header[3:], "big")
            if size > 16384 + 256:
                raise ValueError("Oversize TLS record")
            record = header + exact(self.wire, size)
            self._record(record)

    def _record(self, record):
        total = (len(record) + CHUNK - 1) // CHUNK
        retries = 0
        for offset in range(0, len(record), CHUNK):
            chunk = record[offset:offset+CHUNK]
            self.ack.clear()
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
                self._emit(self.next_tx, 0, chunk)
                if self.ack.wait(self.ack_seconds):
                    if self.stopped.is_set():
                        return
                    break
                retries += 1
                self.retries += 1
            else:
                raise TimeoutError("Radio fragment unacknowledged")
            self.next_tx += 1
            self.flight = dict(acked=offset//CHUNK+1, total=total, retries=retries, at=int(time.time()))

    def _decode(self):
        if exact(self.app, 1) != b"\x01":
            raise ConnectionError("TLS was not established")
        self.setup_seconds = round(time.monotonic()-self.started, 1)
        self.last_authenticated = time.monotonic()
        self.connected.set()
        while not self.stopped.is_set():
            op, ident, size = MESSAGE.unpack(exact(self.app, MESSAGE.size))
            if op & 192 != self.network_flag:
                raise ValueError("Peer network or wallet mode mismatch")
            op &= 63
            if size > LIMIT:
                raise ValueError("Frame too large")
            body = exact(self.app, size)
            self.last_authenticated = time.monotonic()
            if op == CHAT and ident == 0 and body.startswith((wire_prefix()+"|").encode()) and size <= 200:
                self.events.put_nowait((body.decode("ascii"), *self.signal, int(time.time())))
            elif op == COMPACT and ident == 0 and size <= SINGLE:
                self.events.put_nowait((unpack_message(body), *self.signal, int(time.time())))
            elif self.relay and self.side == "b" and op == CALL and ident:
                self.calls.put_nowait((ident, body))
            elif self.relay and self.side == "a" and op in (RESULT, FAILURE, PACKED_RESULT, UNCHANGED) and ident:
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
        if len(text) > SINGLE and text.startswith(tuple(wire_prefix()+"|"+op+"|" for op in "RCAT")):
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
                self.stage = None
                self.waiters.pop(ident, None)


class ReconnectingLink:
    """Keep the serial device and station sockets while replacing a dead TLS session."""

    def __init__(self, radio, side, on_session, delay=3, **options):
        self.side, self.on_session = side, on_session
        self.model, self.firmware, self.preset = radio.model, radio.firmware, radio.preset
        self.stopped = threading.Event()
        self.reconnects = 0
        self.retired = deque(maxlen=32)
        self.current = MeshLink(radio, side, **options)
        self.on_session(self.current)
        self.worker = threading.Thread(target=self._watch, args=(radio, delay, options), daemon=True)
        self.worker.start()

    def _watch(self, radio, delay, options):
        backoff = delay
        while not self.stopped.is_set():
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
                    link = MeshLink(radio, self.side, retired=tuple(self.retired), **options)
                except OSError as exc:
                    print("Pairing unavailable", type(exc).__name__)
                    continue
                self.current = link
                if self.stopped.is_set():
                    link.close()
                    return
                self.reconnects += 1
                self.on_session(link)
                break

    def close(self):
        self.stopped.set()
        self.current.close()
        self.worker.join(timeout=6)

    @property
    def events(self):
        return self.current.events

    def ready(self):
        return self.current.ready()

    def send(self, text):
        self.current.send(text)

    def call(self, body):
        return self.current.call(body)

    def report(self):
        return dict(self.current.report(), reconnects=self.reconnects)
