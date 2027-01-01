"""Short-lived settlement hints. No invoice or preimage storage."""
import hashlib
import os
import threading
import time

from routes import lightning_enabled, network

READY = b"L"
TTL = 900
START = "/bark_server.ArkService/StartLightningReceive"
CHECK = "/bark_server.ArkService/CheckLightningPayment"
RECEIVE = "/bark_server.ArkService/CheckLightningReceive"


def mainnet_receive():
    return (os.getenv("BM_LIGHTNING_AUTO") == "receive" and network() == "mainnet"
            and os.getenv("LINK_MODE") == "hybrid" and lightning_enabled())


def enabled():
    return mainnet_receive() or (os.getenv("BM_LIGHTNING_AUTO") == "1"
            and network() == "signet" and lightning_enabled())


# The station handles wallet commands serially. Its local gRPC relay runs
# on a separate thread during the invoice call. Never mark a manual invoice.
issuing = threading.Event()


def requested(method):
    if mainnet_receive():
        return method==START and issuing.is_set()
    return method in (START,CHECK) and enabled()


def token(key):
    # A collision can only prompt another local check.
    return int.from_bytes(hashlib.sha256(b"ln-ready"+key).digest()[:4],"big") or 1


class Waits:
    """One bounded Tor watch per hash on this authenticated session."""
    def __init__(self, link):
        self.link = link
        self.lock = threading.Lock()
        self.pending = {}
        self.counts = dict(started=0, completed=0, errors=0, written=0, retries=0)

    def cancel(self):
        # Cancel outside the lock since a callback may run synchronously.
        with self.lock:
            pending,self.pending = self.pending,{}
        for future in pending.values():
            future.cancel()

    def metrics(self):
        with self.lock:
            return dict(self.counts,active=len(self.pending))

    def start(self, channel, method, payload, metadata, response):
        if not enabled() or method not in (START,CHECK) or (method==CHECK and mainnet_receive()):
            return
        # Bark 0.9.3 field 1 is the 32-byte payment hash. Only watch a
        # pending outgoing payment, never an already final response.
        if (len(payload)<34 or payload[:2]!=b"\x0a\x20" or
                (method==CHECK and response!=b"\x0a\x00")):
            return
        ident = token(payload[2:34])
        with self.lock:
            if not self.link.ready() or ident in self.pending or len(self.pending)>=12:
                return
            target = RECEIVE if method==START else CHECK
            rpc = channel.unary_unary(target)
            request = payload[:34]+b"\x10\x01"
            deadline = time.monotonic()+TTL
            future = rpc.future(request, metadata=metadata, timeout=TTL)
            self.pending[ident] = future
            self.counts["started"] += 1
        if method==START and mainnet_receive():
            future.add_done_callback(lambda f: self.receive_done(
                ident, f, rpc, request, metadata, deadline))
        else:
            future.add_done_callback(lambda f: self.done(ident,f,method))

    def receive_done(self, ident, future, rpc, request, metadata, deadline):
        # Retry only the read-only CheckLightningReceive. Reuse the Tor channel,
        # original deadline and slot. Neither invoice creation nor sync is retried.
        try:
            error = future.exception()
            unavailable = error is not None and error.code().name=="UNAVAILABLE"
        except Exception:
            unavailable = False
        if unavailable:
            retry = None
            with self.lock:
                if self.pending.get(ident) is not future:
                    return
                remaining = deadline-time.monotonic()
                if remaining>0 and self.link.ready():
                    try:
                        retry = rpc.future(request, metadata=metadata,
                                           timeout=remaining, wait_for_ready=True)
                    except Exception:
                        pass  # Report the original failure through done().
                    else:
                        self.pending[ident] = retry
                        self.counts["retries"] += 1
            if retry is not None:
                retry.add_done_callback(lambda f: self.done(ident,f,START))
                return
        self.done(ident, future, START)

    def done(self, ident, future, method):
        with self.lock:
            if self.pending.get(ident) is not future:
                return
            del self.pending[ident]
        try:
            result = future.result()
            if method==CHECK and result==b"\x0a\x00":
                return  # Pending is not a state change.
            if result and self.link.ready():
                with self.lock:
                    self.counts["completed"] += 1
                # Keep radio writes off the gRPC completion thread.
                threading.Thread(target=self.notify,args=(ident,),daemon=True).start()
        except Exception:
            with self.lock:
                self.counts["errors"] += 1

    def notify(self, ident):
        import mailwatch
        try:
            self.link.write(mailwatch.NOTICE,ident,READY)
            with self.lock:
                self.counts["written"] += 1
        except OSError:
            with self.lock:
                self.counts["errors"] += 1
