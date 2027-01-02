"""Network-bound Ark and limited chain methods. The radio never selects a network host."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import hashlib
import http.client
import json
import lzma
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import queue
import re
import struct
import threading
import time
import zlib

import grpc
import mailwatch
import lnwatch
import lnpack
import proofcpu

from meshlink import RESULT, FAILURE, PACKED_RESULT, UNCHANGED, FRESH_RESULT, LIMIT, RPC_LIMIT, CHUNK, MESSAGE, ReconnectingLink
from vtxocache import IncomingOutputs, Mailbox, output_list, proof_lifetime, session_proofs
from routes import chain_burst_enabled, MAILBOX_PORT, isolate, checked_host, network, lightning_enabled, onchain_enabled
from proofstore import ProofStore, SLOTS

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
# Plain method 15 carries a one-byte BOLT11 submethod after the metadata.
# Only the invoice field can be recoded. No Lightning proof dictionaries or RPC caches.
LIGHTNING_CODE = 15
LIGHTNING = tuple(ARK+name for name in (
    "RequestLightningPayHtlcCosign", "InitiateLightningPayment",
    "CheckLightningPayment", "RequestLightningPayHtlcRevocation",
    "StartLightningReceive", "CheckLightningReceive", "PrepareLightningReceiveClaim",
    "ClaimLightningReceive", "CancelLightningReceive"))
INVOICE_SEND = ARK+"InitiateLightningPayment"
INVOICE_PREPARE = ARK+"PrepareLightningReceiveClaim"
INVOICE_REPLIES = (lnwatch.START, lnwatch.RECEIVE, INVOICE_PREPARE)
PACKED_SEND = 0x80 | LIGHTNING.index(INVOICE_SEND)
# Plain 29 only. DELTA|29 remains a registration reference.
OFFBOARD_CODE = 29
OFFBOARD = tuple(ARK+m for m in ("GetOffboardFeeRate","PrepareOffboard","FinishOffboard"))
BROADCAST = b"\x00\x0c"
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


SCRIPT_HISTORY = re.compile(rb"/scripthash/([0-9a-f]{64})/txs")
SCRIPT_PAGE = re.compile(rb"/scripthash/[0-9a-f]{64}/txs/chain/[0-9a-f]{64}")
CHAIN = re.compile(rb"/(?:blocks|blocks/tip/(?:height|hash)|block-height/[0-9]{1,8}|fee-estimates|"
                   rb"scripthash/[0-9a-f]{64}/txs(?:/chain/[0-9a-f]{64})?|"
                   rb"tx/[0-9a-f]{64}(?:/raw|/status|/outspend/[0-9]{1,6})?|block/[0-9a-f]{64}/header)")
STATUS = {code.value[0]: code for code in grpc.StatusCode}
META = struct.Struct("!BBB")
REGISTRATIONS = (ARK+"RegisterVtxoTransactions", ARK+"RegisterVtxos")
PACKED = 128
REFERENCE = 64
DELTA = 32
MIXED_REFERENCE = REFERENCE | DELTA
RANGE_DELTA = PACKED | DELTA
HASHES = struct.Struct("!32s32s")
# The raw form replaces the hash pair with a 32-byte commitment and a
# one-byte marker. It also omits the 10-byte zlib dictionary wrapper.
RAW_DELTA_SAVING = HASHES.size - 33 + 10
# Two reserved method codes, valid only with the DELTA flag.
COMPACT_DELTA = {29: REGISTRATIONS[0], 30: REGISTRATIONS[1]}
POST = MAIL+"PostArkoorMessage"
READ = MAIL+"ReadMailbox"
FRESH_REQUESTS = (ARK+"RequestArkoorCosign", POST)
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
WIDE_SLICE = struct.Struct("!II32s32s")


def request_limit(method):
    if method in LIGHTNING:
        return RPC_LIMIT
    return raw_limit() if method in (*REGISTRATIONS, POST, ARK+"RequestArkoorCosign") else LIMIT


def reply_limit(method):
    if method in LIGHTNING:
        return RPC_LIMIT
    return raw_limit() if method == READ or method in FRESH_REPLIES else LIMIT


def raw_limit():
    # Keep the on-radio application message at RPC_LIMIT. Ark and Barkd may
    # exchange a larger proof locally if its bounded encoding fits the radio.
    return 512 * 1024 if RPC_LIMIT > LIMIT else LIMIT



OPTIONS = (("grpc.enable_retries", 0), ("grpc.enable_http_proxy", 0), ("grpc.max_receive_message_length", raw_limit()),
           ("grpc.max_send_message_length", raw_limit()))
# Bark 0.9.3 uses 20-second HTTP/2 keepalives, even while idle. Permit those
# only on the loopback server. Both local and upstream gRPC use the same
# bounded raw proof ceiling; the radio still enforces its smaller cap.
LOCAL_OPTIONS = OPTIONS + (("grpc.keepalive_permit_without_calls", 1),
                           ("grpc.http2.min_ping_interval_without_data_ms", 15000))


def delta_commitment(method, key, digest):
    """Bind the RPC and both full SHA-256 hashes to a single 32-byte value."""
    return hashlib.sha256(b"registration-delta-v1"+bytes([METHOD_CODE[method]])+key+digest).digest()


# Large v3 proof changes can refer to any range of one recent output
# list, including matches beyond the 32 KiB DEFLATE history window.
RANGE = struct.Struct("!II")
LITERAL = 0xffffffff
MATCHER = proofcpu.select(os.getenv("BM_CPU", "auto"))
RANGE_HEADER = b"\x02"
RANGE_PACKED = b"\x03"
RANGE_FINE = b"\x04"


def source_ttl(*, receive=False):
    return proof_lifetime(RPC_LIMIT > LIMIT, receive=receive)


def range_patch(data, source, *, stride=64, dense=False, half_step=False):
    if stride not in (32,64):
        raise ValueError("Invalid proof anchor size")
    if dense and (stride != 32 or max(len(data), len(source)) > 65536):
        raise ValueError("Dense proof search exceeds bounds")
    if half_step and (dense or stride != 32 or len(data)>65536 or len(source)>262144):
        raise ValueError("Half-step proof search exceeds bounds")
    step = 1 if dense else stride
    if half_step:
        # Keep every 16-byte anchor. A smaller source fits the intermediate
        # offsets in the same 16,384-entry budget without a second index.
        step = 8 if len(source) <= 131072 else 16
    if MATCHER is not None:
        patch = MATCHER.encode(data, source, stride, step)
        if patch is not None:
            # Verify native instructions before spending airtime. Recompute
            # with the reference encoder on malformed or inexact output.
            try:
                if apply_ranges(patch, 0, source, len(data), stride) == data:
                    return patch
            except ValueError:
                pass
    table = {source[i:i+stride]:i for i in range(0,len(source)-stride+1,step)}
    return match_ranges(data, source, stride, table)


def match_ranges(data, source, stride, table):
    result = bytearray()
    pos = last = 0
    while pos+stride <= len(data):
        offset = table.get(data[pos:pos+stride])
        if offset is None:
            pos += 1
            continue
        start,end = extend_match(data,source,offset,pos)
        start = max(last,start)
        if start > last:
            result.extend(RANGE.pack(LITERAL,start-last))
            result.extend(data[last:start])
        result.extend(RANGE.pack(offset+start-pos,end-start))
        pos = last = end
    if last < len(data):
        result.extend(RANGE.pack(LITERAL,len(data)-last))
        result.extend(data[last:])
    return bytes(result)


def fill_literal_gaps(patch, source):
    """Search only unmatched mailbox spans in a locally generated patch."""
    if len(patch) > 65536+RANGE.size or len(source) > 262144:
        return None
    gaps = []
    pos = 0
    while pos < len(patch):
        offset, size = RANGE.unpack_from(patch, pos)
        pos += RANGE.size
        if offset == LITERAL:
            if size >= 32:
                gaps.append((pos, pos+size))
            pos += size
    # A single long new tail is common and rarely benefits from a scan.
    if len(gaps) < 2:
        return None
    # Index the smaller side in reverse. Reserve one rounding slot per
    # literal so at most 16,384 keys are live, even with uneven spans.
    budget = 16384-len(gaps)
    positions = sum(end-start-31 for start, end in gaps)
    step = (positions+budget-1)//budget
    targets = dict.fromkeys(patch[i:i+32] for start, end in gaps
                            for i in range(start, end-31, step))
    found = MATCHER.locate(source, targets) if MATCHER is not None else None
    if found is None:
        found = False
        for i in range(len(source)-31):
            word = source[i:i+32]
            if word in targets:
                targets[word] = i
                found = True
    else:
        targets = found
    if not found:
        return None
    out = bytearray()
    pos = 0
    for start, end in gaps:
        out.extend(patch[pos:start-RANGE.size])
        out.extend(match_ranges(patch[start:end], source, 32, targets))
        pos = end
    out.extend(patch[pos:])
    return bytes(out)


def mailbox_range_delta(data, sources):
    return large_delta(data, sources, mailbox=True)


def refine_mailbox(data, sources, best, small):
    # A shared 32-byte span can fall between both aligned source probes.
    # An aligned combined source can narrowly beat one slot, then exceed
    # the dense index budget. Reuse the best validated small candidate
    # from the same pass. Still build at most one extra index.
    if not best or fragments(len(best)) <= 8 or len(data) > 65536:
        return best
    # Without a competitive small slot, use one bounded sparse index.
    dense = small is not None and len(small) <= 2*len(best)
    hashes = (small if dense else best)[1:1+HASHES.size]
    source = sources[hashes[:32]][1]
    if len(source)>262144:
        return best
    patch = range_patch(data, source, stride=32, dense=dense, half_step=not dense)
    alternative = None
    for stream in (patch, None if dense else fill_literal_gaps(patch, source)):
        if stream is None:
            continue
        candidate = min(RANGE_FINE+hashes+stream,
                        RANGE_PACKED+hashes+zlib.compress(stream,9,wbits=-15), key=len)
        if fragments(len(candidate)) < fragments(len(best)):
            best = candidate
        # Short matches in the instruction stream can cost more than
        # literals. Try filtered DEFLATE only for a compressible patch.
        if candidate.startswith(RANGE_PACKED) and fragments(len(candidate)) == fragments(len(best)):
            codec = zlib.compressobj(9, wbits=-15, strategy=zlib.Z_FILTERED)
            filtered = RANGE_PACKED+hashes+codec.compress(stream)+codec.flush()
            if alternative is None or len(filtered) < len(alternative):
                alternative = filtered
    if alternative and fragments(len(alternative)) < fragments(len(best)):
        return alternative
    return best


def large_delta(data, sources, *, compress=True, minimum=LIMIT, mailbox=False):
    if not minimum < len(data) <= raw_limit():
        return None
    best = small = None
    digest = hashlib.sha256(data).digest()
    for key,(created,source) in sources.items():
        if (not 0 < len(source) <= raw_limit() or time.monotonic()-created > source_ttl()
                or hashlib.sha256(source).digest()!=key or not output_list(source)):
            continue
        for marker,stride in ((RANGE_HEADER,64),(RANGE_FINE,32)):
            patch = range_patch(data,source,stride=stride)
            plain = marker+HASHES.pack(key,digest)+patch
            if compress:
                encoded = RANGE_PACKED+plain[1:1+HASHES.size]+zlib.compress(patch,9,wbits=-15)
                candidate = min((plain,encoded),key=lambda item:(fragments(len(item)),len(item)))
            else:
                # Cosign-specific bytes remain literal; only byte-identical
                # public output ranges from this session may be referenced.
                candidate = plain
            if best is None or (fragments(len(candidate)),len(candidate)) < (fragments(len(best)),len(best)):
                best = candidate
            if mailbox and len(source)<=65536 and (small is None or len(candidate)<len(small)):
                small = candidate
    return refine_mailbox(data, sources, best, small) if mailbox else best


def restore_ranges(data, sources, maximum, *, minimum=LIMIT):
    pos = 1+HASHES.size
    if data.startswith(RANGE_PACKED):
        if not pos < len(data) <= RPC_LIMIT:
            raise ValueError("Invalid compressed proof patch")
        # A canonical patch needs at most one 8-byte literal header beyond
        # the largest allowed restored message. Reject longer streams here.
        data = RANGE_HEADER+data[1:pos]+inflate(data[pos:],raw_limit()+RANGE.size,raw=True)
        capacity = pos+raw_limit()+RANGE.size
        anchor = 32
    else:
        capacity = RPC_LIMIT
        anchor = 32 if data.startswith(RANGE_FINE) else 64
    if not pos < len(data) <= capacity or not data.startswith((RANGE_HEADER,RANGE_FINE)):
        raise ValueError("Invalid proof patch")
    key,digest = HASHES.unpack_from(data,1)
    created,source = sources.get(key,(0,b""))
    if (not 0 < len(source) <= raw_limit() or time.monotonic()-created > source_ttl(receive=True)
            or hashlib.sha256(source).digest()!=key or not output_list(source)):
        raise ValueError("Missing proof source")
    out = apply_ranges(data, pos, source, maximum, anchor)
    if len(out) <= minimum or hashlib.sha256(out).digest()!=digest:
        raise ValueError("Proof digest mismatch")
    return bytes(out)


def apply_ranges(data, pos, source, maximum, anchor):
    out = bytearray()
    last_literal = False
    while pos < len(data):
        if len(data)-pos < RANGE.size:
            raise ValueError("Short proof instruction")
        offset,n = RANGE.unpack_from(data,pos)
        pos += RANGE.size
        if not 0 < n <= maximum-len(out):
            raise ValueError("Invalid proof length")
        if offset == LITERAL:
            if last_literal or pos+n > len(data):
                raise ValueError("Invalid proof literal")
            out.extend(data[pos:pos+n])
            pos += n
        else:
            if n < anchor or offset+n > len(source):
                raise ValueError("Invalid proof range")
            out.extend(source[offset:offset+n])
        last_literal = offset == LITERAL
    return out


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
    # Most short proof matches end near the anchor. Probe nearby bytes
    # before a binary search can copy large slices on either side.
    lo, hi = 0, min(i, j)
    if hi and data[j-1] != base[i-1]:
        hi = 0
    elif hi > 16 and data[j-16:j] != base[i-16:i]:
        hi = 15
    while lo < hi:
        n = (lo+hi+1)//2
        if data[j-n:j] == base[i-n:i]:
            lo = n
        else:
            hi = n-1
    start = j-lo
    lo, hi = 32, min(len(base)-i, len(data)-j)
    if hi > 32 and data[j+32] != base[i+32]:
        hi = 32
    elif hi > 64 and data[j+32:j+64] != base[i+32:i+64]:
        hi = 63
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


# Reserved method 31 is local to the two authenticated relay endpoints.
# A single inventory and a one-byte mask synchronize a fresh session.
PROOF_OFFER = bytes([31])


class RecentRegistrations:
    """Fresh slots per session. Only mutually confirmed proofs can seed them."""

    def __init__(self):
        self.store = None
        self.initialized = False
        self.incoming = IncomingOutputs()
        self.entries = {}
        self.lock = threading.Lock()

    def initialize(self, link):
        if self.initialized:
            return
        pair = getattr(link, "cache_pair", None)
        if isinstance(pair, bytes) and len(pair) == 32 and link.session_proofs is True:
            self.store = ProofStore(network(), link.side, pair, raw_limit())
        self.initialized = True

    def offer(self, link):
        if self.initialized:
            return
        if getattr(link, "offer_cache", False) is True and not link.connected.wait(1):
            raise ConnectionError("Pairing in progress")
        self.initialize(link)
        if self.store is None:
            return
        snapshot = self.store.load()
        if not snapshot:
            return
        try:
            op, reply = link.call(PROOF_OFFER+b"".join(snapshot), stage="proofs")
            if op != RESULT or len(reply) != 1 or reply[0] >= 1 << len(snapshot):
                raise ValueError("Invalid proof inventory response")
            for i, payload in enumerate(snapshot.values()):
                if reply[0] & (1 << i):
                    self.remember(payload, persist=False)
        except (OSError, ValueError):
            link.close()
            raise

    def accept(self, link, inventory):
        if self.initialized or not 0 < len(inventory) <= 32*SLOTS or len(inventory)%32:
            raise ValueError("Unexpected proof inventory")
        keys = [inventory[i:i+32] for i in range(0,len(inventory),32)]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate proof")
        self.initialize(link)
        if self.store is None:
            raise ValueError("Proof reuse unavailable")
        snapshot = self.store.load()
        mask = 0
        for i, key in enumerate(keys):
            if key in snapshot:
                self.remember(snapshot[key], persist=False)
                mask |= 1 << i
        return bytes([mask])

    def remember(self, payload, *, persist=True):
        key = hashlib.sha256(payload).digest()
        with self.lock:
            self.entries.pop(key, None)
            self.entries[key] = (time.monotonic(), payload)
            if len(self.entries) > SLOTS:
                del self.entries[next(iter(self.entries))]
            if persist and self.store is not None and output_list(payload):
                self.store.save(value for _, value in self.entries.values())

    def range_sources(self, entries):
        """Add one virtual source only for large patches on cache-enabled pairs."""
        if (self.store is None or len(entries) < 2 or
                sum(len(item[1]) for item in entries.values()) > raw_limit()):
            return entries
        # Sort by digest so both peers reconstruct exactly the same dictionary.
        # Keep it out of the four real slots, compact codecs and disk snapshots.
        ordered = [entries[k] for k in sorted(entries)]
        group = b"".join(payload for _, payload in ordered)
        if not output_list(group):
            return entries
        combined = entries.copy()
        combined.setdefault(hashlib.sha256(group).digest(), (min(t for t,_ in ordered), group))
        return combined

    def sources(self, *, ranges=False):
        """Current TLS session only. Never retain a mailbox envelope."""
        with self.lock:
            registrations = dict(self.entries)
        if ranges:
            registrations = self.range_sources(registrations)
        with self.incoming.lock:
            incoming = dict(self.incoming.entries)
        # A single wallet registration can span several mailbox messages.
        # Protobuf repeated byte fields concatenate losslessly. Bind the
        # exact source order through its full digest and expire the oldest.
        if len(incoming)>1:
            group = b"".join(payload for _,payload in incoming.values())
            if len(group) <= raw_limit():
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
                if now-item[0] <= source_ttl() and output_list(item[1])}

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
            if time.monotonic()-created > source_ttl() or not output_list(source):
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
        if (source is None or time.monotonic()-created > source_ttl(receive=True)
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
            if (time.monotonic()-created > source_ttl(receive=True) or hashlib.sha256(source).digest() != key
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
                if time.monotonic()-created > source_ttl():
                    continue
                offset = source.find(payload[40:])
                if offset != -1:
                    layout = WIDE_SLICE if max(offset,len(payload)-40) > 65535 else SLICE
                    return payload[:40]+layout.pack(offset, len(payload)-40, digest,
                                                    hashlib.sha256(payload).digest())
        return None

    def expand(self, payload):
        layout = WIDE_SLICE if RPC_LIMIT > LIMIT and len(payload)==40+WIDE_SLICE.size else SLICE
        if len(payload) != 40+layout.size:
            raise ValueError("Bad reference size")
        offset, length, key, digest = layout.unpack_from(payload, 40)
        with self.lock:
            created, source = self.entries.get(key, (0, b""))
        if time.monotonic()-created > source_ttl(receive=True) or offset+length > len(source) or length < 144:
            raise ValueError("Missing registration")
        result = payload[:40] + source[offset:offset+length]
        if hashlib.sha256(result).digest() != digest:
            raise ValueError("Mismatch in reconstructed message")
        return result


_invoice_pack = ContextVar("invoice_pack", default=False)
_fragment_budget = ContextVar("fragment_budget", default=None)


@contextmanager
def radio_encoding(link):
    # Resolve after negotiation for each call. gRPC workers serve multiple sessions.
    token = _fragment_budget.set(CHUNK+8 if getattr(link, "slim", False) is True else CHUNK)
    invoice = _invoice_pack.set(getattr(link, "ln_pack", False) is True)
    history = session_proofs.set(getattr(link, "session_proofs", False) is True)
    try:
        yield
    finally:
        _invoice_pack.reset(invoice)
        session_proofs.reset(history)
        _fragment_budget.reset(token)


def fragments(size):
    # Minimum for one unpadded TLS 1.3 record and one application frame.
    budget = _fragment_budget.get() or CHUNK
    return (size + MESSAGE.size + 22 + budget - 1) // budget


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


# Raw LZMA2 with a fixed dictionary. Never accept a remote memory setting.
LONG_FILTER = [{"id": lzma.FILTER_LZMA2, "dict_size": 128 * 1024, "preset": 4}]


def pack_fresh_outputs(data):
    standard = split_blocks(data, pack_fresh(data), 0, fresh=True)
    if LIMIT < len(data) <= raw_limit():
        body = lzma.compress(data, format=lzma.FORMAT_RAW, filters=LONG_FILTER)
        candidate = b"\x01" + hashlib.sha256(data).digest() + body
        if fragments(len(candidate)) < min(fragments(len(standard)),fragments(len(data))):
            return candidate
    return standard


def unpack_fresh(data, maximum):
    if maximum > LIMIT and data.startswith(b"\x01"):
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=LONG_FILTER)
        try:
            body = decoder.decompress(data[33:], max_length=maximum+1)
        except lzma.LZMAError as exc:
            raise ValueError("Invalid long output stream") from exc
        if (not LIMIT < len(body) <= maximum or not decoder.eof or decoder.unused_data
                or hashlib.sha256(body).digest() != data[1:33]):
            raise ValueError("Invalid long output boundary or digest")
        return body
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
    if (source is None or time.monotonic()-created > source_ttl(receive=True)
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
        if (now-created > source_ttl(receive=True) or not 0 < len(source) <= raw_limit()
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
    if len(raw) > reply_limit(method):
        raise RequestTooLarge("Oversize upstream response")
    if (method in INVOICE_REPLIES and protocol == 3 and _invoice_pack.get()
            and lightning_enabled() and fragments(len(raw)) > 1):
        packed = lnpack.pack(raw, nested=method==INVOICE_PREPARE)
        if packed and fragments(len(packed)) < fragments(len(raw)):
            return FRESH_RESULT, packed
    if method == READ and len(raw) >= CHUNK:
        payments, pure = recent.incoming.extract(raw)
        if pure and mailbox_sources and len(raw) > LIMIT:
            mailbox_sources = recent.range_sources(mailbox_sources)
        reply = mailbox_reply(raw, pure, protocol, mailbox_sources, compact)
        # Commit only after a sendable reply exists. A failure leaves both
        # peers using the same ordered reference slots, even for mixed batches.
        if payments:
            recent.incoming.store(payments)
        return reply
    if protocol == 3 and method in FRESH_REPLIES and fragments(len(raw)) > 1:
        # One independent stream per response. No dictionaries or retention.
        packed = pack_fresh_outputs(raw)
        if len(packed) <= RPC_LIMIT and fragments(len(packed)) < fragments(len(raw)):
            return FRESH_RESULT, packed
    if len(raw) > RPC_LIMIT:
        raise RequestTooLarge("Reply cannot fit the radio limit")
    return RESULT, raw


def mailbox_reply(raw, pure, protocol, mailbox_sources, compact):
    if pure:
        packed = pack_fresh_outputs(raw)
        op, ordinary = RESULT, raw
        if len(packed) <= RPC_LIMIT and fragments(len(packed)) < fragments(len(raw)):
            op, ordinary = PACKED_RESULT, packed
        if protocol == 3 and mailbox_sources and len(raw)>LIMIT:
            patch = mailbox_range_delta(raw,mailbox_sources)
            if patch and len(patch) <= RPC_LIMIT and fragments(len(patch)) < fragments(len(ordinary)):
                return FRESH_RESULT, patch
        if protocol == 3 and mailbox_sources and len(raw) <= LIMIT:
            delta = mailbox_delta(raw, mailbox_sources)
            if compact:
                candidate = compact_mailbox(raw, mailbox_sources)
                if delta is None or len(candidate) < len(delta):
                    delta = candidate
            if delta and len(delta) <= RPC_LIMIT and fragments(len(delta)) < fragments(len(ordinary)):
                print("Mailbox delta selected", len(ordinary), len(delta))
                return FRESH_RESULT, delta
        if len(ordinary) > RPC_LIMIT:
            raise RequestTooLarge("Mailbox reply cannot fit the radio limit")
        return op, ordinary
    if len(raw) > RPC_LIMIT:
        raise RequestTooLarge("Reply cannot fit the radio limit")
    return RESULT, raw


def mailbox_codec(op, data, sources):
    """Classify only after decoding. No request or proof data enters the report."""
    marker = data[:1]
    if op == PACKED_RESULT:
        return "lzma2" if marker == b"\x01" else "deflate"
    if op != FRESH_RESULT:
        return "raw"
    if marker in (RANGE_HEADER, RANGE_PACKED, RANGE_FINE):
        group = "combined" if data[1:33] not in sources else "range"
        return group + {RANGE_PACKED: "_deflate", RANGE_FINE: "_32", RANGE_HEADER: "_64"}[marker]
    return "delta" if marker == b"\x01" else "compact"


def decode_reply(method, op, data, recent, *, protocol=2, mailbox_sources=None, compact=False):
    if len(data) > RPC_LIMIT:
        raise ValueError("Oversize reply")
    if (op == FRESH_RESULT and method in INVOICE_REPLIES and protocol == 3
            and _invoice_pack.get() and lightning_enabled()):
        return lnpack.unpack(data, reply_limit(method), nested=method==INVOICE_PREPARE)
    if protocol == 3 and op == FRESH_RESULT and method == READ and mailbox_sources:
        if RPC_LIMIT > LIMIT and data.startswith((RANGE_HEADER,RANGE_PACKED,RANGE_FINE)):
            raw = restore_ranges(data,recent.range_sources(mailbox_sources),reply_limit(method))
        elif compact and data and data[0] != 1:
            raw = restore_compact_mailbox(data, mailbox_sources)
        else:
            raw = restore_mailbox(data, mailbox_sources)
        if not recent.incoming.remember(raw, allow_mixed=False):
            raise ValueError("Unexpected mailbox message")
        print("Mailbox delta verified", len(raw), len(data))
        return raw
    if protocol == 3 and op == FRESH_RESULT and method in FRESH_REPLIES:
        return unpack_fresh(data, reply_limit(method))
    if op == PACKED_RESULT:
        if method != READ:
            raise ValueError("Unexpected compressed reply")
        data = unpack_fresh(data, reply_limit(method))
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
    ln = method in LIGHTNING and protocol == 3 and lightning_enabled()
    chain = method in OFFBOARD and protocol==3 and onchain_enabled()
    if (method not in METHOD_CODE and not ln and not chain) or not 1 <= len(agent) <= 100 or version not in (0, 4, 5, 6):
        raise ValueError("Unsupported RPC")
    if chain:
        payload = bytes([OFFBOARD.index(method)]) + payload
    if ln:
        payload = bytes([LIGHTNING.index(method)]) + payload
    if META.size + len(agent) + len(payload) > request_limit(method):
        raise RequestTooLarge("Oversize request")
    index = OFFBOARD_CODE if chain else LIGHTNING_CODE if ln else METHOD_CODE[method]
    # Only VTXO lists from this session's registrations and incoming payments.
    # Never use chat, mailbox authentication or arbitrary RPCs as a dictionary.
    if method in REGISTRATIONS and len(payload) >= CHUNK:
        if len(payload)>RPC_LIMIT and not output_list(payload):
            raise RequestTooLarge("Large registration must contain canonical outputs")
        overhead = META.size + len(agent)
        # Compare the bytes that will actually cross the radio. Registration
        # flags change the method byte, never the public metadata marker.
        if compact:
            overhead = len(compact_rpc(META.pack(index, version, len(agent)) + agent))
        large = RPC_LIMIT > LIMIT and protocol == 3
        reference = recent.incoming.reference(payload,large=large) if recent is not None else None
        # Keep one-packet references ahead of any second compression pass.
        packed = (zlib.compress(payload, 9) if reference and fragments(len(reference)+overhead) == 1
                  else pack_outputs(payload, overhead))
        # Keep all 64 mailbox indices available before trying mixed slots.
        # A one-fragment mixed reference also makes a long LZMA pass redundant.
        form = REFERENCE
        packed_fits = fragments(len(packed)+overhead) == 1
        if not packed_fits and not reference and protocol == 3 and recent is not None:
            reference = recent.incoming.reference(payload, recent.registered_slots(),large=large)
            form = MIXED_REFERENCE
        if (large and len(payload)>LIMIT and not packed_fits
                and (not reference or fragments(len(reference)+overhead) > 1)
                and output_list(payload)):
            # The ordinary stream was already measured by pack_outputs.
            # Try only LZMA2 here; another fresh DEFLATE pass is redundant.
            body = lzma.compress(payload,format=lzma.FORMAT_RAW,filters=LONG_FILTER)
            candidate = b"\x01"+hashlib.sha256(payload).digest()+body
            if fragments(len(candidate)+overhead)<fragments(len(packed)+overhead):
                packed = candidate
        flag, best = 0, payload
        if fragments(len(packed)+overhead) < fragments(len(best)+overhead):
            flag, best = PACKED, packed
        if recent is not None and fragments(len(best)+overhead) > 1:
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
                if large and len(payload)>LIMIT and output_list(payload):
                    patch = large_delta(payload,recent.sources(ranges=True))
                    if patch and fragments(len(patch)+overhead) < fragments(len(best)+overhead):
                        index = METHOD_CODE[method]
                        flag,best = RANGE_DELTA,patch
        index |= flag
        payload = best
    elif method in FRESH_REQUESTS and RPC_LIMIT>LIMIT and protocol==3 and len(payload)>=CHUNK:
        reference = recent.pack(payload) if method == POST and recent is not None else None
        if reference is not None:
            index |= REFERENCE
            payload = reference
        else:
            original = payload
            overhead = META.size+len(agent)
            if compact:
                overhead = len(compact_rpc(META.pack(index,version,len(agent))+agent))
            packed = pack_fresh_outputs(payload)
            if fragments(len(packed)+overhead)<fragments(len(payload)+overhead):
                index |= PACKED
                payload = packed
            if recent is not None and len(original)>(CHUNK if method == ARK+"RequestArkoorCosign" else LIMIT):
                patch = large_delta(original,recent.sources(ranges=True),compress=method == POST,
                                    minimum=CHUNK if method == ARK+"RequestArkoorCosign" else LIMIT)
                if patch and fragments(len(patch)+overhead)<fragments(len(payload)+overhead):
                    index = (index & ~PACKED) | RANGE_DELTA
                    payload = patch
    elif method == POST and recent is not None:
        reference = recent.pack(payload)
        if reference is not None:
            index |= REFERENCE
            payload = reference
    request = META.pack(index, version, len(agent)) + agent + payload
    request = compact_rpc(request) if compact else request
    if method == INVOICE_SEND and _invoice_pack.get() and fragments(len(request)) > 1:
        packed = lnpack.pack(payload[1:])
        overhead = len(request)-len(payload)
        if packed and fragments(overhead+1+len(packed)) < fragments(len(request)):
            request = request[:overhead] + bytes([PACKED_SEND]) + packed
    if len(request) > RPC_LIMIT:
        raise RequestTooLarge("Request cannot fit the radio limit")
    return request


def decode(data, recent=None, *, protocol=2):
    if data and data[0] in READ_HEADERS:
        data = READ_HEADERS[data[0]] + data[1:]
    elif len(data) >= 2 and data[1] in PUBLIC_HEADERS:
        data = data[:1] + PUBLIC_HEADERS[data[1]] + data[2:]
    if len(data) < META.size or len(data) > RPC_LIMIT:
        raise ValueError("Bad request size")
    ix, version, size = META.unpack_from(data)
    flag = ix & (PACKED|REFERENCE|DELTA)
    ix &= ~(PACKED|REFERENCE|DELTA)
    compact = flag == DELTA and ix in COMPACT_DELTA
    if compact:
        ix = METHOD_CODE[COMPACT_DELTA[ix]]
    agent = data[3:3+size]
    ln = ix == LIGHTNING_CODE and not flag and protocol == 3 and lightning_enabled()
    chain = ix==OFFBOARD_CODE and not flag and protocol==3 and onchain_enabled()
    if (ix not in METHOD_BY_CODE and not ln and not chain) or version not in (0, 4, 5, 6) or len(agent) != size:
        raise ValueError("Unsupported method")
    if not re.fullmatch(rb"[a-z0-9_-]{1,32}/[\x21-\x7e]{1,67}", agent):
        raise ValueError("Unsupported client")
    metadata = [("x-user-agent", agent.decode("ascii"))]
    if version:
        metadata.append(("pver", str(version)))
    payload = data[3+size:]
    if chain:
        if not payload or payload[0]>=len(OFFBOARD) or len(data)>LIMIT:
            raise ValueError("Invalid offboard RPC")
        return OFFBOARD[payload[0]],payload[1:],metadata
    if ln:
        if payload and payload[0] == PACKED_SEND and _invoice_pack.get():
            raw = lnpack.unpack(payload[1:], RPC_LIMIT-META.size-size-1)
            return INVOICE_SEND, raw, metadata
        if not payload or payload[0] >= len(LIGHTNING):
            raise ValueError("Unknown Lightning RPC")
        return LIGHTNING[payload[0]], payload[1:], metadata
    method = METHOD_BY_CODE[ix]
    maximum = request_limit(method) - META.size - size
    if len(payload) > maximum:
        raise ValueError("Oversize method payload")
    if flag == RANGE_DELTA and protocol==3 and RPC_LIMIT>LIMIT:
        if method not in (*REGISTRATIONS,POST,ARK+"RequestArkoorCosign") or recent is None:
            raise ValueError("Unexpected range delta")
        payload = restore_ranges(payload,recent.sources(ranges=True),maximum,
                                 minimum=CHUNK if method == ARK+"RequestArkoorCosign" else LIMIT)
        if method in REGISTRATIONS and not output_list(payload):
            raise ValueError("Invalid proof outputs")
    elif flag == DELTA:
        if method not in REGISTRATIONS or recent is None:
            raise ValueError("Unexpected registration delta")
        payload = (recent.restore_compact(method,payload,maximum) if compact
                   else recent.restore_delta(payload,maximum))
    elif flag == MIXED_REFERENCE and protocol == 3:
        if method not in REGISTRATIONS or recent is None:
            raise ValueError("Unexpected mixed output reference")
        payload = recent.incoming.expand(payload, maximum, recent.registered_slots(),large=RPC_LIMIT > LIMIT)
    elif flag == REFERENCE:
        if recent is None:
            raise ValueError("Unexpected reference")
        if method in REGISTRATIONS:
            payload = recent.incoming.expand(payload,maximum,large=RPC_LIMIT > LIMIT and protocol==3)
        elif method == POST:
            payload = recent.expand(payload)
        else:
            raise ValueError("Unexpected reference")
        if len(payload) > maximum:
            raise ValueError("Oversize expansion")
    elif flag == PACKED:
        if method in FRESH_REQUESTS and protocol == 3 and RPC_LIMIT > LIMIT:
            payload = unpack_fresh(payload, maximum)
        elif method not in REGISTRATIONS:
            raise ValueError("Compression forbidden here")
        elif protocol == 3 and RPC_LIMIT > LIMIT and payload.startswith(b"\x01"):
            payload = unpack_fresh(payload, maximum)
            if not output_list(payload):
                raise ValueError("Expected registered outputs")
        else:
            payload = inflate(payload, maximum)
            if len(payload) > RPC_LIMIT and not output_list(payload):
                raise ValueError("Expected registered outputs")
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


# One list per radio exchange. Only the serial gateway loop can hand off an
# idle connection to the next exchange. No response body is handed off.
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
        maximum = TX_JSON_LIMIT if tx else (RPC_LIMIT-2 if RPC_LIMIT > LIMIT and SCRIPT_PAGE.fullmatch(path)
                                          else 65533 if RPC_LIMIT > LIMIT and SCRIPT_HISTORY.fullmatch(path)
                                          else LIMIT-2)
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


class ChainBurst:
    """One serial gateway loop, one transaction selector, at most one idle socket."""
    IDLE_SECONDS = 6

    def __init__(self, link):
        self.link = link
        self.enabled = chain_burst_enabled(os.environ)
        self.conn = None
        self.count = 0
        self.reads = self.reuse_attempts = 0

    def close(self):
        self.count = 0
        if self.conn is not None:
            conn, self.conn = self.conn, None
            conn.close()

    def expire_idle(self):
        if self.conn is not None and time.monotonic() >= self.deadline:
            self.close()

    def take(self, tag):
        self.reads += 1
        self.expire_idle()
        if self.conn is None or tag != self.tag:
            self.close()
        conn, self.conn = self.conn, None
        self.reuse_attempts += int(conn is not None)
        self.link.chain_reads = dict(enabled=self.enabled, eligible=self.reads,
                                     reuse_attempts=self.reuse_attempts)
        self.tag = tag
        self.count += 1
        return [conn] if conn is not None else []

    def retain(self, batch):
        if self.enabled and batch and self.count < 32:
            self.deadline = time.monotonic() + self.IDLE_SECONDS
            self.conn = batch.pop()


def relay_chain(link, query, *, burst=None):
    # Only single-ID compact transaction info, raw and status queries.
    # No script scans, conditional reads with a digest, or broadcasts.
    if burst and (burst.link is not link or len(query) != 33 or
                  query[:1] not in (b"\x01", b"\x02", b"\x08", b"\x09")):
        burst.close()
        burst = None
    batch = burst.take(query[:1]) if burst else []
    token = _chain_batch.set(batch)
    try:
        op, body = _relay_chain(link, query)
        if burst and op == RESULT and len(body) <= CHUNK and body[:2] in (HTTP_OK, b"\x01\x94"):
            burst.retain(batch)
        return op, body
    finally:
        _chain_batch.reset(token)
        if batch:
            batch.pop().close()


# Bark's Esplora wallet scan issues four independent history reads at once.
# Four binary script hashes plus both selectors fit in a single request.
SCAN = b"\x0b"
SCAN_WIDTH = 4


def scan_reply(keys):
    if len(keys) not in (32,64,96,128):
        raise ValueError("Invalid history batch")
    result = bytearray()
    for i in range(0,len(keys),32):
        path = b"/scripthash/"+keys[i:i+32].hex().encode("ascii")+b"/txs"
        body = chain_get(path)
        if len(body) > 65535:
            raise ValueError("History page exceeds relay capacity")
        result.extend(struct.pack("!H",len(body)))
        result.extend(body)
        if len(result) > RPC_LIMIT:
            if RPC_LIMIT == LIMIT:
                raise ValueError("History batch exceeds relay capacity")
            return FAILURE, b"history-size"
    raw = bytes(result)
    if len(raw) >= CHUNK:
        packed = pack_fresh_outputs(raw)
        if fragments(len(packed)) < fragments(len(raw)):
            return PACKED_RESULT, packed
    return RESULT, raw


def unpack_scan(count, op, body):
    if op == PACKED_RESULT:
        body = unpack_fresh(body,RPC_LIMIT)
    elif op != RESULT:
        raise ValueError("History lookup unavailable")
    if len(body) > RPC_LIMIT or not 1 <= count <= SCAN_WIDTH:
        raise ValueError("History lookup unavailable")
    offset, results = 0, []
    for _ in range(count):
        size = int.from_bytes(body[offset:offset+2],"big")
        offset += 2
        data = body[offset:offset+size]
        if size < 2 or len(data) != size or data[:2] not in (HTTP_OK, b"\x01\x94"):
            raise ValueError("Invalid history response")
        results.append(data)
        offset += size
    if offset != len(body):
        raise ValueError("Trailing history response")
    return results


class ScanReads:
    """Coalesce only simultaneous first pages on the same live TLS session."""
    def __init__(self):
        self.lock = threading.Lock()
        self.waiting = {}

    def read(self, link, key):
        result = Future()
        with self.lock:
            leader = link not in self.waiting
            if leader:
                self.waiting[link] = (threading.Event(), [])
            ready, group = self.waiting[link]
            group.append((key,result))
            if len(group) == SCAN_WIDTH:
                del self.waiting[link]
                ready.set()
        if leader:
            ready.wait(.075)
            with self.lock:
                if not ready.is_set():
                    del self.waiting[link]
            try:
                request = b"\x00"+SCAN+b"".join(bytes.fromhex(k.decode("ascii")) for k,_ in group)
                def fetch_scan(request):
                    return link.call(request,timeout=1800) if RPC_LIMIT>LIMIT else link.call(request)
                op,body = fetch_scan(request)
                if (op,body)==(FAILURE,b"history-size") and len(group)>1 and RPC_LIMIT>LIMIT:
                    replies = [unpack_scan(1,*fetch_scan(b"\x00"+SCAN+bytes.fromhex(k.decode("ascii"))))[0]
                               for k,_ in group]
                else:
                    replies = unpack_scan(len(group),op,body)
            except Exception as exc:
                for _,future in group:
                    future.set_exception(exc)
            else:
                for (_,future),reply in zip(group,replies):
                    future.set_result(reply)
        return result.result()


# Recent blocks change as a sliding window. The same bounded codec used for
# round status can encode a new window without retaining any script history.
BLOCKS = b"/blocks"
BLOCKS_DELTA = b"\x0d"


def conditional_blocks(link):
    return getattr(link, "protocol", None) == 3 and onchain_enabled()


def remember_blocks(link, raw):
    # Exactly one HTTP response per session. Never reuse it without a live read.
    link.last_blocks = ((time.monotonic()+900, raw)
                        if raw.startswith(HTTP_OK) and CHUNK <= len(raw) <= LIMIT else None)


# U advances one block, R replaces the tip, L drops it and appends an
# older block. One hash is already in the adjacent row for each operation.
BLOCK_ROW = struct.Struct("!32s6I32s3I")
BLOCK_NUMBERS = ("height","version","timestamp","tx_count","size","weight",
                 "mediantime","nonce","bits")


def block_rows(raw):
    if len(raw) > LIMIT or not raw.startswith(HTTP_OK+b"[{"):
        raise ValueError("Unexpected block list")
    try:
        rows = json.loads(raw[2:])
    except RecursionError:
        raise ValueError("Nested block list") from None
    if (not isinstance(rows,list) or len(rows)!=10 or
            any(not isinstance(row,dict) or any(type(v) not in (int,float,str)
                for v in row.values()) for row in rows)):
        raise ValueError("Unexpected block rows")
    return rows


def restore_block_row(source, wire):
    if len(wire) != 33+BLOCK_ROW.size or wire[:1] not in (b"U",b"R",b"L"):
        raise ValueError("Invalid block update")
    mode = wire[:1]
    rows = block_rows(source)
    row = rows[-1 if mode==b"L" else 0].copy()
    edge,*numbers = BLOCK_ROW.unpack(wire[33:])
    row["merkle_root"] = numbers.pop(6).hex()
    row.update(zip(BLOCK_NUMBERS,numbers))
    if mode==b"L":
        row["id"] = row.get("previousblockhash")
        row["previousblockhash"] = edge.hex()
        rows = rows[1:]+[row]
    else:
        if mode==b"U":
            row["previousblockhash"] = row.get("id")
        row["id"] = edge.hex()
        rows = [row]+(rows[:-1] if mode==b"U" else rows[1:])
    raw = HTTP_OK+json.dumps(rows,separators=(",",":"),allow_nan=False).encode("ascii")
    if len(raw)>LIMIT or hashlib.sha256(raw).digest()!=wire[1:33]:
        raise ValueError("Block update does not match digest")
    return raw


def pack_block_row(source, response):
    # Real APIs can change field order, formatting or difficulty. Round-trip
    # before selecting the codec. Any difference keeps the normal encoding.
    try:
        before, after = block_rows(source), block_rows(response)
        if after[1:]==before[:-1]:
            mode = b"U"
        elif after[1:]==before[1:]:
            mode = b"R"
        elif after[:-1]==before[1:]:
            mode = b"L"
        else:
            return None
        row = after[-1 if mode==b"L" else 0]
        edge = bytes.fromhex(row["previousblockhash" if mode==b"L" else "id"])
        nums = [row[k] for k in BLOCK_NUMBERS]
        nums.insert(6,bytes.fromhex(row["merkle_root"]))
        wire = mode+hashlib.sha256(response).digest()+BLOCK_ROW.pack(edge,*nums)
        if restore_block_row(source,wire)==response:
            return wire
    except (KeyError,TypeError,ValueError,struct.error):
        return None


def read_blocks(link):
    previous = getattr(link, "last_blocks", None)
    retry_at, delay = getattr(link, "blocks_retry", (0, 60))
    fallback = False
    if isinstance(previous, tuple) and retry_at <= time.monotonic() < previous[0]:
        source = previous[1]
        op, body = link.call(b"\x00"+BLOCKS_DELTA+status_digest(source))
        if (op, body) != (FAILURE, bytes([grpc.StatusCode.UNAVAILABLE.value[0]])):
            if op==PACKED_RESULT and body[:1]!=b"D":
                result = restore_block_row(source,body)
            else:
                result = restore_status(op, body[1:] if op==PACKED_RESULT else body, source)
            if not result.startswith((HTTP_OK, b"\x01\x94")):
                raise ValueError("Invalid recent blocks response")
            # This session supports the selector. Future outages need no backoff.
            link.blocks_retry = (0, 0)
            remember_blocks(link, result)
            return result
        # Old gateways and upstream outages both return UNAVAILABLE.
        # Retry this read once. A failed retry proves nothing about support.
        fallback = True
        link.last_blocks = None
    result = unpack_chain(BLOCKS, *link.call(b"\x00"+BLOCKS))
    if fallback and delay and result.startswith(HTTP_OK):
        # Only reconsider on a requested read. Never send background probes.
        link.blocks_retry = (time.monotonic()+delay, min(3600, delay*2))
    remember_blocks(link, result)
    return result


def _relay_chain(link, query):
    if query.startswith(BLOCKS_DELTA):
        if len(query) != 33 or not conditional_blocks(link):
            raise ValueError("Invalid recent blocks query")
        response = chain_get(BLOCKS)
        prior = getattr(link, "last_blocks", None)
        remember_blocks(link, response)
        if not response.startswith(HTTP_OK):
            return RESULT, response
        prior = prior if isinstance(prior, tuple) else None
        op, body = status_reply(response, query[1:], prior)
        if op==PACKED_RESULT:
            body = b"D"+body
        if (prior and time.monotonic()<prior[0] and fragments(len(body))>1
                and status_digest(prior[1])==query[1:]):
            row = pack_block_row(prior[1],response)
            if row and fragments(len(row))<fragments(len(body)):
                return PACKED_RESULT,row
        return op,body
    if query.startswith(SCAN):
        return scan_reply(query[1:])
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
    if path == BLOCKS and conditional_blocks(link):
        remember_blocks(link, response)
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
    return (path in (b"/fee-estimates",b"/blocks") or path.startswith(b"/scripthash/")
            or path.endswith(b"/status") or b"/outspend/" in path
            or TX_INFO.fullmatch(path) is not None)


def pack_chain(path, response, previous=None):
    """Only pack successful public reads. Leave raw transactions and errors alone."""
    if not CHAIN.fullmatch(path):
        raise ValueError("Invalid chain reply")
    large_page = RPC_LIMIT > LIMIT and SCRIPT_PAGE.fullmatch(path)
    if len(response) > LIMIT:
        if not (TX_INFO.fullmatch(path) or large_page) or not response.startswith(HTTP_OK):
            raise ValueError("Invalid chain reply")
        if len(response) > (RPC_LIMIT if large_page else TX_JSON_LIMIT+2):
            if large_page:
                raise ValueError("History page exceeds relay capacity")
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
            packed = pack_fresh_outputs(body) if large_page else pack_fresh(body)
            if fragments(len(packed)) < fragments(len(response)):
                return PACKED_RESULT, packed
    return RESULT, response


def unpack_chain(path, op, response, previous=None, *, link=None):
    large_page = RPC_LIMIT > LIMIT and SCRIPT_PAGE.fullmatch(path)
    if len(response) > (RPC_LIMIT if large_page else LIMIT) or not CHAIN.fullmatch(path):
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
            response = HTTP_OK + unpack_fresh(response, RPC_LIMIT-2 if large_page else LIMIT-2)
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
    watch = getattr(link, "subscription", None)
    if not isinstance(watch, mailwatch.Subscription):
        watch = mailwatch.Subscription(link)
    try:
        serve_gateway(link, watch)
    finally:
        watch.cancel()


def serve_gateway(link, watch):
    waits = link.ln_waits = lnwatch.Waits(link)
    recent = RecentRegistrations()
    last_status = None
    host = checked_host("ark")
    with grpc.secure_channel(host+":443", grpc.ssl_channel_credentials(),
                             options=OPTIONS) as channel, ExitStack() as cleanup:
        cleanup.callback(waits.cancel)
        chain = ChainBurst(link)
        cleanup.callback(chain.close)
        inbox = channel
        if isolate():
            # A different loopback listener, same upstream Ark TLS identity.
            inbox = cleanup.enter_context(grpc.secure_channel(
                f"{host}:{MAILBOX_PORT}", grpc.ssl_channel_credentials(),
                options=OPTIONS + (("grpc.default_authority", host),
                                   ("grpc.use_local_subchannel_pool", 1))))
        while not link.stopped.is_set():
            try:
                ident, data = link.calls.get(timeout=1)
            except queue.Empty:
                chain.expire_idle()
                continue
            if not data.startswith(b"\x00"):
                chain.close()
            with radio_encoding(link):
                name = "ChainRead"
                op = RESULT
                try:
                    if link.protocol == 3 and data == mailwatch.STOP:
                        name = "StopMailboxWatch"
                        watch.cancel()
                        response = b""
                    elif data.startswith(BROADCAST):
                        name = "BitcoinBroadcast"
                        if link.protocol!=3 or not onchain_enabled():
                            raise ValueError("Broadcast disabled")
                        response = broadcast(data[2:])
                    elif data.startswith(b"\x00"):
                        if data[1:] == BLOCKS or data[1:2] == BLOCKS_DELTA:
                            name = "RecentBlocks"
                        op, response = relay_chain(link, data[1:], burst=chain)
                    elif data.startswith(PROOF_OFFER):
                        name = "ProofInventory"
                        response = recent.accept(link, data[1:])
                    else:
                        # 0x8f is otherwise invalid (packed Lightning). The
                        # payload remains plain. No watch unless A opts in.
                        ln_wait = link.protocol==3 and data.startswith(b"\x8f")
                        if ln_wait:
                            data = bytes([LIGHTNING_CODE])+data[1:]
                        watch_id = None
                        if link.protocol == 3 and data.startswith(mailwatch.WATCH_READ):
                            watch_id = int.from_bytes(data[1:5],"big")
                            if not watch_id or len(data) <= 5:
                                raise ValueError("Invalid mailbox watch")
                            data = data[5:]
                        sources = None
                        if link.protocol == 3 and getattr(link, "mailbox_delta", False) is True:
                            data, sources = open_mailbox_request(data, recent)
                        method, payload, metadata, digest = decode_call(data, recent, protocol=link.protocol)
                        if watch_id is not None:
                            if method != READ:
                                raise ValueError("Watch requires a mailbox read")
                            watch.cancel()
                        name = method.split("/")[-1]
                        response = watch.consume(payload, metadata) if method == READ else None
                        if link.stopped.is_set():
                            return  # A cancelled prefetch must not trigger another upstream read.
                        if response is None:
                            upstream = inbox if method == READ else channel
                            response = upstream.unary_unary(method)(payload, metadata=metadata, timeout=30)
                        if ln_wait:
                            try:
                                waits.start(channel,method,payload,metadata,response)
                            except Exception:
                                print("Lightning watch unavailable")
                        if watch_id and not response:
                            try:
                                watch.start(inbox, watch_id, payload, metadata)
                            except Exception:
                                print("Mailbox watch unavailable")
                        if method == ROUND_STATUS:
                            full = response
                            op, response = status_reply(full, digest, last_status, protocol=link.protocol)
                            last_status = time.monotonic()+900, full
                        else:
                            op, response = encode_reply(method, response, recent, protocol=link.protocol,
                                                        mailbox_sources=sources,
                                                        compact=getattr(link, "mailbox_compact", False) is True)
                            if method in REGISTRATIONS:
                                recent.initialize(link)
                                recent.remember(payload)
                except TransactionTooLarge:
                    op, response = FAILURE, TX_SIZE_ERROR
                except RequestTooLarge:
                    op, response = FAILURE, bytes([grpc.StatusCode.RESOURCE_EXHAUSTED.value[0]])
                except grpc.RpcError as err:
                    if name in ("GetOffboardFeeRate", "PrepareOffboard", "FinishOffboard"):
                        # Only fixed labels. Upstream details may include wallet data.
                        detail = (err.details() or "").lower()
                        category = next((word for word in ("fee rate", "dust", "liquidity",
                            "amount", "disabled", "timeout", "confirmation", "expired",
                            "insufficient", "attestation") if word in detail), "other")
                        print("Offboard RPC", name, err.code().name, category)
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
            return active.result(timeout=1810 if RPC_LIMIT > LIMIT else 490)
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
        if (method not in METHOD_CODE and not (method in LIGHTNING and lightning_enabled())
                and not (method in OFFBOARD and onchain_enabled())):
            return None

        def exchange(payload, metadata):
            name = method.split("/")[-1]
            # Serialize cache selection through reply processing. A queued RPC
            # must not choose a dictionary that a preceding reply can evict.
            with self.exchange, radio_encoding(self.link):
                if method in (*REGISTRATIONS, READ, *FRESH_REQUESTS):
                    self.recent.offer(self.link)
                request = encode(method, payload, metadata, self.recent,
                                 protocol=self.link.protocol, compact=True)
                if lnwatch.requested(method):
                    request = b"\x8f"+request[1:]
                raw_size = len(payload)+META.size+len(metadata["x-user-agent"])
                if len(request) > RPC_LIMIT:
                    return grpc.StatusCode.RESOURCE_EXHAUSTED
                # Avoid spending airtime on repeated daemon version and info checks.
                if method in (ARK+"Handshake", ARK+"GetArkInfo"):
                    cached = self.cache.get(method)
                    if cached and cached[0] == request and cached[1] > time.monotonic():
                        return cached[2]
                prior = sources = opening = None
                if (method == READ and self.link.protocol == 3
                        and getattr(self.link, "mailbox_delta", False) is True):
                    request, sources = conditional_mailbox(request, self.recent)
                if method == READ and self.link.protocol == 3:
                    watch = getattr(self.link, "mailwatch", None)
                    if isinstance(watch, mailwatch.Receiver):
                        wrapped = watch.wrap(request, RPC_LIMIT)
                        if wrapped != request:
                            opening = int.from_bytes(wrapped[1:5], "big")
                            request = wrapped
                if method == ROUND_STATUS:
                    cached = self.last_status
                    if cached and cached[0] > time.monotonic():
                        request, prior = conditional_status(request, cached[1])
                print("Ark client", name, "raw", raw_size, "wire", len(request))
                stage = {POST: "deliver", MAIL+"ReadMailbox": "mailbox",
                         ARK+"RequestArkoorCosign": "cosign"}.get(method, "ark")
                if method in ROUND_METHODS:
                    stage = "renew"
                if method in LIGHTNING:
                    stage = "lightning"
                extra = {"timeout": 1800} if max(request_limit(method),reply_limit(method)) > LIMIT else {}
                try:
                    op, result = self.link.call(request, stage="register" if method in REGISTRATIONS else stage, **extra)
                    if op == FAILURE:
                        return STATUS.get(result[0], grpc.StatusCode.UNKNOWN) if result else grpc.StatusCode.UNKNOWN
                    wire_size = len(result)
                    if method == ROUND_STATUS:
                        result = restore_status(op, result, prior, protocol=self.link.protocol)
                        self.last_status = (time.monotonic()+900, result)
                    else:
                        wire = result
                        result = decode_reply(method, op, result, self.recent, protocol=self.link.protocol,
                                              mailbox_sources=sources,
                                              compact=getattr(self.link, "mailbox_compact", False) is True)
                        if method == READ and result and isinstance(getattr(self.link, "mailbox_compression", None), dict):
                            codec = mailbox_codec(op, wire, sources)
                            counts = self.link.mailbox_compression["methods"].copy()
                            counts[codec] = counts.get(codec, 0)+1
                            self.link.mailbox_compression = dict(methods=counts, last=codec,
                                                                 raw_bytes=len(result), encoded_bytes=wire_size)
                    if opening and result:
                        # B subscribes only after an empty opening read.
                        watch.notice(opening, mailwatch.END)
                    if method in REGISTRATIONS:
                        self.recent.remember(payload)
                except (TimeoutError, ValueError):
                    # A late or undecodable success may have advanced the peer's
                    # slots. Retire this session before releasing the exchange
                    # lock. Never replay the RPC here.
                    if method == READ or method in REGISTRATIONS:
                        self.link.close()
                    raise
                if method in (ARK+"Handshake", ARK+"GetArkInfo"):
                    self.cache[method] = (request, time.monotonic()+3600, result)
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


def check_transaction(raw):
    # Bark produces binary Bitcoin transactions. Esplora performs consensus
    # validation. Bound this single-purpose transport before sending anything.
    if (not 60 <= len(raw) <= LIMIT-2 or
            int.from_bytes(raw[:4],"little") not in (1,2,3)):
        raise ValueError("Invalid transaction envelope")


def broadcast(raw):
    if not onchain_enabled():
        raise ValueError("Broadcast disabled")
    check_transaction(raw)
    conn = http.client.HTTPSConnection(checked_host("chain"),timeout=30)
    try:
        conn.request("POST","/tx",raw.hex().encode("ascii"),{"Content-Type":"text/plain"})
        res = conn.getresponse()
        data = res.read(66)
        if res.status!=200 or not re.fullmatch(rb"[0-9a-f]{64}\n?",data):
            raise ValueError("Check broadcast status")
        return bytes.fromhex(data.decode("ascii"))
    finally:
        conn.close()


class LocalChain(BaseHTTPRequestHandler):
    def do_POST(self):
        if not onchain_enabled() or self.path!="/tx":
            return self.send_error(404)
        try:
            headers = self.headers.get_all("Content-Length",[])
            if (len(headers)!=1 or self.headers.get("Transfer-Encoding") is not None
                    or not re.fullmatch("[0-9]{1,5}",headers[0])):
                raise ValueError()
            size = int(headers[0])
            if size%2 or not 120<=size<=2*(LIMIT-2):
                raise ValueError()
            self.connection.settimeout(10)
            data = self.rfile.read(size)
            if len(data)!=size or not re.fullmatch(rb"[0-9a-fA-F]+",data):
                raise ValueError()
            raw = bytes.fromhex(data.decode("ascii"))
            check_transaction(raw)
        except (OSError,ValueError):
            return self.send_error(400)
        link = self.server.link
        if isinstance(link,ReconnectingLink):
            link = link.current
        try:
            if link.protocol!=3:
                raise ValueError()
            op,reply = link.call(BROADCAST+raw,stage="broadcast")
            if op!=RESULT or len(reply)!=32:
                raise ValueError()
            self.send_response(200)
            self.send_header("Content-Length","64")
            self.end_headers()
            self.wfile.write(reply.hex().encode("ascii"))
        except (ValueError,OSError):
            self.send_error(503,"Check broadcast status")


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
            script = SCRIPT_HISTORY.fullmatch(path)
            result = (self.server.scan_reads.read(link,script[1]) if script
                      else self.server.tip_reads.read(link,path))
            if path == BLOCKS and conditional_blocks(link):
                result = read_blocks(link)
            if result is None:
                query, previous = chain_query(link, path, bundle=True)
                reply = link.call(query,timeout=1800) if RPC_LIMIT>LIMIT and SCRIPT_PAGE.fullmatch(path) else link.call(query)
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
    chain.scan_reads = ScanReads()
    chain.link = link
    rpc.start()
    threading.Thread(target=chain.serve_forever, daemon=True).start()
    return rpc, chain
