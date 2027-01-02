"""Short-lived Gateway mailbox notifications. A hint never confirms payment."""
import os
import secrets
import threading
import time

from routes import egress

WATCH_READ = b"\x1e"  # reserved relay method, followed by a watch ID and ReadMailbox
STOP = WATCH_READ + bytes(4)  # reserved zero ID, no mailbox request
NOTICE = 9
ACTIVE, READY, END = b"A", b"R", b"E"
TTL = 900
PREFETCH_TTL = 15
READ = "/mailbox_server.MailboxService/ReadMailbox"
SUBSCRIBE = "/mailbox_server.MailboxService/SubscribeMailbox"


def enabled():
    return os.getenv("BM_MAILBOX_WATCH", "0") in ("1", "persistent") and egress() == "tor"


MODES = ("scheduled", "window", "persistent")


class Inbox:
    """Station A preference. The operator sets the maximum access, even after restart."""
    def __init__(self, db):
        self.db = db
        self.stop_until = 0
        self.maximum = "scheduled"
        if enabled():
            self.maximum = "persistent" if os.getenv("BM_MAILBOX_WATCH") == "persistent" else "window"
        self.allowed = MODES[:MODES.index(self.maximum)+1]
        db.execute("CREATE TABLE IF NOT EXISTS inbox_mode (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT)")
        saved = db.execute("SELECT mode FROM inbox_mode WHERE id=1").fetchone()
        self.mode = self.maximum if not saved else saved[0]
        if self.mode not in self.allowed:
            self.mode = "scheduled"

    def report(self):
        return dict(mode=self.mode, maximum=self.maximum,
                    stop_pending=time.monotonic() < self.stop_until)

    def select(self, link, mode):
        retry = mode == "retry-stop"
        if link.protocol != 3 or (not retry and mode not in self.allowed):
            raise ValueError("Inbox mode unavailable on this pair")
        watch = link.mailwatch
        if mode != "scheduled" and watch is None:
            raise ValueError("Mailbox watch unavailable")
        if retry:
            if time.monotonic() >= self.stop_until:
                raise ValueError("No pending watch stop")
        elif mode != self.mode:
            # Persist first. A lost reply cannot restore a more permissive preference.
            self.db.execute("INSERT OR REPLACE INTO inbox_mode VALUES (1,?)", (mode,))
            lower = MODES.index(mode) < MODES.index(self.mode)
            self.mode = mode
            self.stop_until = time.monotonic()+TTL if lower and watch is not None else 0
        else:
            return self.report()
        if self.stop_until:
            watch.reset()
            from meshlink import RESULT
            try:
                if link.call(STOP, timeout=30, stage="mailbox") != (RESULT, b""):
                    raise OSError()
            except OSError:
                raise ValueError("Saved on A. Stop unconfirmed on B. A previous watch may run for up to 15 minutes.") from None
            self.stop_until = 0
        return self.report()


class Receiver:
    """One pending receive window, bound to a single authenticated session."""
    def __init__(self):
        self.lock = threading.Condition()
        self.persistent = enabled() and os.getenv("BM_MAILBOX_WATCH") == "persistent"
        self.wake_ns = None
        self.wakeups = self.credits = 0
        self.last_dispatch_us = self.last_credit_ms = None
        self.token = 0
        self.until = 0
        self.phase = "idle"

    def reset(self):
        with self.lock:
            self.token = self.until = 0
            self.phase = "idle"
            self.wake_ns = None
            self.lock.notify_all()

    def request(self):
        with self.lock:
            self.token = secrets.randbelow(0xffffffff)+1
            self.until = time.monotonic()+TTL
            self.phase = "queued"
            self.lock.notify_all()

    def wait_active(self, timeout):
        """Give a live subscription time to signal without consuming its notice."""
        with self.lock:
            limit = min(timeout, self.until-time.monotonic())
            if self.phase != "active" or limit <= 0:
                return False
            self.lock.wait_for(lambda: self.phase != "active", timeout=limit)
            return True

    def status(self):
        with self.lock:
            return self.phase if time.monotonic() < self.until else "idle"

    def take(self):
        with self.lock:
            if time.monotonic() >= self.until:
                return None
            if self.phase == "queued":
                self.phase = "opening"
                return "open"
            if self.phase == "ready":
                self.last_dispatch_us = (time.monotonic_ns()-self.wake_ns)//1_000
                self.phase = "idle"
                return "sync"

    def wrap(self, request, limit):
        with self.lock:
            if self.phase != "opening" or time.monotonic() >= self.until or len(request)+5 > limit:
                return request
            self.phase = "sent"
            if self.persistent:
                # A nonempty read or lost ACTIVE must not stall rearming for 15 min.
                self.until = min(self.until, time.monotonic()+30)
            return WATCH_READ+self.token.to_bytes(4,"big")+request

    def notice(self, ident, body):
        with self.lock:
            if ident != self.token or self.phase not in ("sent","active") or time.monotonic() >= self.until:
                return
            if self.persistent and body == ACTIVE and self.phase == "sent":
                self.until = time.monotonic()+TTL
            if body == READY:
                self.wake_ns = time.monotonic_ns()
                self.wakeups += 1
            self.phase = {ACTIVE:"active", READY:"ready", END:"idle"}[body]
            self.lock.notify_all()
            return body == READY

    def confirmed(self):
        with self.lock:
            if self.wake_ns is not None:
                self.last_credit_ms = (time.monotonic_ns()-self.wake_ns)//1_000_000
                self.wake_ns = None
                self.credits += 1

    def metrics(self):
        with self.lock:
            return dict(wakeups=self.wakeups, credited_wakes=self.credits,
                        last_dispatch_us=self.last_dispatch_us, last_credit_ms=self.last_credit_ms)

    def finish_open(self):
        with self.lock:
            if self.phase == "opening":
                self.phase = "idle"


class Subscription:
    """B subscribes on the existing Tor channel. Never keep or forward stream data."""
    def __init__(self, link):
        self.link = link
        self.stream = None
        self.pending = self.claimed = None
        self.counts = dict(attempts=0, hits=0, expired=0, mismatches=0, failed=0, discarded=0)
        self.lock = threading.Lock()

    def status(self):
        with self.lock:
            return "active" if self.stream is not None and self.link.ready() else "idle"

    def metrics(self):
        with self.lock:
            return dict(self.counts)

    def cancel(self):
        with self.lock:
            old, self.stream = self.stream, None
            claimed, self.claimed = self.claimed, None
            self._discard()
        if claimed is not None:
            claimed.cancel()
        if old is not None:
            old.cancel()

    def _discard(self, reason="discarded"):
        if self.pending:
            self.counts[reason] += 1
            _, _, future, timer = self.pending
            self.pending = None
            timer.cancel()
            future.cancel()

    def expire(self, future):
        with self.lock:
            if self.pending and self.pending[2] is future:
                self._discard("expired")

    def prefetch(self, stream, channel, request, metadata):
        with self.lock:
            if self.stream is not stream or not self.link.ready():
                return
            self._discard()
            deadline = time.monotonic()+PREFETCH_TTL
            self.counts["attempts"] += 1
            try:
                future = channel.unary_unary(READ).future(request, metadata=metadata, timeout=PREFETCH_TTL)
            except Exception:
                self.counts["failed"] += 1
                return
            timer = threading.Timer(PREFETCH_TTL, self.expire, (future,))
            timer.daemon = True
            self.pending = ((request, tuple(metadata)), deadline, future, timer)
            timer.start()

    def consume(self, request, metadata):
        """Only the next authenticated mailbox read on this link can claim it."""
        with self.lock:
            if not self.pending:
                return None
            key, deadline, future, timer = self.pending
            left = deadline-time.monotonic()
            if left <= 0:
                self._discard("expired")
                return None
            if not self.link.ready():
                self._discard()
                return None
            if key != (request, tuple(metadata)):
                self._discard("mismatches")
                return None
            self.pending = None
            self.claimed = future
            timer.cancel()
        try:
            result = future.result(timeout=left)
        except Exception:
            result = None
            future.cancel()
        with self.lock:
            if self.claimed is not future:
                self.counts["discarded"] += 1
                return None
            self.claimed = None
            if result and time.monotonic() < deadline and self.link.ready():
                self.counts["hits"] += 1
                return result
            self.counts["failed"] += 1
        return None

    def start(self, channel, ident, request, metadata):
        self.cancel()
        if not enabled() or not self.link.ready():
            return
        stream = channel.unary_stream(SUBSCRIBE)(request, metadata=metadata, timeout=TTL)
        with self.lock:
            # The link can close while gRPC opens the stream.
            if not self.link.ready():
                stream.cancel()
                return
            self.stream = stream
        threading.Thread(target=self.listen, args=(ident,stream,channel,request,metadata), daemon=True).start()

    def listen(self, ident, stream, channel=None, request=None, metadata=()):
        outcome = END
        try:
            stream.initial_metadata()
            if stream.is_active():
                self.send(stream,ident,ACTIVE)
            for message in stream:
                if message:
                    outcome = READY
                    if os.getenv("BM_MAILBOX_PREFETCH") == "1" and enabled():
                        # Start asynchronously. A failed speculative read must
                        # never suppress READY or substitute for a fresh read.
                        self.prefetch(stream, channel, request, metadata)
                    break
        except Exception:
            # A stream error must not interrupt the request relay or expose metadata.
            pass
        finally:
            stream.cancel()
            self.send(stream,ident,outcome)
            with self.lock:
                if self.stream is stream:
                    self.stream = None

    def send(self, stream, ident, body):
        with self.lock:
            if self.stream is not stream or not self.link.ready():
                return
        try:
            self.link.write(NOTICE,ident,body)
        except OSError:
            pass
