"""Offline size report. Use deterministic fixtures and count one unpadded TLS record."""
import json
from random import Random
from unittest.mock import Mock, patch
import arkrelay as rpc
import protocol
from test_packing import PackingTests, funding_fixture, header_fixture, blocks_fixture


def examples():
    meta = {"x-user-agent":"barkd/0.9.3", "pver":"6"}
    ident, expiry = "a"*32, 1800000000
    address = protocol.frame("R", ident, 75, expiry, "tark1"+"q"*126)
    chat = protocol.chat_frame(ident, expiry, "雪"*36)
    notice = protocol.frame("S",ident,75,expiry)
    for name, text in (("Address request", address), ("UTF-8 chat", chat), ("Payment notice", notice)):
        packed = protocol.pack_message(text)
        assert protocol.unpack_message(packed) == text
        yield name, len(text), len(packed)

    plain = rpc.encode(rpc.READ, bytes(range(152)), meta)
    packed = rpc.compact_rpc(plain)
    assert rpc.decode(packed) == rpc.decode(plain)
    yield "Mailbox read", len(plain), len(packed)
    plain = rpc.encode(rpc.ARK+"RequestArkoorCosign",bytes(151),meta)
    packed = rpc.compact_rpc(plain)
    assert rpc.decode(packed) == rpc.decode(plain)
    yield "Cosign request at packet boundary",len(plain),len(packed)

    recent = rpc.RecentRegistrations()
    method = rpc.REGISTRATIONS[0]
    data = Random(3).randbytes(2500)
    reply, output = PackingTests.mailbox(data+data[:512])
    operation, packed = rpc.encode_reply(rpc.READ, reply, recent)
    assert rpc.decode_reply(rpc.READ, operation, packed, recent) == reply
    yield "Mailbox reply", len(reply), len(packed)
    packed = rpc.compact_rpc(rpc.encode(method, output, meta, recent))
    assert rpc.decode(packed, recent)[1] == output
    yield "Exact output registration", len(rpc.encode(method, output, meta)), len(packed)

    prefix = bytes(range(256))*10
    recent.remember(prefix+b"a"*400+prefix+b"b"*400)
    delivery = b"m"*40+prefix+b"a"*400
    packed = rpc.compact_rpc(rpc.encode(rpc.POST, delivery, meta, recent))
    assert rpc.decode(packed, recent)[1] == delivery
    yield "Mailbox delivery", len(rpc.encode(rpc.POST, delivery, meta)), len(packed)

    recent = rpc.RecentRegistrations()
    previous, new = PackingTests.related_outputs()
    output_reply = previous+new
    lookup = rpc.ARK+"GetVtxosByIds"
    op, body = rpc.encode_reply(lookup,output_reply,recent,protocol=3)
    assert rpc.decode_reply(lookup,op,body,recent,protocol=3)==output_reply
    yield "Two outputs with shared history",len(output_reply),len(body)
    recent.remember(previous)
    packed = rpc.compact_rpc(rpc.encode(method, new, meta, recent))
    assert rpc.decode(packed, recent)[1] == new
    yield "Related registration", len(rpc.encode(method, new, meta)), len(packed)

    from vtxocache import Mailbox, Outputs
    incoming = rpc.RecentRegistrations()
    items = [Random(i).randbytes(1304) for i in (31,32)]
    batch = Mailbox()
    for i, item in enumerate(items):
        batch.messages.add(checkpoint=i+1).arkoor.vtxos.append(item)
    assert incoming.incoming.remember(batch.SerializeToString())
    reorder = Outputs(vtxos=items[::-1]).SerializeToString()
    packed = rpc.compact_rpc(rpc.encode(method,reorder,meta,incoming))
    assert rpc.decode(packed,incoming)[1] == reorder
    yield "Reordered payment outputs", len(rpc.encode(method,reorder,meta)), len(packed)
    change = Random(33).randbytes(640)
    incoming.remember(Outputs(vtxos=[change]).SerializeToString())
    mixed = Outputs(vtxos=[items[0],change]).SerializeToString()
    legacy = rpc.compact_rpc(rpc.encode(method,mixed,meta,incoming))
    packed = rpc.compact_rpc(rpc.encode(method,mixed,meta,incoming,protocol=3))
    assert rpc.decode(packed,incoming,protocol=3)[1] == mixed
    yield "Mailbox output with registered change", len(legacy), len(packed)

    before, after = PackingTests.boundary_outputs()
    history = rpc.RecentRegistrations()
    history.remember(before)
    packed = rpc.compact_rpc(rpc.encode(method,after,meta,history))
    assert rpc.decode(packed,history)[1]==after
    yield "Raw registration delta", len(history.delta(after))+14, len(packed)

    cold = bytes(range(256))*12
    op, packed = rpc.status_reply(cold,None,None)
    assert rpc.restore_status(op,packed,None)==cold
    yield "First round status with repeating bytes",len(cold),len(packed)
    stale = b"y"*3072
    digest = rpc.status_digest(stale)
    _, legacy = rpc.status_reply(cold,digest,None,protocol=2)
    op, packed = rpc.status_reply(cold,digest,None,protocol=3)
    assert rpc.restore_status(op,packed,stale,protocol=3)==cold
    yield "Round status after gateway cache miss",len(legacy),len(packed)
    previous = Random(14).randbytes(3036)
    changed = previous[:-1]+bytes([previous[-1]^1])
    op, packed = rpc.status_reply(changed,rpc.status_digest(previous),(float("inf"),previous))
    assert rpc.restore_status(op,packed,previous)==changed
    yield "Changed round status", len(changed), len(packed)

    path, body = header_fixture()
    for name, query in (("Block header query", path), ("Raw transaction query", b"/tx/"+b"ab"*32+b"/raw")):
        wire, _ = rpc.chain_query(None, query)
        assert rpc.expand_path(wire[1:]) == query
        yield name, 1+len(query), len(wire)
    raw = rpc.HTTP_OK + body
    op, packed = rpc.pack_chain(path, raw)
    assert rpc.unpack_chain(path, op, packed) == raw
    yield "Bitcoin block header", len(raw), len(packed)

    path = b"/fee-estimates"
    rates = {str(n): round(1 + 25/n, 3) for n in [*range(1,26), 144,504,1008]}
    raw = rpc.HTTP_OK + json.dumps(rates, separators=(",",":")).encode()
    op, packed = rpc.pack_chain(path, raw)
    assert rpc.unpack_chain(path, op, packed) == raw
    yield "Fee estimates", len(raw), len(packed)

    path, first = funding_fixture()
    initial = rpc.HTTP_OK+first
    confirmed = rpc.HTTP_OK+funding_fixture(True)[1]
    for name, body, prior in (("Round funding lookup", initial, None),
                              ("Confirmation arrived", confirmed, initial),
                              ("Same confirmation", confirmed, confirmed)):
        op, packed = rpc.pack_chain(path, body, prior)
        assert rpc.unpack_chain(path, op, packed, prior) == body
        yield name, len(body), len(packed)
    block = bytes.fromhex(json.loads(confirmed[2:])["status"]["block_hash"])
    for name, prior in (("Bundled confirmation", initial), ("Bundled unchanged", confirmed)):
        plain = rpc.pack_chain(path, confirmed, prior)
        wire = rpc.bundle_confirmation(plain, confirmed, prior, 101, block)
        assert rpc.unpack_chain(path, *wire, prior) == confirmed
        yield name, len(confirmed), len(wire[1])


def blocks_sweep():
    from types import SimpleNamespace
    a,b = SimpleNamespace(protocol=3), SimpleNamespace(protocol=3)
    lengths = []
    def send(query):
        op, wire = rpc.relay_chain(b, query[1:])
        lengths[:] = [len(query),len(wire)]
        return op, wire
    a.call = send
    print("Recent blocks | request + reply bytes before / after | minimum data fragments")
    with patch.object(rpc,"onchain_enabled",return_value=True), patch.object(rpc,"chain_get") as get:
        for label,height,fork in (("cold",200,0),("repeat",200,0),("one new block",201,0),
                                  ("replace tip",201,123),("roll back",200,0),("ten new blocks",210,0)):
            get.return_value = rpc.HTTP_OK+blocks_fixture(height,fork)
            base = [8,len(rpc.pack_chain(rpc.BLOCKS,get.return_value)[1])]
            assert rpc.read_blocks(a)==get.return_value
            print(label, f"{sum(base)} / {sum(lengths)}",
                  " → ".join(str(sum(map(rpc.fragments,pair))) for pair in (base,lengths)),sep=" | ")
        assert get.call_count == 6


def tip_exchange():
    height, block = b"123456", b"ab"*32
    path = rpc.BLOCK_AT+height
    replies = {rpc.TIP_HEIGHT:rpc.HTTP_OK+height,path:rpc.HTTP_OK+block}
    link, reads = Mock(), rpc.TipReads()
    wires = []
    def send(request):
        op, result = rpc.relay_chain(None, request[1:])
        wires.extend((len(request),len(result)))
        return op, result
    link.call.side_effect = send
    with patch.object(rpc,"chain_get",side_effect=replies.__getitem__) as upstream:
        for _ in range(2):
            wires.clear()
            for query in replies:
                result = reads.read(link,query)
                if result is None:
                    result = rpc.unpack_chain(query,*send(rpc.chain_query(link,query)[0]))
                assert result == replies[query]
        assert upstream.call_count == 4
    return [n for q in replies for n in (len(q)+1,len(replies[q]))], wires


def output_samples():
    """Synthetic output lists with shared prefixes, middles or multiple outputs."""
    from vtxocache import Outputs
    rng = Random(775)
    def wrap(*items):
        return Outputs(vtxos=items).SerializeToString()
    source, tail = rng.randbytes(2600), rng.randbytes(960)
    for end in range(1,961):
        yield wrap(source), wrap(source+tail[:end])
    for end in range(1,481):
        shared = rng.randbytes(2100+end)
        previous = wrap(rng.randbytes(90)+shared+rng.randbytes(220))
        yield previous, wrap(rng.randbytes(120)+shared+rng.randbytes(end))
        yield None, wrap(shared+rng.randbytes(end),shared)


def output_sweep(*, split=False):
    """Isolate each DEFLATE improvement using the full encoder and decoder."""
    import zlib
    from contextlib import redirect_stdout
    from io import StringIO
    from vtxocache import Mailbox

    def baseline(data, overhead, source=None):
        options = {} if source is None else {"zdict": source}
        encoder = zlib.compressobj(level=9, **options)
        return encoder.compress(data)+encoder.flush()

    def unsplit(data, packed, *args, **kwargs):
        return packed

    meta = {"x-user-agent":"barkd/0.9.3", "pver":"6"}
    method = rpc.REGISTRATIONS[0]
    query = rpc.encode(rpc.READ, bytes(128), meta, protocol=3, compact=True)

    def sizes(previous, payload):
        a, b = rpc.RecentRegistrations(), rpc.RecentRegistrations()
        if previous:
            a.remember(previous)
            b.remember(previous)
        data = rpc.encode(method, payload, meta, a, protocol=3, compact=True)
        assert rpc.decode(data,b,protocol=3)[:2] == (method,payload)
        lengths = [len(data)]
        box = Mailbox()
        box.messages.add(checkpoint=42).arkoor.ParseFromString(payload)
        mail = box.SerializeToString()
        if split:
            # Neither station has a registration dictionary for this read.
            op, body = rpc.encode_reply(rpc.READ,mail,rpc.RecentRegistrations(),protocol=3)
            assert rpc.decode_reply(rpc.READ,op,body,rpc.RecentRegistrations(),protocol=3) == mail
            lengths.append(len(body))
        if previous:
            request, local = rpc.conditional_mailbox(query,a)
            original, remote = rpc.open_mailbox_request(request,b)
            assert original == query and local and remote
            op, body = rpc.encode_reply(rpc.READ,mail,b,protocol=3,mailbox_sources=remote)
            assert rpc.decode_reply(rpc.READ,op,body,a,protocol=3,mailbox_sources=local) == mail
            lengths.append(len(body))
        return lengths

    labels = ["Registration", "Mailbox with history"]
    if split:
        labels.insert(1, "Mailbox without history")
    print("Frame bytes | Message | Cases | Fewer fragments | More fragments | Net fragments saved | Net bytes saved")
    messages = fragments = saved = saved_bytes = 0
    for width in (200,208):
        totals = [[0]*5 for _ in labels]
        with patch.object(rpc,"CHUNK",width-16), redirect_stdout(StringIO()):
            for previous,payload in output_samples():
                with patch.object(rpc,"split_blocks",unsplit):
                    if not split:
                        with patch.object(rpc,"pack_outputs",baseline):
                            ordinary = sizes(previous,payload)
                    unsplit_sizes = sizes(previous,payload)
                if split:
                    ordinary, candidate = unsplit_sizes, sizes(previous,payload)
                else:
                    candidate = unsplit_sizes
                for row, before, after in zip(totals[:len(ordinary)], ordinary, candidate, strict=True):
                    gain = rpc.fragments(before)-rpc.fragments(after)
                    messages += 1
                    fragments += rpc.fragments(before)
                    saved += gain
                    saved_bytes += before-after
                    if split:
                        assert after <= before
                    row[0] += 1
                    row[1] += gain > 0
                    row[2] += gain < 0
                    row[3] += gain
                    row[4] += before-after
        for label, row in zip(labels, totals):
            print(width, label, *row, sep=" | ")
            assert row[2] == 0
    print(f"{messages:,} messages, {fragments:,} → {fragments-saved:,} data fragments "
          f"({saved/fragments:.2%} fewer), {saved_bytes:,} payload bytes saved")


def mailbox_sweep():
    """Compare the two negotiated mailbox formats with the same history."""
    from contextlib import redirect_stdout
    from io import StringIO
    print("Messages | Raw bytes | Previous bytes | Compact bytes | 208 B data fragments")
    with patch.object(rpc,"CHUNK",192):
        for count in range(1,5):
            history, raw = PackingTests.mailbox_batch(count)
            a, b = rpc.RecentRegistrations(), rpc.RecentRegistrations()
            for payload in history:
                a.remember(payload)
                b.remember(payload)
            sizes = []
            with redirect_stdout(StringIO()):
                for compact in (False,True):
                    op, body = rpc.encode_reply(rpc.READ,raw,b,protocol=3,
                        mailbox_sources=b.mailbox_sources(),compact=compact)
                    decoded = rpc.decode_reply(rpc.READ,op,body,a,protocol=3,
                        mailbox_sources=a.mailbox_sources(),compact=compact)
                    assert decoded == raw
                    sizes.append(len(body))
            assert sizes[1] <= sizes[0]
            print(count,len(raw),*sizes," → ".join(str(rpc.fragments(n)) for n in sizes),sep=" | ")


def dictionary_sweep():
    """Compare raw LZMA2 on synthetic large proofs and a long-distance repeat."""
    import lzma
    noise = Random(712).randbytes(140000)
    print("Fixture | 128 / 256 / 512 KiB dictionary: bytes (219-byte slim fragments)")
    for label, raw in (("registration", (noise[:34684]*4)[:106054]),
                       ("mailbox", (noise[:39525]*4)[:138356]),
                       ("distant repeat control", noise[:80000]+bytes(53000)+noise[:5356])):
        row = []
        for kib in (128, 256, 512):
            filters = [dict(rpc.LONG_FILTER[0], dict_size=kib*1024)]
            body = lzma.compress(raw, format=lzma.FORMAT_RAW, filters=filters)
            assert lzma.decompress(body, format=lzma.FORMAT_RAW, filters=filters) == raw
            size = len(body)+33
            row.append(f"{size} ({(size+31+210)//211})")
        print(label, *row, sep=" | ")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--blocks-sweep"]:
        blocks_sweep()
        raise SystemExit
    if sys.argv[1:] == ["--dictionary-sweep"]:
        dictionary_sweep()
        raise SystemExit
    if sys.argv[1:] == ["--mailbox-sweep"]:
        mailbox_sweep()
        raise SystemExit
    if sys.argv[1:] in (["--output-sweep"], ["--split-sweep"]):
        output_sweep(split=sys.argv[1]=="--split-sweep")
        raise SystemExit
    print("Message | Before (B) | After (B) | Minimum data fragments")
    original, packed = tip_exchange()
    print(f"Learned height and block ID | {sum(original)} | {sum(packed)} | "
          f"{sum(map(rpc.fragments,original))} → {sum(map(rpc.fragments,packed))}")
    for name, before, after in examples():
        print(f"{name} | {before} | {after} | {rpc.fragments(before)} → {rpc.fragments(after)}")
        original.append(before)
        packed.append(after)
    print(f"All synthetic examples | {sum(original)} | {sum(packed)} | "
          f"{sum(map(rpc.fragments,original))} → {sum(map(rpc.fragments,packed))}")
