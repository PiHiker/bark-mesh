"""One serial device, one pinned peer. Never read channel settings or private keys."""
import base64
import hashlib
import os
import queue
import re
import time


def frame_bytes(value):
    if value not in ("200", "208"):
        raise ValueError("BM_FRAME_BYTES must be 200 or 208")
    return int(value)


FRAME_BYTES = frame_bytes(os.getenv("BM_FRAME_BYTES", "200"))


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
        self.model = self.radio.getMyUser()["hwModel"]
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
        if not isinstance(frame, bytes) or not frame.startswith(b"PQ2") or not 16 <= len(frame) <= FRAME_BYTES:
            raise ValueError("Expected a protected fragment")
        self.radio.sendData(frame, destinationId=self.peer, portNum=self.port,
                            wantAck=False, hopLimit=1, pkiEncrypted=True)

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
            if isinstance(raw, bytes) and raw.startswith(b"PQ2") and len(raw) >= 16:
                if len(raw) > FRAME_BYTES:
                    self.oversized_frames += 1
                    return
                self.events.put_nowait((raw, packet.get("rxRssi"), packet.get("rxSnr"), int(time.time())))
        except (ValueError, queue.Full):
            return
