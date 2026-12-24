"""One serial device, one pinned peer. Never read channel settings or private keys."""
import base64
import hashlib
import os
import queue
import re
import time


def frame_bytes(value):
    if value not in ("200", "208", "216", "217", "218", "219"):
        raise ValueError("BM_FRAME_BYTES must be 200, 208 or 216 through 219")
    return int(value)


def hop_limit(value):
    if type(value) is not str or value not in tuple(str(n) for n in range(8)):
        raise ValueError("BM_HOP_LIMIT must be 0 through 7")
    return int(value)


FRAME_BYTES = frame_bytes(os.getenv("BM_FRAME_BYTES", "200"))
HOP_LIMIT = hop_limit(os.getenv("BM_HOP_LIMIT", "1"))


def fingerprint(key):
    raw = base64.b64decode(key, validate=True) if isinstance(key, str) else key
    if not raw or len(raw) != 32 or not any(raw):
        raise ValueError("Missing public identity")
    return hashlib.sha256(raw).hexdigest()


def directed(packet, own, peer, pin):
    if (packet.get("from") != peer or packet.get("to") != own or
            packet.get("viaMqtt") or packet.get("via_mqtt") or
            packet.get("pkiEncrypted", packet.get("pki_encrypted")) is not True):
        return False
    public = packet.get("publicKey") or packet.get("public_key")
    return not public or fingerprint(public) == pin


class Radio:
    oversized_frames = 0

    def __init__(self):
        from meshtastic.serial_interface import SerialInterface
        from meshtastic.protobuf import portnums_pb2
        from pubsub import pub

        self.own = int(os.environ["OWN"], 16)
        self.peer = int(os.environ["PEER"], 16)
        self.pin = os.environ["PIN"]
        if (not 0 < self.peer < 0xfffffffe or self.peer == self.own or
                not re.fullmatch("[a-f0-9]{64}", self.pin)):
            raise ValueError("Invalid pairing")
        self.events = queue.Queue(maxsize=32)
        self.port = portnums_pb2.PortNum.PRIVATE_APP
        self.radio = SerialInterface(devPath="/dev/radio")
        cfg = self.radio.localNode.localConfig.lora
        if self.radio.myInfo.my_node_num != self.own or not cfg.tx_enabled:
            raise RuntimeError("Wrong local node or TX disabled")
        owner = self.radio.getMyUser()
        self.model = owner["hwModel"]
        self.identity_pin = fingerprint(owner["publicKey"])
        self.firmware = self.radio.metadata.firmware_version
        self.preset = int(cfg.modem_preset)
        pub.subscribe(self.receive, "meshtastic.receive")

    def ready(self):
        node = self.radio.nodesByNum.get(self.peer, {})
        public = node.get("user", {}).get("publicKey")
        return (self.radio.isConnected.is_set() and bool(public) and
                fingerprint(public) == self.pin)

    def send(self, frame):
        if not self.ready():
            raise RuntimeError("Pinned peer unavailable")
        full = isinstance(frame, bytes) and frame.startswith(b"PQ2") and len(frame) >= 16
        slim = isinstance(frame, bytes) and frame[:1] >= b"\x80" and len(frame) >= 8
        if not (full or slim) or len(frame) > FRAME_BYTES:
            raise ValueError("Expected a protected fragment")
        self.radio.sendData(frame, destinationId=self.peer, portNum=self.port,
                            wantAck=False, hopLimit=HOP_LIMIT, pkiEncrypted=True)

    def receive(self, packet, interface):
        if interface is not self.radio:
            return
        d = packet.get("decoded", {})
        if d.get("portnum") not in ("PRIVATE_APP", self.port):
            return
        try:
            if not self.ready() or not directed(packet, self.own, self.peer, self.pin):
                return
            raw = d.get("payload")
            full = isinstance(raw, bytes) and raw.startswith(b"PQ2") and len(raw) >= 16
            slim = isinstance(raw, bytes) and raw[:1] >= b"\x80" and len(raw) >= 8
            if full or slim:
                if len(raw) > FRAME_BYTES:
                    self.oversized_frames += 1
                    return
                self.events.put_nowait((raw, packet.get("rxRssi"), packet.get("rxSnr"), int(time.time())))
        except (ValueError, queue.Full):
            return
