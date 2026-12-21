"""Network-bound Ark and read-only chain methods. The radio never selects a network host."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
import hashlib
import http.client
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import queue
import re
import struct
import threading
import time
import zlib

import grpc

from meshlink import RESULT, FAILURE, PACKED_RESULT, UNCHANGED, FRESH_RESULT, LIMIT, CHUNK, MESSAGE, ReconnectingLink
from vtxocache import IncomingOutputs, Mailbox, output_list
from routes import checked_host, network

ARK = "/bark_server.ArkService/"
MAIL = "/mailbox_server.MailboxService/"
METHODS = [ARK + m for m in (
    "Handshake", "GetArkInfo", "GetVtxo", "GetVtxoStatus", "GetVtxosByIds",
    "GetVtxosStatusByIds", "RegisterVtxoTransactions", "RegisterVtxos",
    "RequestArkoorCosign"
)] + [MAIL + m for m in ("PostArkoorMessage", "ReadMailbox", "PostRecoveryVtxoIds")]
# Keep the original method numbers and the six compact mailbox codes stable.
ROUND_METHODS = tuple(ARK + m for m in (
    "NextRoundTime", "SubmitRoundParticipation", "RoundParticipationStatus",
    "RequestLeafVtxoCosign", "RequestForfeitNonces", "ForfeitVtxos"))
ROUND_STATUS = ARK + "RoundParticipationStatus"
FRESH_REPLIES = frozenset(ARK + m for m in (
    "GetVtxo", "GetVtxosByIds", "RequestArkoorCosign", "RequestLeafVtxoCosign", "RequestForfeitNonces"))
METHOD_BY_CODE = dict(enumerate(METHODS, 1))
METHOD_BY_CODE.update(enumerate(ROUND_METHODS, 22))
METHOD_CODE = {name: code for code, name in METHOD_BY_CODE.items()}
CONDITIONAL_STATUS = 28
TX_INFO = re.compile(rb"/tx/[0-9a-f]{64}")
# Only a successful full Esplora transaction may expand beyond one RPC.
# All radio messages, including its compressed form, still fit LIMIT.
TX_JSON_LIMIT = 256 * 1024
TX_SIZE_ERROR = b"tx-size"


class TransactionTooLarge(ValueError):
    pass


class RequestTooLarge(ValueError):
    pass


CHAIN = re.compile(rb"/(?:blocks/tip/(?:height|hash)|block-height/[0-9]{1,8}|fee-estimates|"
                   rb"tx/[0-9a-f]{64}(?:/raw|/status|/outspend/[0-9]{1,6})?|block/[0-9a-f]{64}/header)")
STATUS = {code.value[0]: code for code in grpc.StatusCode}
META = struct.Struct("!BBB")
REGISTRATIONS = (ARK+"RegisterVtxoTransactions", ARK+"RegisterVtxos")
PACKED = 128
REFERENCE = 64
DELTA = 32
MIXED_REFERENCE = REFERENCE | DELTA
HASHES = struct.Struct("!32s32s")
# The raw form replaces the hash pair with a 32-byte commitment and a
# one-byte marker. It also omits the 10-byte zlib dictionary wrapper.
RAW_DELTA_SAVING = HASHES.size - 33 + 10
# Two reserved method codes, valid only with the DELTA flag.
COMPACT_DELTA = {29: REGISTRATIONS[0], 30: REGISTRATIONS[1]}
POST = MAIL+"PostArkoorMessage"
READ = MAIL+"ReadMailbox"
# Reserve method codes 16–21 for exact, public ReadMailbox metadata. No
# authentication data participates in selecting a code or a dictionary.
READ_HEADERS = {
    code: META.pack(METHODS.index(READ)+1, version, len(agent)) + agent
    for code, (agent, version) in enumerate((
        (b"barkd/0.9.3", 4), (b"barkd/0.9.3", 5), (b"barkd/0.9.3", 6),
        (b"bark/0.9.3", 4), (b"bark/0.9.3", 5), (b"bark/0.9.3", 6),
    ), 16)
}
# In the second byte, only 0, 4, 5 and 6 are valid uncompressed versions.
# Keep the first byte intact, including registration and reference flags.
PUBLIC_HEADERS = {
    marker | version: bytes([version, len(agent)]) + agent
    for marker, agent in ((0x80, b"barkd/0.9.3"), (0x90, b"bark/0.9.3"))
    for version in (0, 4, 5, 6)
}
SLICE = struct.Struct("!HH32s32s")
OPTIONS = (("grpc.enable_retries", 0), ("grpc.enable_http_proxy", 0), ("grpc.max_receive_message_length", LIMIT),
           ("grpc.max_send_message_length", LIMIT))
# Bark 0.9.3 uses 20-second HTTP/2 keepalives, even while idle. Permit those
# only on the loopback server. Keep the upstream channel's policy unchanged.
LOCAL_OPTIONS = OPTIONS + (("grpc.keepalive_permit_without_calls", 1),
                           ("grpc.http2.min_ping_interval_without_data_ms", 15000))


def delta_commitment(method, key, digest):
    """Bind the RPC and both full SHA-256 hashes to a single 32-byte value."""
    return hashlib.sha256(b"registration-delta-v1"+bytes([METHOD_CODE[method]])+key+digest).digest()


def repeated_span(data, source):
    """Find one long match in a registration dictionary or this message."""
    base = data if source is None else source
    if min(len(data), len(base)) < 128:
        return None
    # A registration with several outputs can put the first probe in new
    # data. Try two nearby anchors on a miss, still only one extra encoding.
    for eighth in ((2,1,3) if source is None else (4,2,6)):
        i = len(base)*eighth//8
        j = data.find(base[i:i+32], i+32 if source is None else 0)
        if j >= 0:
            start, end = extend_match(data, base, i, j)
            if end-start >= 128:
                return start, end
    return None


def extend_match(data, base, i, j):
    # Extend the anchor in both directions with bounded slice comparisons.
    lo, hi = 0, min(i, j)
    while lo < hi:
        n = (lo+hi+1)//2
        if data[j-n:j] == base[i-n:i]:
            lo = n
        else:
            hi = n-1
    start = j-lo
    lo, hi = 32, min(len(base)-i, len(data)-j)
    while lo < hi:
        n = (lo+hi+1)//2
        if data[j:j+n] == base[i:i+n]:
            lo = n
        else:
            hi = n-1
    end = j+lo
    return start, end


def split_blocks(data, packed, overhead, source=None, *, fresh=False):
    """Isolate a long match so adjacent random bytes can use stored blocks."""
    count = fragments(len(packed)+overhead)
    if count == 1:
        return packed
    span = repeated_span(data, source)
    # Keep a short prefix in the match block. Never flush after the last byte.
    cuts = [p for p in span or () if 32 < p < len(data)]
    if not cuts:
        return packed
    options = {} if source is None else {"zdict": source}
    encoder = zlib.compressobj(level=9, wbits=-15 if fresh else 15, **options)
    candidate = b"\x00" if fresh else b""
    start = 0
    for end in cuts:
        candidate += encoder.compress(data[start:end]) + encoder.flush(zlib.Z_BLOCK)
        start = end
    candidate += encoder.compress(data[start:]) + encoder.flush()
    return candidate if fragments(len(candidate)+overhead) < count else packed


def pack_outputs(data, overhead, source=None):
    """Compare compatible DEFLATE encodings including the actual header."""
    # Short blocks can isolate new bytes from a repeated output history.
    # A dictionary already supplies that history, so try smaller blocks.
    options = {} if source is None else {"zdict": source}

    def stream(memory):
        encoder = zlib.compressobj(level=9, memLevel=memory, **options)
        return encoder.compress(data) + encoder.flush()

    standard = stream(8)
    count = fragments(len(standard)+overhead)
    if count > 1 and fragments(len(standard)+overhead-64) < count:
        alternate = stream(5 if source is None else 2)
        if fragments(len(alternate)+overhead) < count:
            standard = alternate
    return split_blocks(data, standard, overhead, source)


class RecentRegistrations:
    """Four successful registrations per TLS session. No cache on disk."""

    def __init__(self):
        self.incoming = IncomingOutputs()
        self.entries = {}
        self.lock = threading.Lock()

    def remember(self, payload):
        key = hashlib.sha256(payload).digest()
        with self.lock:
            self.entries.pop(key, None)
            self.entries[key] = (time.monotonic(), payload)
            if len(self.entries) > 4:
                del self.entries[next(iter(self.entries))]

    def sources(self):
        """Current TLS session only. Never retain a mailbox envelope."""
        with self.lock:
            registrations = dict(self.entries)
        with self.incoming.lock:
            incoming = dict(self.incoming.entries)
        # A single wallet registration can span several mailbox messages.
        # Protobuf repeated byte fields concatenate losslessly. Bind the
        # exact source order through its full digest and expire the oldest.
        if len(incoming)>1:
            group = b"".join(payload for _,payload in incoming.values())
            if len(group) <= 32768:
                key = hashlib.sha256(group).digest()
                incoming[key] = (min(at for at,_ in incoming.values()), group)
        for key, item in incoming.items():
            if key not in registrations or item[0] > registrations[key][0]:
                registrations[key] = item
        return registrations

    def mailbox_sources(self):
        """Freeze only recent successful registrations for this one read."""
        with self.lock:
            entries = dict(self.entries)
        now = time.monotonic()
        return {key: item for key, item in entries.items()
                if now-item[0] <= 300 and output_list(item[1])}

    def registered_slots(self):
        with self.lock:
            return tuple(reversed(self.entries.values()))

    def delta(self, payload, *, overhead=0):
        """Only canonical output lists can seed this per-message encoder."""
        if not output_list(payload):
            return None
        digest = hashlib.sha256(payload).digest()
        best = None
        for key, (created, source) in self.sources().items():
            if time.monotonic()-created > 300 or not output_list(source):
                continue
            packed = HASHES.pack(key, digest) + pack_outputs(payload, overhead, source)
            if best is None or len(packed) < len(best):
                best = packed
        return best

    def restore_delta(self, encoded, maximum):
        if len(encoded) <= HASHES.size:
            raise ValueError("Truncated registration delta")
        key, digest = HASHES.unpack_from(encoded)
        created, source = self.sources().get(key, (0, None))
        if (source is None or time.monotonic()-created > 600
                or hashlib.sha256(source).digest() != key or not output_list(source)):
            raise ValueError("Missing registration history")
        raw = inflate(encoded[HASHES.size:], maximum, source)
        if hashlib.sha256(raw).digest() != digest or not output_list(raw):
            raise ValueError("Invalid reconstructed registration")
        return raw

    def restore_compact(self, method, encoded, maximum):
        if len(encoded) <= 32:
            raise ValueError("Truncated registration commitment")
        sources = reversed(self.sources().items())
        # A zero prefix selects raw DEFLATE. Verify the full commitment
        # before forwarding any bytes, even if inflation succeeded.
        compact = encoded[32] == 0
        stream = encoded[33:] if compact else encoded[32:]
        for key, (created, source) in sources:
            if (time.monotonic()-created > 600 or hashlib.sha256(source).digest() != key
                    or not output_list(source)):
                continue
            try:
                raw = inflate(stream, maximum, source, raw=compact)
            except ValueError:
                continue
            if (delta_commitment(method, key, hashlib.sha256(raw).digest()) == encoded[:32]
                    and output_list(raw)):
                return raw
        raise ValueError("No matching registration commitment")

    def pack(self, payload):
        # The signed destination VTXO often occurs verbatim in both registration
        # and delivery. Leave the mailbox header literal, reference only an
        # exact suffix. Any different representation travels normally.
        if len(payload) < 184:
            return None
        with self.lock:
            for digest, (created, source) in reversed(self.entries.items()):
                if time.monotonic()-created > 300:
                    continue
                offset = source.find(payload[40:])
                if offset != -1:
                    return payload[:40]+SLICE.pack(offset, len(payload)-40, digest,
                                                   hashlib.sha256(payload).digest())
        return None

    def expand(self, payload):
        if len(payload) != 40+SLICE.size:
            raise ValueError("Bad reference size")
        offset, length, key, digest = SLICE.unpack_from(payload, 40)
        with self.lock:
            created, source = self.entries.get(key, (0, b""))
        if time.monotonic()-created > 600 or offset+length > len(source) or length < 144:
            raise ValueError("Missing registration")
        result = payload[:40] + source[offset:offset+length]
        if hashlib.sha256(result).digest() != digest:
            raise ValueError("Mismatch in reconstructed message")
        return result


def fragments(size):
    # Minimum for one unpadded TLS 1.3 record and one application frame.
    return (size + MESSAGE.size + 22 + CHUNK - 1) // CHUNK


def compact_rpc(request):
    """Substitute only exact public metadata before adding a status digest."""
    if request[0] == METHOD_CODE[READ]:
        for code, header in READ_HEADERS.items():
            if request.startswith(header):
                return bytes([code]) + request[len(header):]
    for marker, header in PUBLIC_HEADERS.items():
        if request.startswith(header, 1):
            return bytes([request[0], marker]) + request[1+len(header):]
    return request


def inflate(payload, maximum, source=None, *, raw=False):
    bits = -15 if raw else 15
    inflater = zlib.decompressobj(bits, zdict=source) if source is not None else zlib.decompressobj(bits)
    try:
        data = inflater.decompress(payload, maximum+1)
    except zlib.error as exc:
        raise ValueError("Invalid compressed data") from exc
    if len(data) > maximum or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
        raise ValueError("Invalid compressed data boundary")
    return data


def pack_fresh(data):
    # Zero cannot start a zlib stream. Keep a literal marker for older replies.
    return b"\x00" + zlib.compress(data, 9, wbits=-15)


def pack_fresh_outputs(data):
    return split_blocks(data, pack_fresh(data), 0, fresh=True)


def unpack_fresh(data, maximum):
    if data.startswith(b"\x00"):
        return inflate(data[1:], maximum, raw=True)
    return inflate(data, maximum)


MAILBOX_HEADER = struct.Struct("!BBQ")
HINT_BYTES = 8


def mailbox_hint(sources):
    # A mismatch only disables the optimization. The reply still binds both
    # the selected source and the full original envelope with full digests.
    return hashlib.sha256(b"barkmesh-mailbox-v1"+b"".join(sorted(sources))).digest()[:HINT_BYTES]


def conditional_mailbox(request, recent):
    if (not request or request[0] not in READ_HEADERS or len(request)+HINT_BYTES > LIMIT
            or fragments(len(request)+HINT_BYTES) > fragments(len(request))):
        return request, None
    sources = recent.mailbox_sources()
    if not sources:
        return request, None
    return bytes([request[0] | PACKED])+mailbox_hint(sources)+request[1:], sources


def open_mailbox_request(request, recent):
    if not request or (request[0] ^ PACKED) not in READ_HEADERS:
        return request, None
    if not HINT_BYTES < len(request) <= LIMIT:
        raise ValueError("Invalid mailbox hint")
    sources = recent.mailbox_sources()
    if not sources or request[1:1+HINT_BYTES] != mailbox_hint(sources):
        sources = None
    return bytes([request[0] ^ PACKED])+request[1+HINT_BYTES:], sources


def mailbox_delta(raw, sources):
    # Called only after IncomingOutputs validated the canonical payment batch.
    batch = Mailbox.FromString(raw)
    if len(batch.messages) != 1:
        return None
    message = batch.messages[0]
    header = MAILBOX_HEADER.pack(1, batch.have_more, message.checkpoint)
    outputs = message.arkoor.SerializeToString()
    digest = hashlib.sha256(raw).digest()
    best = None
    for key, (_, source) in sources.items():
        packed = header + HASHES.pack(key, digest) + pack_outputs(outputs, len(header)+HASHES.size, source)
        if best is None or len(packed) < len(best):
            best = packed
    return best


def restore_mailbox(data, sources):
    offset = MAILBOX_HEADER.size + HASHES.size
    if len(data) <= offset:
        raise ValueError("Truncated mailbox delta")
    version, more, checkpoint = MAILBOX_HEADER.unpack_from(data)
    if version != 1 or more not in (0, 1):
        raise ValueError("Bad mailbox header")
    key, digest = HASHES.unpack_from(data, MAILBOX_HEADER.size)
    created, source = sources.get(key, (0, None))
    if (source is None or time.monotonic()-created > 600
            or hashlib.sha256(source).digest() != key or not output_list(source)):
        raise ValueError("Missing mailbox history")
    outputs = inflate(data[offset:], LIMIT, source)
    if not output_list(outputs):
        raise ValueError("Invalid mailbox outputs")
    batch = Mailbox(have_more=bool(more))
    batch.messages.add(checkpoint=checkpoint).arkoor.ParseFromString(outputs)
    raw = batch.SerializeToString()
    if len(raw) > LIMIT or hashlib.sha256(raw).digest() != digest:
        raise ValueError("Invalid reconstructed mailbox")
    return raw


def mailbox_dictionary(sources):
    """Order the frozen registrations identically even after different arrival orders."""
    if not 1 <= len(sources) <= 4:
        raise ValueError("Bad mailbox history size")
    keys = sorted(sources)
    parts = []
    now = time.monotonic()
    for key in keys:
        created, source = sources[key]
        if (now-created > 600 or not 0 < len(source) <= LIMIT
                or hashlib.sha256(source).digest() != key or not output_list(source)):
            raise ValueError("Invalid mailbox history")
        parts.append(source)
    # DEFLATE can reference only the final 32 KiB. Bind every full input
    # digest, including any prefix outside that window.
    return b"".join(parts)[-32768:], b"".join(keys)


def mailbox_commitment(keys, raw):
    return hashlib.sha256(b"barkmesh-mailbox-v2"+keys+hashlib.sha256(raw).digest()).digest()


def compact_mailbox(raw, sources):
    """Only validated, payment-only batches reach this encoder."""
    dictionary, keys = mailbox_dictionary(sources)
    batch = Mailbox.FromString(raw)
    if len(batch.messages) == 1:
        msg = batch.messages[0]
        size = max(1, (msg.checkpoint.bit_length()+7)//8)
        header = bytes([0x10 | (batch.have_more << 3) | (size-1)]) + msg.checkpoint.to_bytes(size,"big")
        body = msg.arkoor.SerializeToString()
    else:
        # Preserve all boundaries and checkpoints using Bark's batch framing.
        header, body = b"\x20", raw
    # The preset dictionary's zlib wrapper costs ten bytes. Commit to the
    # original envelope and sources, and send only the inner DEFLATE blocks.
    stream = pack_outputs(body, len(header)+32-10, dictionary)
    return header + mailbox_commitment(keys,raw) + stream[6:-4]


def restore_compact_mailbox(data, sources):
    marker = data[0]
    if marker == 0x20:
        offset = 1
    elif marker >> 4 == 1:
        offset = 2+(marker & 7)
        if offset > 2 and data[1:2] == b"\x00":
            raise ValueError("Non-canonical mailbox checkpoint")
    else:
        raise ValueError("Bad compact mailbox marker")
    if len(data) <= offset+32:
        raise ValueError("Truncated compact mailbox")
    dictionary, keys = mailbox_dictionary(sources)
    body = inflate(data[offset+32:], LIMIT, dictionary, raw=True)
    if marker == 0x20:
        raw = body
    else:
        if not output_list(body):
            raise ValueError("Invalid compact mailbox outputs")
        batch = Mailbox(have_more=bool(marker & 8))
        batch.messages.add(checkpoint=int.from_bytes(data[1:offset],"big")).arkoor.ParseFromString(body)
        raw = batch.SerializeToString()
    if len(raw) > LIMIT or mailbox_commitment(keys,raw) != data[offset:offset+32]:
        raise ValueError("Invalid mailbox commitment")
    return raw


def encode_reply(method, raw, recent, *, protocol=2, mailbox_sources=None, compact=False):
    if len(raw) > LIMIT:
        raise ValueError("Oversize response")
    if method == READ and len(raw) >= CHUNK and recent.incoming.remember(raw):
        packed = pack_fresh_outputs(raw)
        op, ordinary = RESULT, raw
        if fragments(len(packed)) < fragments(len(raw)):
            op, ordinary = PACKED_RESULT, packed
        if protocol == 3 and mailbox_sources:
            delta = mailbox_delta(raw, mailbox_sources)
            if compact:
                candidate = compact_mailbox(raw, mailbox_sources)
                if delta is None or len(candidate) < len(delta):
                    delta = candidate
            if delta and fragments(len(delta)) < fragments(len(ordinary)):
                print("Mailbox delta selected", len(ordinary), len(delta))
                return FRESH_RESULT, delta
        return op, ordinary
    if protocol == 3 and method in FRESH_REPLIES and fragments(len(raw)) > 1:
        # One independent stream per response. No dictionaries or retention.
        packed = pack_fresh_outputs(raw)
        if fragments(len(packed)) < fragments(len(raw)):
            return FRESH_RESULT, packed
    return RESULT, raw


def decode_reply(method, op, data, recent, *, protocol=2, mailbox_sources=None, compact=False):
    if len(data) > LIMIT:
        raise ValueError("Oversize reply")
    if protocol == 3 and op == FRESH_RESULT and method == READ and mailbox_sources:
        if compact and data and data[0] != 1:
            raw = restore_compact_mailbox(data, mailbox_sources)
        else:
            raw = restore_mailbox(data, mailbox_sources)
        if not recent.incoming.remember(raw, allow_mixed=False):
            raise ValueError("Unexpected mailbox message")
        print("Mailbox delta verified", len(raw), len(data))
        return raw
    if protocol == 3 and op == FRESH_RESULT and method in FRESH_REPLIES:
        return unpack_fresh(data, LIMIT)
    if op == PACKED_RESULT:
        if method != READ:
            raise ValueError("Unexpected compressed reply")
        data = unpack_fresh(data, LIMIT)
        if not recent.incoming.remember(data, allow_mixed=False):
            raise ValueError("Unexpected mailbox message")
    elif op != RESULT:
        raise ValueError("Bad RPC reply")
    elif method == READ and len(data) >= CHUNK:
        recent.incoming.remember(data)
    return data


def encode(method, payload, metadata, recent=None, *, protocol=2, compact=False):
    agent = metadata.get("x-user-agent", "").encode("ascii")
    version = int(metadata.get("pver", 0))
    if method not in METHOD_CODE or not 1 <= len(agent) <= 100 or version not in (0, 4, 5, 6):
        raise ValueError("Unsupported RPC")
    if META.size + len(agent) + len(payload) > LIMIT:
        raise RequestTooLarge("Oversize request")
    index = METHOD_CODE[method]
    # Only VTXO lists from this session's registrations and incoming payments.
    # Never use chat, mailbox authentication or arbitrary RPCs as a dictionary.
    if method in REGISTRATIONS and len(payload) >= CHUNK:
        overhead = META.size + len(agent)
        # Compare the bytes that will actually cross the radio. Registration
        # flags change the method byte, never the public metadata marker.
        if compact:
            overhead = len(compact_rpc(META.pack(index, version, len(agent)) + agent))
        reference = recent.incoming.reference(payload) if recent is not None else None
        # Keep one-packet references ahead of any second compression pass.
        packed = (zlib.compress(payload, 9) if reference and fragments(len(reference)+overhead) == 1
                  else pack_outputs(payload, overhead))
        flag, best = 0, payload
        if fragments(len(packed)+overhead) < fragments(len(best)+overhead):
            flag, best = PACKED, packed
        if recent is not None and fragments(len(best)+overhead) > 1:
            # Preserve the mailbox-only encoding, including indices 32–63.
            form = REFERENCE
            if not reference and protocol == 3:
                reference = recent.incoming.reference(payload, recent.registered_slots())
                form = MIXED_REFERENCE
            if reference:
                flag, best = form, reference
            else:
                # Count the smallest supported delta representation when
                # comparing DEFLATE block sizes, including the final header.
                delta = recent.delta(payload, overhead=overhead+HASHES.size-RAW_DELTA_SAVING)
                # A zlib preset stream includes two header bytes, the four
                # byte dictionary ID and a four byte trailer. When these are
                # the difference between N and N+1 fragments, keep the full
                # commitment and mark just the inner DEFLATE stream.
                if delta and fragments(len(delta)+overhead-RAW_DELTA_SAVING) < min(
                        fragments(len(delta)+overhead-32), fragments(len(best)+overhead)):
                    key, digest = HASHES.unpack_from(delta)
                    index = next(code for code, name in COMPACT_DELTA.items() if name == method)
                    flag = DELTA
                    best = delta_commitment(method,key,digest)+bytes(1)+delta[HASHES.size+6:-4]
                elif delta and fragments(len(delta)+overhead-32) < min(
                        fragments(len(delta)+overhead), fragments(len(best)+overhead)):
                    key, digest = HASHES.unpack_from(delta)
                    index = next(code for code, name in COMPACT_DELTA.items() if name == method)
                    flag, best = DELTA, delta_commitment(method, key, digest)+delta[HASHES.size:]
                elif delta and fragments(len(delta)+overhead) < fragments(len(best)+overhead):
                    flag, best = DELTA, delta
        index |= flag
        payload = best
    elif method == POST and recent is not None:
        reference = recent.pack(payload)
        if reference is not None:
            index |= REFERENCE
            payload = reference
    request = META.pack(index, version, len(agent)) + agent + payload
    return compact_rpc(request) if compact else request


def decode(data, recent=None, *, protocol=2):
    if data and data[0] in READ_HEADERS:
        data = READ_HEADERS[data[0]] + data[1:]
    elif len(data) >= 2 and data[1] in PUBLIC_HEADERS:
        data = data[:1] + PUBLIC_HEADERS[data[1]] + data[2:]
    if len(data) < META.size or len(data) > LIMIT:
        raise ValueError("Bad request size")
    ix, version, size = META.unpack_from(data)
    flag = ix & (PACKED|REFERENCE|DELTA)
    ix &= ~(PACKED|REFERENCE|DELTA)
    compact = flag == DELTA and ix in COMPACT_DELTA
    if compact:
        ix = METHOD_CODE[COMPACT_DELTA[ix]]
    agent = data[3:3+size]
    if ix not in METHOD_BY_CODE or version not in (0, 4, 5, 6) or len(agent) != size:
        raise ValueError("Unsupported method")
    if not re.fullmatch(rb"[a-z0-9_-]{1,32}/[\x21-\x7e]{1,67}", agent):
        raise ValueError("Unsupported client")
    metadata = [("x-user-agent", agent.decode("ascii"))]
    if version:
        metadata.append(("pver", str(version)))
    method, payload = METHOD_BY_CODE[ix], data[3+size:]
    maximum = LIMIT - META.size - size
    if flag == DELTA:
        if method not in REGISTRATIONS or recent is None:
            raise ValueError("Unexpected registration delta")
        payload = (recent.restore_compact(method,payload,maximum) if compact
                   else recent.restore_delta(payload,maximum))
    elif flag == MIXED_REFERENCE and protocol == 3:
        if method not in REGISTRATIONS or recent is None:
            raise ValueError("Unexpected mixed output reference")
        payload = recent.incoming.expand(payload, maximum, recent.registered_slots())
    elif flag == REFERENCE:
        if recent is None:
            raise ValueError("Unexpected reference")
        if method in REGISTRATIONS:
            payload = recent.incoming.expand(payload,maximum)
        elif method == POST:
            payload = recent.expand(payload)
        else:
            raise ValueError("Unexpected reference")
        if len(payload) > maximum:
            raise ValueError("Oversize expansion")
    elif flag == PACKED:
        if method not in REGISTRATIONS:
            raise ValueError("Compression forbidden here")
        payload = inflate(payload, maximum)
    elif flag:
        raise ValueError("Conflicting encoding flags")
    return method, payload, metadata


def status_digest(response):
    # A distinct digest signals support for deltas within the existing 32 B.
    # Older gateways treat it as a miss and send the complete reply.
    return hashlib.sha256(b"barkmesh-round-delta-v1"+response).digest()


def status_reply(response, digest, cached, *, protocol=3):
    """Only the last successful status in this TLS session can be a base."""
    if len(response) > LIMIT:
        raise ValueError("Oversize round status")
    if digest is not None and digest in (hashlib.sha256(response).digest(), status_digest(response)):
        return UNCHANGED, b""
    packets = fragments(len(response))
    if packets <= 1:
        return RESULT, response
    best = RESULT, response
    if (digest is not None and cached and time.monotonic() < cached[0] and cached[1]
            and digest == status_digest(cached[1])):
        encoder = zlib.compressobj(level=9, wbits=-15, zdict=cached[1])
        packed = hashlib.sha256(response).digest()+encoder.compress(response)+encoder.flush()
        if fragments(len(packed)) < packets:
            best = PACKED_RESULT, packed
    # A v2 client accepts an independent stream only on an unconditional poll.
    # With v3 the gateway can also recover from a lost or expired dictionary.
    if digest is None or protocol == 3:
        fresh = pack_fresh(response)
        if len(fresh) < len(best[1]) and fragments(len(fresh)) < packets:
            best = FRESH_RESULT, fresh
    return best


def restore_status(op, data, previous, *, protocol=3):
    if len(data) > LIMIT:
        raise ValueError("Oversize round status")
    if op == RESULT:
        return data
    if op == FRESH_RESULT and (previous is None or protocol == 3):
        return unpack_fresh(data, LIMIT)
    if previous and op == UNCHANGED and not data:
        return previous
    if previous and op == PACKED_RESULT and len(data) > 32:
        result = inflate(data[32:], LIMIT, previous, raw=True)
        if hashlib.sha256(result).digest() == data[:32]:
            return result
    raise ValueError("Invalid round status reference")


def conditional_status(request, previous):
    # The signed query is always delivered. A digest can use spare space in
    # the request without costing a fragment. No new data enters the cache.
    if (previous is not None and fragments(len(previous)) > 1
            and len(request)+32 <= LIMIT and fragments(len(request)+32) == fragments(len(request))):
        return bytes([CONDITIONAL_STATUS])+status_digest(previous)+request[1:], previous
    return request, None


def decode_call(data, recent, *, protocol=2):
    digest = None
    if data[:1] == bytes([CONDITIONAL_STATUS]):
        if not 32+2 <= len(data) <= LIMIT:
            raise ValueError("Invalid conditional status")
        digest = data[1:33]
        data = bytes([METHOD_CODE[ROUND_STATUS]]) + data[33:]
    method, payload, metadata = decode(data, recent, protocol=protocol)
    return method, payload, metadata, digest


# A connection can serve the public GETs within one radio request. Never
# share a socket across station sessions, concurrent handlers or idle polls.
_chain_batch = ContextVar("chain_batch", default=None)


def chain_get(path):
    if not CHAIN.fullmatch(path):
        raise ValueError("Unsupported chain request")
    batch = _chain_batch.get()
    reused = bool(batch)
    conn = batch.pop() if reused else http.client.HTTPSConnection(checked_host("chain"), timeout=30)
    try:
        prefix = "/api" if network() == "mainnet" else ""
        try:
            conn.request("GET", prefix + path.decode("ascii"))
            response = conn.getresponse()
        except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError):
            if not reused:
                raise
            # Only a previously used socket can race a keep-alive close.
            # Retry this read once, never a signed request or a bad response.
            conn.close()
            conn = http.client.HTTPSConnection(checked_host("chain"), timeout=30)
            conn.request("GET", prefix + path.decode("ascii"))
            response = conn.getresponse()
        tx = response.status == 200 and TX_INFO.fullmatch(path)
        maximum = TX_JSON_LIMIT if tx else LIMIT-2
        body = response.read(maximum+1)
        if tx and len(body) > maximum:
            raise TransactionTooLarge("Transaction exceeds the JSON limit")
        if len(body) > maximum or response.status not in (200, 404):
            raise ValueError("Chain request failed")
        if isinstance(response.length,int) and response.length:
            raise ValueError("Incomplete chain response")
        if batch is not None and not response.will_close and response.isclosed():
            batch.append(conn)
        return struct.pack("!H", response.status) + body
    finally:
        if not batch:
            conn.close()


HTTP_OK = struct.pack("!H", 200)

# Public Esplora field names and common tokens only. A fresh DEFLATE
# stream uses this preset for transaction JSON, never credentials or RPCs.
TX_FIELDS = (
    b'{"txid":"","version":2,"locktime":0,"vin":[{"txid":"","vout":0,"prevout":{'
    b'"scriptpubkey":"5120","scriptpubkey_asm":"OP_PUSHNUM_1 OP_PUSHBYTES_32 ",'
    b'"scriptpubkey_type":"v1_p2tr","scriptpubkey_address":"","value":0},'
    b'"scriptsig":"","scriptsig_asm":"","witness":[""],"is_coinbase":false,"sequence":4294967295}],'
    b'"vout":[{"scriptpubkey":"5120","scriptpubkey_type":"v1_p2tr","value":0}],'
    b'"size":0,"weight":0,"fee":0,"status":{"confirmed":true,"block_height":0,'
    b'"block_hash":"","block_time":0}}'
)


HEX_TAIL = re.compile(rb"[0-9a-f]{64}(?![0-9a-f])")
TX_LAYOUT = struct.Struct("!H32s")
# The layout alone cannot exceed the 16 KiB message cap. Use the free
# high bit to distinguish raw streams from older wrapped streams.
RAW_LAYOUT = 1 << 15


def split_tx(path, body):
    """Keep random-looking 32-byte values out of the JSON compression stream."""
    # Neither marker can occur in UTF-8. Preserve common script prefixes.
    if b"\xfe" in body or b"\xff" in body:
        return None
    values = bytearray()
    def split(match):
        if match[0] == path[4:]:
            return b"\xfe"
        values.extend(bytes.fromhex(match[0].decode("ascii")))
        return b"\xff"
    layout = HEX_TAIL.sub(split, body)
    encoder = zlib.compressobj(level=9, wbits=-15, zdict=TX_FIELDS)
    packed = encoder.compress(layout)+encoder.flush()
    if len(packed)+len(values)+TX_LAYOUT.size+1 > LIMIT:
        return None
    return b"H"+TX_LAYOUT.pack(len(packed)|RAW_LAYOUT,hashlib.sha256(body).digest())+packed+values


def join_tx(path, data):
    if len(data) < TX_LAYOUT.size:
        raise ValueError("Truncated transaction layout")
    size, digest = TX_LAYOUT.unpack_from(data)
    raw = bool(size & RAW_LAYOUT)
    size &= ~RAW_LAYOUT
    end = TX_LAYOUT.size+size
    layout = inflate(data[TX_LAYOUT.size:end], TX_JSON_LIMIT, TX_FIELDS, raw=raw)
    values = data[end:]
    count = layout.count(b"\xff")
    if (len(values) != count*32 or
            len(layout)+63*(count+layout.count(b"\xfe")) > TX_JSON_LIMIT):
        raise ValueError("Invalid transaction layout")
    chunks = iter(values[i:i+32].hex().encode("ascii") for i in range(0,len(values),32))
    body = re.sub(b"\xff", lambda _: next(chunks), layout.replace(b"\xfe", path[4:]))
    if hashlib.sha256(body).digest() != digest:
        raise ValueError("Transaction reconstruction failed")
    return body


def pack_tx(body, previous=None):
    base = previous[2:] if previous is not None else b""
    encoder = zlib.compressobj(level=9, zdict=base+TX_FIELDS)
    prefix = b"D"+hashlib.sha256(body).digest() if base else b"T"
    return prefix + encoder.compress(body) + encoder.flush()


def tx_reference(link, path):
    # One bounded public chain response per TLS session. A race or eviction
    # simply causes the two sides to fall back to the self-contained encoding.
    last = getattr(link, "last_tx", None)
    if last and last[0] == path and time.monotonic() < last[1]:
        return last[2]


def remember_tx(link, path, response):
    if TX_INFO.fullmatch(path) and response.startswith(HTTP_OK) and len(response) <= TX_JSON_LIMIT+2:
        link.last_tx = path, time.monotonic()+900, response


TIP_HEIGHT = b"/blocks/tip/height"
BLOCK_AT = b"/block-height/"
TIP_PAIR = struct.Struct("!I32s")
# Fixed read selectors. A binary ID is exactly 32 bytes. Numbers keep their
# original decimal spelling, including any leading zeros.
CHAIN_FIXED = {b"\x04": TIP_HEIGHT, b"\x05": b"/blocks/tip/hash", b"\x06": b"/fee-estimates"}
CHAIN_IDS = {b"\x08": (b"/tx/", b"/raw"), b"\x09": (b"/tx/", b"/status"),
             b"\x0a": (b"/block/", b"/header")}


def short_path(path):
    if not CHAIN.fullmatch(path):
        raise ValueError("Unsupported chain path")
    for tag, exact in CHAIN_FIXED.items():
        if path == exact:
            return tag
    if path.startswith(BLOCK_AT):
        return b"\x07"+path[len(BLOCK_AT):]
    for tag, (prefix, suffix) in CHAIN_IDS.items():
        if path.startswith(prefix) and path.endswith(suffix):
            return tag+bytes.fromhex(path[len(prefix):-len(suffix)].decode("ascii"))
    return path


def expand_path(query):
    if query in CHAIN_FIXED:
        return CHAIN_FIXED[query]
    if query.startswith(b"\x07") and re.fullmatch(rb"[0-9]{1,8}",query[1:]):
        return BLOCK_AT+query[1:]
    if query[:1] in CHAIN_IDS and len(query)==33:
        prefix, suffix = CHAIN_IDS[query[:1]]
        return prefix + query[1:].hex().encode("ascii") + suffix
    if not CHAIN.fullmatch(query):
        raise ValueError("Invalid chain selector")
    return query


def chain_query(link, path, *, bundle=False):
    if not TX_INFO.fullmatch(path):
        return b"\x00"+short_path(path), None
    previous = tx_reference(link, path)
    digest = hashlib.sha256(previous).digest() if previous else b""
    tag = b"\x00\x02" if bundle else b"\x00\x01"
    return tag+bytes.fromhex(path[4:].decode("ascii"))+digest, previous


def paired_tip():
    """B reads both fields afresh. Only canonical replies can travel together."""
    height = chain_get(TIP_HEIGHT)
    if height.startswith(HTTP_OK) and re.fullmatch(rb"[1-9][0-9]{0,7}",height[2:]):
        try:
            block = chain_get(BLOCK_AT+height[2:])
        except (OSError, ValueError, http.client.HTTPException):
            return RESULT,height
        if block.startswith(HTTP_OK) and re.fullmatch(rb"[a-f0-9]{64}",block[2:]):
            return PACKED_RESULT,TIP_PAIR.pack(int(height[2:]),bytes.fromhex(block[2:].decode()))
    return RESULT,height


class TipReads:
    """Learn Bark's consecutive tip + block ID pair, scoped to one connection."""
    def __init__(self):
        self.lock = threading.Lock()
        self.next_block = self.prefer = None
        self.misses = 0

    def read(self, link, path):
        # A follow-up gets a one-use handoff, never a cached chain tip.
        with self.lock:
            next_block = self.next_block
            paired = self.prefer is link
            if path == TIP_HEIGHT:
                # Tolerate one isolated tip read, then stop fetching unused IDs.
                if paired and self.misses >= 2:
                    self.prefer, paired = None, False
                self.misses = self.misses+1 if paired else 0
                self.next_block = None
            elif (next_block and next_block[0] is link and path == next_block[1]
                  and time.monotonic() < next_block[2] and link.ready()):
                self.prefer, self.misses, self.next_block = link, 0, None
                return next_block[3]
        if path != TIP_HEIGHT:
            return None
        query = b"\x00\x03" if paired else b"\x00"+short_path(path)
        op, data = link.call(query)
        block = None
        if paired and op == PACKED_RESULT:
            if len(data) != TIP_PAIR.size:
                raise ValueError("Truncated chain tip pair")
            height, raw = TIP_PAIR.unpack(data)
            if not 0 < height < 10**8:
                raise ValueError("Invalid chain height")
            result = HTTP_OK+str(height).encode("ascii")
            block = HTTP_OK+raw.hex().encode("ascii")
        else:
            result = unpack_chain(path,op,data)
        if result.startswith(HTTP_OK) and re.fullmatch(rb"[1-9][0-9]{0,7}",result[2:]):
            with self.lock:
                self.next_block = link,BLOCK_AT+result[2:],time.monotonic()+2,block
        return result


def relay_chain(link, query):
    batch = []
    token = _chain_batch.set(batch)
    try:
        return _relay_chain(link,query)
    finally:
        _chain_batch.reset(token)
        if batch:
            batch.pop().close()


def _relay_chain(link, query):
    if query == b"\x03":
        return paired_tip()
    previous = None
    bundle = query.startswith(b"\x02")
    if bundle or query.startswith(b"\x01"):
        if len(query) not in (33,65):
            raise ValueError("Invalid transaction query")
        path = b"/tx/"+query[1:33].hex().encode("ascii")
        last = tx_reference(link, path)
        if last and hashlib.sha256(last).digest() == query[33:]:
            previous = last
    else:
        path = expand_path(query)
    response = chain_get(path)  # Every check goes upstream, even on a match.
    result = pack_chain(path, response, previous)
    if bundle and response.startswith(HTTP_OK):
        status = transaction_info(path, response[2:])["status"]
        if status["confirmed"] and len(result[1])+CONFIRM.size+1 <= LIMIT:
            tip, block = confirmation_data(status, chain_get)
            result = bundle_confirmation(result, response, previous, tip, block)
    remember_tx(link, path, response)
    return result


def transaction_info(path, body):
    # Bark 0.9.3 checks round confirmations using Esplora get_tx_info.
    # Check the identity on A, even if B selected an uncompressed response.
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate transaction field")
        return result
    try:
        tx = json.loads(body.decode("utf-8"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("Invalid transaction nesting") from exc
    if (not isinstance(tx, dict) or tx.get("txid") != path[4:].decode("ascii")
            or not isinstance(tx.get("status"), dict) or type(tx["status"].get("confirmed")) is not bool):
        raise ValueError("Invalid transaction identity or status")
    status = tx["status"]
    height, block, at = (status.get(k) for k in ("block_height", "block_hash", "block_time"))
    if status["confirmed"]:
        if (type(height) is not int or not 0 < height < 10**8
                or not isinstance(block, str) or not re.fullmatch("[0-9a-f]{64}", block)
                or type(at) is not int or not 0 < at < 2**64):
            raise ValueError("Incomplete transaction confirmation")
    elif any(value is not None for value in (height, block, at)):
        raise ValueError("Unconfirmed transaction includes block data")
    return tx


CONFIRM = struct.Struct("!BI32s")


def confirmation_data(status, fetch):
    """Fetch both fresh public chain facts, even for an unchanged transaction."""
    def read(path):
        response = fetch(path)
        if not response.startswith(HTTP_OK):
            raise ValueError("Missing chain confirmation data")
        return response[2:].strip()
    height = status["block_height"]
    tip = read(b"/blocks/tip/height")
    if not re.fullmatch(rb"[1-9][0-9]{0,7}", tip):
        raise ValueError("Invalid chain height")
    block = read(b"/block-height/"+str(height).encode())
    if not re.fullmatch(rb"[0-9a-f]{64}", block):
        raise ValueError("Invalid block hash")
    return int(tip), bytes.fromhex(block.decode("ascii"))


def bundle_confirmation(result, response, previous, tip, block):
    op, data = result
    if previous and op != UNCHANGED:
        # The block hash must travel separately for A's comparison. Reuse that
        # public value in a fresh dictionary to avoid sending it twice.
        source = previous[2:]+TX_FIELDS+block.hex().encode("ascii")
        encoder = zlib.compressobj(level=9, wbits=-15, zdict=source)
        body = response[2:]
        delta = b"d"+hashlib.sha256(body).digest()+encoder.compress(body)+encoder.flush()
        if len(delta) < len(data):
            op, data = PACKED_RESULT, delta
    return PACKED_RESULT, b"C"+CONFIRM.pack(op,tip,block)+data


def check_confirmation(link, status, facts=None):
    """Check consistency on A. The gateway remains trusted for chain data."""
    if not status["confirmed"]:
        if facts is not None:
            raise ValueError("Unexpected confirmation")
        return
    if facts is None:
        facts = confirmation_data(status, lambda p: unpack_chain(p, *link.call(b"\x00"+p)))
    tip, block = facts
    if not status["block_height"] <= tip < 10**8:
        raise ValueError("Funding confirmation above the reported tip")
    if block.hex() != status["block_hash"]:
        raise ValueError("Funding confirmation does not match block at height")


def chain_json(path):
    return (path == b"/fee-estimates" or path.endswith(b"/status") or b"/outspend/" in path
            or TX_INFO.fullmatch(path) is not None)


def pack_chain(path, response, previous=None):
    """Only pack successful public reads. Leave raw transactions and errors alone."""
    if not CHAIN.fullmatch(path):
        raise ValueError("Invalid chain reply")
    if len(response) > LIMIT:
        if not TX_INFO.fullmatch(path) or not response.startswith(HTTP_OK):
            raise ValueError("Invalid chain reply")
        if len(response) > TX_JSON_LIMIT+2:
            raise TransactionTooLarge("Transaction exceeds the JSON limit")
    if response.startswith(HTTP_OK) and fragments(len(response)) > 1:
        body = response[2:]
        if TX_INFO.fullmatch(path):
            if previous == response:
                return UNCHANGED, b""
            candidates = [(RESULT, response), (PACKED_RESULT, pack_tx(body))]
            if previous:
                candidates.append((PACKED_RESULT, pack_tx(body, previous)))
            if all(fragments(len(data)) > 1 for _, data in candidates):
                split = split_tx(path, body)
                if split:
                    candidates.append((PACKED_RESULT, split))
            candidates = [pair for pair in candidates if len(pair[1]) <= LIMIT]
            if not candidates:
                raise TransactionTooLarge("Transaction exceeds the radio limit after packing")
            return min(candidates, key=lambda pair: fragments(len(pair[1])))
        if path.endswith(b"/header") and re.fullmatch(b"[0-9a-f]{160}", body):
            return PACKED_RESULT, bytes.fromhex(body.decode("ascii"))
        if chain_json(path):
            # Each response gets a fresh dictionary. No shared state or reserialization.
            packed = pack_fresh(body)
            if fragments(len(packed)) < fragments(len(response)):
                return PACKED_RESULT, packed
    return RESULT, response


def unpack_chain(path, op, response, previous=None, *, link=None):
    if len(response) > LIMIT or not CHAIN.fullmatch(path):
        raise ValueError("Invalid chain reply")
    facts = None
    if TX_INFO.fullmatch(path) and op == PACKED_RESULT and response.startswith(b"C"):
        if len(response) < 1+CONFIRM.size:
            raise ValueError("Truncated confirmation")
        op, tip, block = CONFIRM.unpack_from(response,1)
        facts = tip, block
        response = response[1+CONFIRM.size:]
        if op == RESULT and not response.startswith(HTTP_OK):
            raise ValueError("Unexpected confirmation status")
    # PACKED_RESULT implies HTTP 200 for chain reads. All other statuses stay literal.
    if op == UNCHANGED:
        if not TX_INFO.fullmatch(path) or previous is None or response:
            raise ValueError("Invalid unchanged transaction")
        response = previous
    elif op == PACKED_RESULT:
        if path.endswith(b"/header") and len(response) == 80:
            response = HTTP_OK + response.hex().encode("ascii")
        elif TX_INFO.fullmatch(path) and response.startswith(b"T"):
            response = HTTP_OK + inflate(response[1:], TX_JSON_LIMIT, TX_FIELDS)
        elif TX_INFO.fullmatch(path) and response.startswith(b"H"):
            response = HTTP_OK + join_tx(path, response[1:])
        elif TX_INFO.fullmatch(path) and response.startswith((b"D",b"d")):
            if previous is None or len(response) <= 33:
                raise ValueError("Missing transaction history")
            compact = response.startswith(b"d")
            if compact and not facts:
                raise ValueError("Missing confirmation data")
            source = previous[2:]+TX_FIELDS+(facts[1].hex().encode("ascii") if compact else b"")
            body = inflate(response[33:], TX_JSON_LIMIT, source, raw=compact)
            if hashlib.sha256(body).digest() != response[1:33]:
                raise ValueError("Transaction reconstruction failed")
            response = HTTP_OK + body
        elif chain_json(path):
            response = HTTP_OK + unpack_fresh(response, LIMIT-2)
        else:
            raise ValueError("Invalid chain encoding")
    elif op != RESULT:
        raise ValueError("Invalid chain encoding")
    # The gateway can choose either representation. Verify both at Station A.
    if TX_INFO.fullmatch(path) and response.startswith(HTTP_OK):
        if len(response) > TX_JSON_LIMIT+2:
            raise TransactionTooLarge("Transaction exceeds the JSON limit")
        tx = transaction_info(path, response[2:])
        if link is not None or facts is not None:
            check_confirmation(link, tx["status"], facts)
    if path.endswith(b"/header") and response.startswith(HTTP_OK):
        if not re.fullmatch(rb"[0-9a-fA-F]{160}", response[2:]):
            raise ValueError("Invalid Bitcoin header")
        header = bytes.fromhex(response[2:].decode("ascii"))
        digest = hashlib.sha256(hashlib.sha256(header).digest()).digest()
        if digest[::-1].hex().encode("ascii") != path.split(b"/")[2]:
            raise ValueError("Bitcoin header does not match the requested block")
    return response


def gateway(link):
    recent = RecentRegistrations()
    last_status = None
    with grpc.secure_channel(checked_host("ark")+":443", grpc.ssl_channel_credentials(),
                             options=OPTIONS) as channel:
        while not link.stopped.is_set():
            try:
                ident, data = link.calls.get(timeout=1)
            except queue.Empty:
                continue
            name = "ChainRead"
            op = RESULT
            try:
                if data.startswith(b"\x00"):
                    op, response = relay_chain(link, data[1:])
                else:
                    sources = None
                    if link.protocol == 3 and getattr(link, "mailbox_delta", False) is True:
                        data, sources = open_mailbox_request(data, recent)
                    method, payload, metadata, digest = decode_call(data, recent, protocol=link.protocol)
                    name = method.split("/")[-1]
                    response = channel.unary_unary(method)(payload, metadata=metadata, timeout=30)
                    if method in REGISTRATIONS:
                        recent.remember(payload)
                    if method == ROUND_STATUS:
                        full = response
                        op, response = status_reply(full, digest, last_status, protocol=link.protocol)
                        last_status = time.monotonic()+900, full
                    else:
                        op, response = encode_reply(method, response, recent, protocol=link.protocol,
                                                    mailbox_sources=sources,
                                                    compact=getattr(link, "mailbox_compact", False) is True)
            except TransactionTooLarge:
                op, response = FAILURE, TX_SIZE_ERROR
            except grpc.RpcError as err:
                op, response = FAILURE, bytes([err.code().value[0]])
            except (OSError, ValueError, http.client.HTTPException):
                op, response = FAILURE, bytes([grpc.StatusCode.UNAVAILABLE.value[0]])
            except Exception as error:
                # Keep the next request serviceable. Never log an RPC body or
                # replay a failed submission, even if the upstream result is lost.
                print("Gateway request error", type(error).__name__)
                op, response = FAILURE, bytes([grpc.StatusCode.UNAVAILABLE.value[0]])
            print("Ark gateway", name, "error" if op == FAILURE else "ok", len(data), len(response))
            try:
                link.write(op, ident, response)
            except OSError:
                link.close()
                return


class LocalArk(grpc.GenericRpcHandler):
    def __init__(self, link):
        self.link = link
        self.cache = {}
        self.recent = RecentRegistrations()
        self.registrations = {}
        self.last_status = None
        self.guard = threading.Lock()
        self.exchange = threading.Lock()

    def register_once(self, request, submit):
        """Only concurrent byte-identical registration RPCs can share an answer."""
        with self.guard:
            active = self.registrations.get(request)
            if active is None:
                owner = self.registrations[request] = Future()
        if active is not None:
            print("Ark registration already in flight")
            return active.result(timeout=490)
        try:
            reply = submit()
            owner.set_result(reply)
            return reply
        except Exception as exc:
            owner.set_exception(exc)
            raise
        finally:
            with self.guard:
                del self.registrations[request]

    def service(self, info):
        method = info.method
        if method not in METHOD_CODE:
            return None

        def exchange(payload, metadata):
            name = method.split("/")[-1]
            # Serialize cache selection through reply processing. A queued RPC
            # must not choose a dictionary that a preceding reply can evict.
            with self.exchange:
                request = encode(method, payload, metadata, self.recent,
                                 protocol=self.link.protocol, compact=True)
                raw_size = len(payload)+META.size+len(metadata["x-user-agent"])
                if len(request) > LIMIT:
                    return grpc.StatusCode.RESOURCE_EXHAUSTED
                # Avoid spending airtime on repeated daemon version and info checks.
                if method in (ARK+"Handshake", ARK+"GetArkInfo"):
                    cached = self.cache.get(method)
                    if cached and cached[0] == request and cached[1] > time.monotonic():
                        return cached[2]
                prior = sources = None
                if (method == READ and self.link.protocol == 3
                        and getattr(self.link, "mailbox_delta", False) is True):
                    request, sources = conditional_mailbox(request, self.recent)
                if method == ROUND_STATUS:
                    cached = self.last_status
                    if cached and cached[0] > time.monotonic():
                        request, prior = conditional_status(request, cached[1])
                print("Ark client", name, "raw", raw_size, "wire", len(request))
                stage = {POST: "deliver", MAIL+"ReadMailbox": "mailbox",
                         ARK+"RequestArkoorCosign": "cosign"}.get(method, "ark")
                if method in ROUND_METHODS:
                    stage = "renew"
                op, result = self.link.call(request, stage="register" if method in REGISTRATIONS else stage)
                if op == FAILURE:
                    return STATUS.get(result[0], grpc.StatusCode.UNKNOWN) if result else grpc.StatusCode.UNKNOWN
                wire_size = len(result)
                if method == ROUND_STATUS:
                    result = restore_status(op, result, prior, protocol=self.link.protocol)
                    self.last_status = (time.monotonic()+900, result)
                else:
                    result = decode_reply(method, op, result, self.recent, protocol=self.link.protocol,
                                          mailbox_sources=sources,
                                          compact=getattr(self.link, "mailbox_compact", False) is True)
                if method in REGISTRATIONS:
                    self.recent.remember(payload)
                if method in (ARK+"Handshake", ARK+"GetArkInfo"):
                    self.cache[method] = (request, time.monotonic()+600, result)
                print("Ark reply", name, "raw", len(result), "wire", wire_size)
                return result

        def dispatch(payload, context):
            metadata = dict(context.invocation_metadata())
            try:
                if method in REGISTRATIONS:
                    key = (method,payload,metadata.get("x-user-agent"),metadata.get("pver"))
                    result = self.register_once(key,lambda: exchange(payload,metadata))
                else:
                    result = exchange(payload,metadata)
                if isinstance(result,grpc.StatusCode):
                    context.abort(result, "Ark upstream error")
                return result
            except RequestTooLarge:
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "Unpacked request exceeds the radio limit")
            except (OSError, ValueError):
                context.abort(grpc.StatusCode.UNAVAILABLE, "Radio unavailable")
        return grpc.unary_unary_rpc_method_handler(dispatch)


class LocalChain(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.encode("ascii", errors="replace")
        if not CHAIN.fullmatch(path):
            return self.send_error(404)
        try:
            link = self.server.link
            if isinstance(link, ReconnectingLink):
                link = link.current
            result = self.server.tip_reads.read(link,path)
            if result is None:
                query, previous = chain_query(link, path, bundle=True)
                reply = link.call(query)
                if TX_INFO.fullmatch(path) and reply == (FAILURE, TX_SIZE_ERROR):
                    # Signal the station even when Bark wraps the failed lookup
                    # in a generic sync-error. Never log the requested ID.
                    self.server.link.tx_limit_hit = time.monotonic()
                    return self.send_error(502, "Transaction exceeds relay capacity")
                result = unpack_chain(path, *reply, previous, link=link)
            remember_tx(link, path, result)
            if len(result) < 2:
                raise ValueError("Missing chain response")
            code = struct.unpack_from("!H", result)[0]
            if code not in (200,404):
                raise ValueError("Bad chain response")
            self.send_response(code)
            self.send_header("Content-Length", str(len(result)-2))
            self.end_headers()
            self.wfile.write(result[2:])
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, ValueError):
            try:
                self.send_error(503)
            except (BrokenPipeError, ConnectionResetError):
                pass


def attach(link):
    if link.side == "b":
        def serve():
            try:
                gateway(link)
            except Exception as error:
                print("Gateway unavailable", type(error).__name__)
                link.close()
        threading.Thread(target=serve, daemon=True).start()


class SessionArk(grpc.GenericRpcHandler):
    """Bind each RPC and its compression cache to the session it started on."""

    def __init__(self, link):
        self.link = link
        self.handler = None
        self.lock = threading.Lock()

    def service(self, info):
        with self.lock:
            session = self.link.current
            if self.handler is None or self.handler.link is not session:
                self.handler = LocalArk(session)
            return self.handler.service(info)


def start(link, rpc_port=7351, chain_port=7352):
    if link.side == "b":
        return attach(link)
    rpc = grpc.server(ThreadPoolExecutor(max_workers=3), maximum_concurrent_rpcs=4, options=LOCAL_OPTIONS)
    handler = SessionArk(link) if isinstance(link, ReconnectingLink) else LocalArk(link)
    rpc.add_generic_rpc_handlers((handler,))
    bound_port = rpc.add_insecure_port(f"127.0.0.1:{rpc_port}")
    if not bound_port:
        raise RuntimeError("Cannot bind local Ark adapter")
    chain = ThreadingHTTPServer(("127.0.0.1", chain_port), LocalChain)
    # Port zero lets simultaneous test pairs use independent loopback listeners.
    chain.rpc_port = bound_port
    chain.tip_reads = TipReads()
    chain.link = link
    rpc.start()
    threading.Thread(target=chain.serve_forever, daemon=True).start()
    return rpc, chain
