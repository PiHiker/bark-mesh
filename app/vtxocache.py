"""Read only the Ark output subset of Bark 0.9.3's mailbox_server.proto."""
from contextvars import ContextVar
import hashlib
import threading
import time

from google.protobuf import descriptor_pb2, message_factory
from google.protobuf.message import DecodeError


def mailbox_schema():
    # Narrow projection. Any additional fields, variants or non-canonical
    # wire encodings fail the byte-for-byte round trip and bypass the cache.
    field = descriptor_pb2.FieldDescriptorProto
    file = descriptor_pb2.FileDescriptorProto(name="ark_outputs.proto", syntax="proto3")
    outputs = file.message_type.add(name="ArkoorMessage")
    outputs.field.add(name="vtxos", number=1, type=field.TYPE_BYTES, label=field.LABEL_REPEATED)
    entry = file.message_type.add(name="MailboxMessage")
    entry.field.add(name="arkoor", number=1, type=field.TYPE_MESSAGE, type_name=".ArkoorMessage")
    entry.field.add(name="checkpoint", number=2, type=field.TYPE_UINT64)
    # Bark can send round completion or recovery notices with a payment.
    # Only recognize the envelope. Neither notice enters a dictionary.
    entry.field.add(name="round_notice", number=4, type=field.TYPE_BYTES)
    entry.field.add(name="recovery_notice", number=6, type=field.TYPE_BYTES)
    batch = file.message_type.add(name="MailboxMessages")
    batch.field.add(name="messages", number=1, type=field.TYPE_MESSAGE,
                    type_name=".MailboxMessage", label=field.LABEL_REPEATED)
    batch.field.add(name="have_more", number=2, type=field.TYPE_BOOL)
    types = message_factory.GetMessages([file])
    return types["MailboxMessages"], types["ArkoorMessage"]


Mailbox, Outputs = mailbox_schema()


def output_list(raw):
    """Require exactly the canonical repeated bytes field used for registration."""
    try:
        outputs = Outputs.FromString(raw)
        outputs.DiscardUnknownFields()
    except DecodeError:
        return False
    return bool(outputs.vtxos) and all(outputs.vtxos) and outputs.SerializeToString() == raw


session_proofs = ContextVar("session_proofs", default=False)


def proof_lifetime(large, *, receive=False):
    if session_proofs.get():
        return float("inf")
    return (2400 if receive else 1800) if large else (600 if receive else 300)


class IncomingOutputs:
    """Bounded exact registration matches from this session's mailbox reads."""

    def __init__(self):
        self.entries = {}
        self.lock = threading.Lock()

    @staticmethod
    def extract(raw, *, allow_mixed=True):
        """Return payment payloads and whether the whole batch can be packed."""
        try:
            batch = Mailbox.FromString(raw)
            batch.DiscardUnknownFields()
        except DecodeError:
            return (), False
        if not 1 <= len(batch.messages) <= 4 or batch.SerializeToString() != raw:
            return (), False
        payments = []
        for msg in batch.messages:
            notice = bool(msg.round_notice)+bool(msg.recovery_notice)
            if notice:
                if not allow_mixed or notice != 1 or msg.HasField("arkoor"):
                    return (), False
                continue
            if not msg.arkoor.vtxos or not all(msg.arkoor.vtxos):
                return (), False
            payments.append(msg.arkoor.SerializeToString())
        if not payments:
            return (), False
        return payments, len(payments) == len(batch.messages)

    def remember(self, raw, *, allow_mixed=True):
        payments, pure = self.extract(raw, allow_mixed=allow_mixed)
        if payments:
            self.store(payments)
        return pure

    def store(self, payments):
        # Only the repeated VTXO field is identical to a registration. Keep
        # neither credentials, checkpoints nor whole mailbox responses.
        with self.lock:
            for payload in payments:
                key = hashlib.sha256(payload).digest()
                self.entries.pop(key, None)
                self.entries[key] = time.monotonic(), payload
                if len(self.entries) > 4:
                    del self.entries[next(iter(self.entries))]

    def _outputs(self, lifetime, registered=None):
        # The original form keeps all 64 indices. The mixed form uses the
        # high bit to select registrations. Expiry never renumbers a slot.
        with self.lock:
            slots = list(reversed(self.entries.values()))
        now = time.monotonic()
        bits = 6 if registered is None else 5
        for base, entries in ((0, slots), (128, registered or ())):
            for slot, (at, cached) in enumerate(entries):
                if now-at > lifetime or (base and not output_list(cached)):
                    continue
                for index, part in enumerate(Outputs.FromString(cached).vtxos[:1 << bits]):
                    yield base | (slot << bits) | index, part

    def reference(self, payload, registered=None, *, large=False):
        lifetime = proof_lifetime(large)
        key = hashlib.sha256(payload).digest()
        with self.lock:
            at, cached = self.entries.get(key, (0, None))
        if registered is None and cached == payload and time.monotonic()-at <= lifetime:
            return key
        if not output_list(payload):
            return None
        parts = Outputs.FromString(payload).vtxos
        if not 1 <= len(parts) <= (64 if large else 16) or len(set(parts)) != len(parts):
            return None
        selected = {}
        for index, part in self._outputs(lifetime, registered):
            selected.setdefault(part,index)
        if any(part not in selected for part in parts):
            return None
        return key+bytes(selected[part] for part in parts)

    def expand(self, key, maximum, registered=None, *, large=False):
        lifetime = proof_lifetime(large, receive=True)
        if 32 < len(key) <= (96 if large else 48):
            digest, order = key[:32], key[32:]
            sources = dict(self._outputs(lifetime, registered))
            if len(set(order)) != len(order) or not all(i in sources for i in order):
                raise ValueError("Missing incoming output")
            parts = [sources[i] for i in order]
            if len(set(parts)) != len(parts) or sum(map(len,parts)) > maximum:
                raise ValueError("Invalid incoming output selection")
            payload = Outputs(vtxos=parts).SerializeToString()
            if len(payload)>maximum or hashlib.sha256(payload).digest()!=digest:
                raise ValueError("Mismatched incoming output selection")
            return payload
        if registered is not None or len(key) != 32:
            raise ValueError("Bad incoming reference size")
        with self.lock:
            at, payload = self.entries.get(key, (0, None))
        if payload is None or time.monotonic()-at > lifetime or hashlib.sha256(payload).digest() != key:
            raise ValueError("Missing or invalid incoming output")
        return payload
