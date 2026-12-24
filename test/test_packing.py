"""Synthetic registration sizes. No lab data, stored secrets or real transactions."""
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from random import Random
from threading import Event
import unittest
import json
from unittest.mock import Mock, patch
import zlib


def header_fixture():
    from hashlib import sha256
    header = bytes(range(80))
    ident = sha256(sha256(header).digest()).digest()[::-1].hex().encode()
    return b"/block/" + ident + b"/header", header.hex().encode()


def blocks_fixture(height, fork=0):
    """Ten synthetic Esplora blocks. Preserve overlapping fields and links."""
    def block_id(n):
        return "0000"+Random(n).randbytes(30).hex()
    blocks = []
    for n in range(height, height-10, -1):
        rng = Random(n+fork if n == height else n)
        blocks.append(dict(id=block_id(n+fork if n == height else n), height=n,
                           version=536870912, timestamp=1700000000+600*n, tx_count=rng.randrange(1,100),
                           size=rng.randrange(800,50000), weight=rng.randrange(4000,150000),
                           merkle_root=rng.randbytes(32).hex(), previousblockhash=block_id(n-1),
                           mediantime=1699997000+600*n, nonce=rng.randrange(2**32), bits=486604799,
                           difficulty=1.25))
    return json.dumps(blocks,separators=(",",":")).encode()


def funding_fixture(confirmed=False):
    """Synthetic Esplora JSON with independent identifiers and repeated field names."""
    random = Random(45)
    txid = random.randbytes(32).hex()
    outputs = [dict(scriptpubkey="5120"+random.randbytes(32).hex(), scriptpubkey_type="v1_p2tr",
                    value=1000+n) for n in range(12)]
    status = {"confirmed":confirmed}
    if confirmed:
        status.update(block_height=100, block_hash=random.randbytes(32).hex(), block_time=1800000000)
    tx = dict(txid=txid, version=2, locktime=0, vin=[], vout=outputs, size=600, weight=2400,
              fee=120, status=status)
    return ("/tx/"+txid).encode(), json.dumps(tx, separators=(",",":")).encode()


def sample(shared):
    random = Random(1)
    history = random.randbytes(shared)
    return history + random.randbytes(2816-shared) + history + random.randbytes(2816-shared)


@unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
class PackingTests(unittest.TestCase):
    def test_blocks_always_refetch_and_follow_reorg(self):
        import arkrelay as r
        from types import SimpleNamespace
        a,b = SimpleNamespace(protocol=3), SimpleNamespace(protocol=3)
        writes = []
        def send(query):
            op, wire = r.relay_chain(b, query[1:])
            writes.append((len(query), op, len(wire)))
            return op, wire
        a.call = send
        bodies = [r.HTTP_OK+blocks_fixture(n, fork) for n,fork in
                  [(200,0),(200,0),(201,0),(201,123),(200,0),(202,0)]]
        bodies += [b"\x01\x94missing", bodies[0]]
        with patch.object(r, "onchain_enabled", return_value=True), patch.object(
                r, "chain_get", side_effect=bodies) as get:
            for i, body in enumerate(bodies):
                if i == 5:
                    b.last_blocks = None
                self.assertEqual(r.read_blocks(a), body)
            self.assertEqual([c.args for c in get.call_args_list], [(b"/blocks",)]*len(bodies))
        self.assertEqual(writes[1], (34,r.UNCHANGED,0))
        for i in (2,3,4):
            self.assertEqual(writes[i][1], r.PACKED_RESULT)
            self.assertLess(r.fragments(writes[i][2]),r.fragments(writes[0][2]))
        self.assertEqual(writes[5][1],r.FRESH_RESULT)
        self.assertEqual(writes[6][1],r.RESULT)
        self.assertEqual(writes[7][0],8)

    def test_single_block_advances_replacements_and_rollback(self):
        import arkrelay as r
        first = r.HTTP_OK+blocks_fixture(200)
        for height,fork,mode in ((201,0,b"U"),(200,123,b"R"),(199,0,b"L")):
            nxt = r.HTTP_OK+blocks_fixture(height,fork)
            wire = r.pack_block_row(first,nxt)
            self.assertEqual((wire[:1],len(wire),r.fragments(len(wire))),(mode,133,1))
            self.assertEqual(r.restore_block_row(first,wire),nxt)
            for bad in (wire[:-1],wire+b"x",b"!"+wire[1:],wire[:1]+bytes(32)+wire[33:],
                        wire[:-1]+bytes([wire[-1]^1])):
                with self.assertRaises(ValueError):
                    r.restore_block_row(first,bad)
            with self.assertRaises(ValueError):
                r.restore_block_row(r.HTTP_OK+blocks_fixture(205),wire)
        for raw in (b"[]", b"[{", b"[{}]", b"[{"*1000,
                    blocks_fixture(201)+b" ",blocks_fixture(202),
                    blocks_fixture(201).replace(b"1.25",b"1.50",1)):
            self.assertIsNone(r.pack_block_row(first,r.HTTP_OK+raw))

    def test_blocks_survive_mixed_history_and_one_sided_eviction(self):
        import arkrelay as r
        from types import SimpleNamespace
        rng = Random(42)
        a,b = SimpleNamespace(protocol=3),SimpleNamespace(protocol=3)
        a.call = lambda query: r.relay_chain(b,query[1:])
        height = 14000
        with patch.object(r,"onchain_enabled",return_value=True), patch.object(r,"chain_get") as get:
            for n in range(1000):
                height += rng.choice([-1,0,0,1,1,1,2,10])
                body = blocks_fixture(height,17 if n%11==0 else 0)
                if n%17==0:
                    body = body.replace(b":",b": ")
                if n%19==0:
                    body = body.replace(b"1.25",b"1.35",1)
                if n%29==0:
                    b.last_blocks = None
                if n%41==0:
                    a.last_blocks = None
                get.return_value = r.HTTP_OK+body if n%73 else b"\x01\x94not found"
                self.assertEqual(r.read_blocks(a),get.return_value)
            self.assertEqual(get.call_count,1000)

    def test_blocks_expiry_legacy_peer_and_corruption(self):
        import arkrelay as r
        from types import SimpleNamespace
        first, second = [r.HTTP_OK+blocks_fixture(n) for n in (100,101)]
        link = SimpleNamespace(protocol=3,call=Mock())
        link.last_blocks = (0,first)
        link.call.return_value = r.pack_chain(r.BLOCKS, second)
        self.assertEqual(r.read_blocks(link),second)
        link.call.assert_called_once_with(b"\x00/blocks")
        op, raw = r.status_reply(first,r.status_digest(second),link.last_blocks)
        self.assertEqual(op,r.PACKED_RESULT)
        for bad in ((op,b"D"+bytes(32)+raw[32:]),(op,b"D"+raw[:-1]),(r.UNCHANGED,b"!"),
                    (r.RESULT,b"wrong status"),(r.FRESH_RESULT,r.pack_fresh(bytes(r.LIMIT+1)))):
            link.call.return_value = bad
            with self.assertRaises(ValueError):
                r.read_blocks(link)
            self.assertEqual(link.last_blocks[1],second)
        link.call.reset_mock()
        link.call.side_effect = [(r.FAILURE,b"\x0e"),r.pack_chain(r.BLOCKS,first),
                                 r.pack_chain(r.BLOCKS,second)]
        self.assertEqual(r.read_blocks(link),first)
        self.assertEqual(r.read_blocks(link),second)
        self.assertEqual([len(c.args[0]) for c in link.call.call_args_list], [34,8,8])

    def test_blocks_unknown_peer_backs_off_then_recovers_on_normal_reads(self):
        import arkrelay as r
        from types import SimpleNamespace
        first, second = [r.HTTP_OK+blocks_fixture(n) for n in (100,101)]
        plain, fail = r.pack_chain(r.BLOCKS,second), (r.FAILURE,b"\x0e")
        link = SimpleNamespace(protocol=3, call=Mock(side_effect=[
            fail,plain,plain,fail,plain,plain,(r.UNCHANGED,b""),fail,plain,(r.UNCHANGED,b"")]))
        with patch.object(r.time,"monotonic",return_value=100) as clock:
            r.remember_blocks(link,first)
            for now in (100,159,160,279,280,281,282):
                clock.return_value = now
                self.assertEqual(r.read_blocks(link),second)
        self.assertEqual([len(c.args[0]) for c in link.call.call_args_list],
                         [34,8,8,34,8,8,34,34,8,34])
        self.assertEqual(link.call.call_args.args[0],b"\x00"+r.BLOCKS_DELTA+r.status_digest(second))

    def test_blocks_failed_fallback_never_disables_compression_or_returns_stale_data(self):
        import arkrelay as r
        from types import SimpleNamespace
        first, second = [r.HTTP_OK+blocks_fixture(n) for n in (100,101)]
        fail = (r.FAILURE,b"\x0e")
        link = SimpleNamespace(protocol=3, call=Mock(side_effect=[
            fail,fail,r.pack_chain(r.BLOCKS,second),(r.UNCHANGED,b"")]))
        r.remember_blocks(link,first)
        with self.assertRaises(ValueError):
            r.read_blocks(link)
        self.assertIsNone(link.last_blocks)
        self.assertEqual(r.read_blocks(link),second)
        self.assertEqual(r.read_blocks(link),second)
        self.assertEqual([len(c.args[0]) for c in link.call.call_args_list],[34,8,8,34])

    def test_blocks_legacy_backoff_is_capped_and_session_local(self):
        import arkrelay as r
        from types import SimpleNamespace
        body = r.HTTP_OK+blocks_fixture(100)
        plain = r.pack_chain(r.BLOCKS,body)
        calls = []
        def legacy(query):
            calls.append(len(query))
            return plain if query==b"\x00/blocks" else (r.FAILURE,b"\x0e")
        link = SimpleNamespace(protocol=3,call=legacy)
        with patch.object(r.time,"monotonic",return_value=100) as clock:
            self.assertEqual(r.read_blocks(link),body)
            for delay in (60,120,240,480,960,1920,3600,3600):
                calls.clear()
                self.assertEqual(r.read_blocks(link),body)
                clock.return_value += delay-1
                self.assertEqual(r.read_blocks(link),body)
                self.assertEqual(calls,[34,8,8])
                clock.return_value += 1
            self.assertEqual(r.read_blocks(link),body)
            calls.clear()
            new = SimpleNamespace(protocol=3,call=legacy)
            self.assertEqual(r.read_blocks(new),body)
            self.assertEqual(r.read_blocks(new),body)
            self.assertEqual(calls,[8,34,8])

    def test_blocks_selector_requires_signet_opt_in_and_exact_digest_length(self):
        import arkrelay as r
        from types import SimpleNamespace
        import os
        with patch.object(r,"chain_get") as get:
            for version,chain,enabled,n in ((3,"mainnet","1",32),(2,"signet","1",32),
                                           (3,"signet","0",32),(3,"signet","1",31),(3,"signet","1",33)):
                with patch.dict(os.environ,BM_ONCHAIN=enabled,BM_NETWORK=chain,BM_EGRESS="tor"):
                    with self.assertRaises(ValueError):
                        r.relay_chain(SimpleNamespace(protocol=version),r.BLOCKS_DELTA+bytes(n))
            get.assert_not_called()

    def test_nonempty_default_history_page_uses_bounded_compression(self):
        import arkrelay as r
        key = bytes(32)
        body = r.HTTP_OK+b'[{"txid":"'+b"a"*64+b'","height":1}]'*60
        with patch.object(r,"chain_get",return_value=body):
            op,packed = r.scan_reply(key)
        self.assertEqual(op,r.PACKED_RESULT)
        self.assertLess(r.fragments(len(packed)),r.fragments(len(body)))
        self.assertEqual(r.unpack_scan(1,op,packed),[body])

    def test_initial_scan_bundles_four_live_reads_and_routes_results(self):
        import arkrelay as r
        from threading import Barrier
        feed = r.ScanReads()
        link = Mock()
        link.call.side_effect = lambda q, timeout=None: r.relay_chain(link,q[1:])
        hashes = [bytes([x])*64 for x in b"1234"]
        bodies = {b"/scripthash/"+key+b"/txs":r.HTTP_OK+b"["+key[:1]+b"]" for key in hashes}
        barrier = Barrier(4)
        def read(key):
            barrier.wait(timeout=3)
            return feed.read(link,key)
        with patch.object(r,"chain_get",side_effect=bodies.__getitem__) as fetch, ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(read,hashes)),list(bodies.values()))
            self.assertEqual(fetch.call_count,4)
        link.call.assert_called_once()
        self.assertEqual(len(link.call.call_args.args[0]),130)
        self.assertEqual(r.fragments(130),1)
        self.assertFalse(feed.waiting)

    def test_large_script_histories_compress_and_split_if_group_exceeds_limit(self):
        import arkrelay as r
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        keys=[bytes([i])*32 for i in range(4)]
        paths=[b"/scripthash/"+key.hex().encode()+b"/txs" for key in keys]
        history=[r.HTTP_OK+(b'[{"height":1,"txid":"'+bytes([65+i])*64+b'"}]')*140
                 for i in range(4)]
        with patch.object(r,"RPC_LIMIT",131072),patch.object(r,"chain_get",side_effect=dict(zip(paths,history)).__getitem__):
            op,wire=r.scan_reply(b"".join(keys))
            self.assertEqual(op,r.PACKED_RESULT)
            self.assertLess(len(wire),r.LIMIT)
            self.assertEqual(r.unpack_scan(4,op,wire),history)
            with self.assertRaises(ValueError):
                r.unpack_scan(4,op,wire[:-1])
            with self.assertRaises(ValueError):
                r.unpack_scan(4,op,r.pack_fresh(bytes(r.RPC_LIMIT+1)))
        random=Random(85)
        history=[r.HTTP_OK+random.randbytes(50000) for _ in keys]
        calls=[]
        def get(path):return dict(zip(paths,history))[path]
        def call(request, *, timeout=None):
            self.assertEqual(timeout,1800)
            calls.append(len(request))
            return r.scan_reply(request[2:])
        barrier=Barrier(4)
        # Shared leader, with one grouped attempt followed by four exact reads.
        feed=r.ScanReads()
        def read_one(key):
            barrier.wait(timeout=3)
            return feed.read(link,key.hex().encode())
        link=Mock();link.call.side_effect=call
        with patch.object(r,"RPC_LIMIT",131072),patch.object(r,"chain_get",side_effect=get),ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(read_one,keys)),history)
        self.assertEqual(sorted(calls),[34]*4+[130])
        self.assertFalse(feed.waiting)

    @patch("arkrelay.RPC_LIMIT", 16 * 1024)
    def test_history_reads_reject_bad_sizes_and_never_invent_empty_results(self):
        import arkrelay as r
        data = b"\x00\x04"+r.HTTP_OK+b"[]"
        for n in (0,1,31,33,129,160):
            with self.assertRaises(ValueError):
                r.scan_reply(bytes(n))
        for msg in (b"",data[:-1],data+b"!",b"\x00\x02xx",data*5000):
            with self.assertRaises(ValueError):
                r.unpack_scan(1,r.RESULT,msg)
        with self.assertRaises(ValueError):
            r.unpack_scan(2,r.RESULT,data)
        with patch.object(r,"chain_get",return_value=b"x"*r.LIMIT),self.assertRaises(ValueError):
            r.scan_reply(bytes(32))
        feed,link = r.ScanReads(), Mock()
        link.call.side_effect = [TimeoutError(),(r.FAILURE,b""),(r.RESULT,data)]
        with self.assertRaises(TimeoutError):
            feed.read(link,b"a"*64)
        with self.assertRaises(ValueError):
            feed.read(link,b"b"*64)
        self.assertEqual(feed.read(link,b"c"*64),r.HTTP_OK+b"[]")
        self.assertFalse(feed.waiting)

    def test_initial_scan_allowed_reads_preserve_the_actual_response(self):
        import arkrelay as r
        base = b"/scripthash/"+b"ab"*32+b"/txs"
        for path in (b"/blocks",base,base+b"/chain/"+b"ef"*32):
            self.assertEqual(r.expand_path(r.short_path(path)),path)
            for body in (b"[]",b'['+b'{"height":17},'*90+b'{}]',b'not found'):
                data = (r.HTTP_OK if body.startswith(b"[") else b"\x01\x94")+body
                self.assertEqual(r.unpack_chain(path,*r.pack_chain(path,data)),data)
        for bad in (b"/blocks/",b"/blocks?x",base.upper(),base[1:],base+b"/",
                    base+b"/chain/"+b"0"*63,base+b"?a",base+b"/../tx",base+b"/mempool"):
            with self.assertRaises(ValueError):
                r.chain_get(bad)

    def test_large_followup_history_page_round_trips_without_truncation(self):
        r = self.relay
        path = b"/scripthash/"+b"a"*64+b"/txs/chain/"+b"b"*64
        body = b'[{"txid":"'+b"c"*64+b'","height":17}]'*900
        with patch.object(r,"RPC_LIMIT",131072),patch.object(
                r,"checked_host",return_value="example.invalid"),patch.object(
                r.http.client,"HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = body
            raw = r.chain_get(path)
            response.read.assert_called_once_with(131071)
            self.assertEqual(raw,r.HTTP_OK+body)
            op,wire = r.pack_chain(path,raw)
            self.assertEqual(op,r.PACKED_RESULT)
            self.assertLess(r.fragments(len(wire)),r.fragments(len(raw)))
            self.assertEqual(r.unpack_chain(path,op,wire),raw)
            with self.assertRaises(ValueError):
                r.unpack_chain(path,op,wire[:-1])

    def setUp(self):
        import arkrelay
        self.relay = arkrelay
        self.reg = arkrelay.REGISTRATIONS[0]
        self.meta = {"pver":"6", "x-user-agent":"barkd/0.9.3"}

    def test_lossless_only_when_smaller(self):
        sizes = []
        for length in (0, 1200, 2400, 2700):
            payload = sample(length)
            request = self.relay.encode(self.reg, payload, self.meta)
            name, decoded, meta = self.relay.decode(request)
            self.assertEqual((name, decoded, dict(meta)), (self.reg, payload, self.meta))
            self.assertLessEqual(len(request), 5646)
            sizes.append(len(request))
        self.assertEqual(sizes[0], 5646)
        self.assertLess(sizes[-1], 3400)
        self.assertEqual(sizes, sorted(sizes, reverse=True))

    def test_read_header_round_trip(self):
        r = self.relay
        self.assertLess(len(r.METHODS), min(r.READ_HEADERS))
        # Leave 31 bytes for TLS and message framing, one for the method.
        payload = Random(7).randbytes(r.CHUNK-32)
        for agent in ("barkd/0.9.3", "bark/0.9.3"):
            for version in ("4", "5", "6"):
                metadata = {"x-user-agent":agent, "pver":version}
                request = r.encode(r.READ, payload, metadata)
                compact = r.compact_rpc(request)
                self.assertEqual((r.fragments(len(request)), r.fragments(len(compact))), (2, 1))
                self.assertEqual(compact[1:], payload)
                self.assertEqual(r.decode(compact), r.decode(request))
                self.assertEqual(dict(r.decode(compact)[2]), metadata)
        with self.assertRaises(ValueError):
            r.decode(compact[:1] + bytes(r.LIMIT-1))
        with self.assertRaises(ValueError):
            r.decode(bytes([31])+payload)

    def test_delegated_round_only(self):
        r = self.relay
        self.assertFalse(set(r.METHOD_BY_CODE).intersection(r.READ_HEADERS))
        for method in r.ROUND_METHODS:
            raw = Random(8).randbytes(512)
            request = r.encode(method, raw, self.meta)
            self.assertEqual(r.decode(request)[:2], (method, raw))
            with self.assertRaises(ValueError):
                r.decode(bytes([request[0] | r.DELTA]) + request[1:])
        for name in ("SubscribeRounds", "TriggerRound", "SubmitPayment", "ProvideVtxoSignatures"):
            with self.assertRaises(ValueError):
                r.encode(r.ARK+name, b"", self.meta)

    def test_conditional_status_only_uses_spare_bytes(self):
        r = self.relay
        last = bytes(1024)
        # Message and TLS, full RPC header, then the conditional digest.
        limit = r.CHUNK - 31 - 14 - 32
        for size, used in ((limit, True), (limit+1, False), (r.LIMIT-14, False)):
            raw = bytes(size)
            req = r.encode(r.ROUND_STATUS, raw, self.meta)
            wire, prior = r.conditional_status(req, last)
            self.assertEqual(prior is not None, used)
            self.assertEqual(r.fragments(len(wire)), r.fragments(len(req)))
            self.assertEqual(r.decode_call(wire,None)[:2], (r.ROUND_STATUS, raw))
        with self.assertRaises(ValueError):
            r.decode_call(bytes([r.CONDITIONAL_STATUS])+bytes(33), None)

    def test_first_round_status_is_bounded_and_independent(self):
        r = self.relay
        raw = bytes(range(256))*12
        op, wire = r.status_reply(raw,None,None)
        self.assertEqual((op,r.fragments(len(wire))),(r.FRESH_RESULT,2))
        self.assertEqual(r.restore_status(op,wire,None),raw)
        for bad,base in ((wire[:-1],b"prior"),(wire[:-1],None),(wire+b"x",None),
                         (r.pack_fresh(bytes(r.LIMIT+1)),None)):
            with self.assertRaises(ValueError):
                r.restore_status(op,bad,base)
        for plain in (bytes(151),Random(222).randbytes(3072)):
            self.assertEqual(r.status_reply(plain,None,None),(r.RESULT,plain))

    def test_independent_status_on_missing_expired_or_unhelpful_dictionary(self):
        r = self.relay
        payload, old = bytes(range(256))*12, b"y"*3072
        digest = r.status_digest(old)
        for base in (None, (0, old), (float("inf"), bytes(500)), (float("inf"), old)):
            op, body = r.status_reply(payload, digest, base, protocol=3)
            self.assertEqual((op, len(body), r.fragments(len(body))), (r.FRESH_RESULT,300,2))
            self.assertEqual(r.restore_status(op, body, old, protocol=3), payload)
            with self.assertRaises(ValueError):
                r.restore_status(op, body, old, protocol=2)
            legacy, wire = r.status_reply(payload, digest, base, protocol=2)
            self.assertNotEqual(legacy, r.FRESH_RESULT)
            self.assertEqual(r.restore_status(legacy, wire, old, protocol=2), payload)
            if not base or base[0] == 0 or base[1] != old:
                self.assertEqual((legacy, wire), (r.RESULT, payload))
                self.assertEqual(r.fragments(len(wire)), 17 if r.CHUNK <= 192 else 16)
        for raw in (bytes(140), Random(74).randbytes(3072)):
            self.assertEqual(r.status_reply(raw, digest, None), (r.RESULT,raw))
        for raw in (body[:-1], body+b"x", r.pack_fresh(bytes(r.LIMIT+1))):
            with self.assertRaises(ValueError):
                r.restore_status(r.FRESH_RESULT, raw, old)

    def test_changed_status_bounded_delta_and_fallback(self):
        import hashlib, time
        r = self.relay
        old = Random(14).randbytes(3036)
        new = old[:-1]+bytes([old[-1]^1])
        cached = time.monotonic()+900, old
        key = r.status_digest(old)
        op, data = r.status_reply(new,key,cached)
        self.assertEqual((op,r.fragments(len(data))), (r.PACKED_RESULT,1))
        self.assertEqual(r.restore_status(op,data,old),new)
        self.assertEqual(r.status_reply(old,key,None), (r.UNCHANGED,b""))
        legacy = hashlib.sha256(old).digest()
        self.assertEqual(r.status_reply(old,legacy,None), (r.UNCHANGED,b""))
        for digest, hist in [(legacy,cached),(key,None),(key,(0,old)),(None,cached)]:
            self.assertEqual(r.status_reply(new,digest,hist), (r.RESULT,new))
        noisy = Random(9).randbytes(4096)
        self.assertEqual(r.status_reply(noisy,key,cached), (r.RESULT,noisy))
        huge = bytes(r.LIMIT+1)
        bomb = hashlib.sha256(huge).digest()+zlib.compress(huge,9,wbits=-15)
        for bad, base in [(data,None),(data,new[::-1]),(bytes(32)+data[32:],old),
                          (data+b"x",old),(data[:-1],old),(bomb,old)]:
            with self.assertRaises(ValueError):
                r.restore_status(op,bad,base)

    @patch("arkrelay.RPC_LIMIT", 16 * 1024)
    def test_oversized_unpacked_request_is_not_a_radio_outage(self):
        r = self.relay
        link, ctx = Mock(), Mock()
        ctx.invocation_metadata.return_value = tuple(self.meta.items())
        call = r.LocalArk(link).service(Mock(method=self.reg)).unary_unary
        call(bytes(r.LIMIT-13),ctx)
        self.assertEqual(ctx.abort.call_args.args[0],r.grpc.StatusCode.RESOURCE_EXHAUSTED)
        link.call.assert_not_called()

    def test_compact_public_rpc_headers(self):
        r = self.relay
        for method in r.METHOD_CODE:
            for client in ("barkd/0.9.3","bark/0.9.3"):
                for version in (None,"4","5","6"):
                    meta = {"x-user-agent":client}
                    if version:
                        meta["pver"] = version
                    raw = r.encode(method, bytes(r.CHUNK-33), meta)
                    wire = r.compact_rpc(raw)
                    self.assertEqual(r.decode(wire), r.decode(raw))
                    self.assertEqual((r.fragments(len(raw)), r.fragments(len(wire))), (2,1))
        other = r.encode(r.POST,b"body",{"x-user-agent":"barkd/0.9.30"})
        self.assertEqual(r.compact_rpc(other),other)
        for data in (bytes([1,0x87]), bytes([1,0x84])+bytes(r.LIMIT-2)):
            with self.assertRaises(ValueError):
                r.decode(data)
        raw = r.encode(r.ROUND_STATUS, bytes(119), self.meta)
        wire, prior = r.conditional_status(r.compact_rpc(raw), bytes(600))
        self.assertEqual(len(wire),153)
        self.assertEqual(r.decode_call(wire,None), (*r.decode(raw), r.status_digest(prior)))

    def test_read_header_fallback(self):
        r = self.relay
        for method, size, meta in (
                (r.READ, 152, dict(self.meta, **{"x-user-agent":"barkd/1.0.0"})),
                (r.POST, 152, {"x-user-agent":"bark/1.0.0"})):
            request = r.encode(method, bytes(size), meta)
            self.assertEqual(r.compact_rpc(request), request)

    def test_block_header_binary_is_exact_and_path_bound(self):
        r = self.relay
        path, body = header_fixture()
        raw = r.HTTP_OK + body
        wire = r.pack_chain(path, raw)
        # At 216 bytes and up even the literal fits in one full-header frame.
        binary = (r.PACKED_RESULT, bytes.fromhex(body.decode()))
        self.assertEqual(wire, binary if r.CHUNK <= 192 else (r.RESULT, raw))
        self.assertEqual(r.unpack_chain(path, *binary), raw)
        self.assertEqual(r.unpack_chain(path, *wire), raw)
        for literal in (raw.upper(), raw+b"\n", raw[:-1], b"\x01\x94"+raw[2:]):
            self.assertEqual(r.pack_chain(path, literal), (r.RESULT, literal))
        for wrong in (b"/tx/"+b"0"*64+b"/raw", b"/bad/header", b"/blocks/tip/hash"):
            with self.assertRaises(ValueError):
                r.unpack_chain(wrong, *binary)
        for bad in (binary[1][:-1], binary[1]+b"x", bytes(82)):
            with self.assertRaises(ValueError):
                r.unpack_chain(path, r.PACKED_RESULT, bad)

    def test_station_checks_requested_block_on_both_header_paths(self):
        r = self.relay
        path, body = header_fixture()
        wrong = b"/block/" + b"0"*64 + b"/header"
        for literal in (body, body.upper()):
            raw = r.HTTP_OK + literal
            wire = r.pack_chain(path, raw)
            self.assertEqual(r.unpack_chain(path, *wire), raw)
            with self.assertRaisesRegex(ValueError, "requested block"):
                r.unpack_chain(wrong, *wire)
        for invalid in (body[:-1], body+b"\n", b"z"*160, b"ff"+body[2:]):
            with self.assertRaises(ValueError):
                r.unpack_chain(path, r.RESULT, r.HTTP_OK+invalid)
        missing = (404).to_bytes(2, "big")+b"missing"
        self.assertEqual(r.unpack_chain(path, r.RESULT, missing), missing)

    def test_funding_transaction_info_is_read_only_and_bound_to_id(self):
        r = self.relay
        path, body = funding_fixture(True)
        self.assertTrue(r.CHAIN.fullmatch(path))
        for bad in (path[:-1],path+b"/",path+b"?a",path+b"/hex",b"/tx",path.upper()):
            self.assertFalse(r.CHAIN.fullmatch(bad))
        raw = r.HTTP_OK+body
        wire = r.pack_chain(path, raw)
        self.assertEqual(wire[0], r.PACKED_RESULT)
        wrong = b"/tx/"+b"0"*64
        for pair in (wire, (r.RESULT,raw)):
            self.assertEqual(r.unpack_chain(path,*pair),raw)
            with self.assertRaises(ValueError):
                r.unpack_chain(wrong,*pair)
        for bad in (b"{}",b"[]",body[:-1],body.replace(b"true",b"1"),
                    body.replace(b'"status":',b'"status":{},"status":')):
            with self.assertRaises(ValueError):
                r.unpack_chain(path,r.RESULT,r.HTTP_OK+bad)
        missing = (404).to_bytes(2,"big")+b"missing"
        self.assertEqual(r.unpack_chain(path,r.RESULT,missing),missing)

    def test_confirmations_require_consistent_block_data_on_all_decoding_paths(self):
        r = self.relay
        path, body = funding_fixture(True)
        tx = json.loads(body)
        raw = r.HTTP_OK+body
        status = tx["status"]
        for fields in ({"confirmed":True}, dict(status, block_height=True),
                       dict(status, block_height=0), dict(status, block_time=-1),
                       dict(status, block_hash="0"*63), dict(status, confirmed=False)):
            bad = json.dumps(dict(tx, status=fields)).encode()
            for op, payload in ((r.RESULT,r.HTTP_OK+bad),(r.PACKED_RESULT,r.pack_tx(bad))):
                with self.assertRaises(ValueError):
                    r.unpack_chain(path,op,payload)
        for op, payload in ((r.RESULT,raw), (r.PACKED_RESULT,r.split_tx(path,body)),
                            (r.PACKED_RESULT,r.pack_tx(body)), (r.UNCHANGED,b""),
                            (r.PACKED_RESULT,r.pack_tx(body,raw))):
            for tip, block in ((b"99",None),(b"-1",None),(b"100",b"0"*64),(b"101",None),
                               (b"101",status["block_hash"].encode())):
                link = Mock()
                link.call.side_effect = [(r.RESULT,r.HTTP_OK+tip),
                                         (r.RESULT,r.HTTP_OK+block if block else b"\x01\x94")]
                if block == status["block_hash"].encode():
                    self.assertEqual(r.unpack_chain(path,op,payload,raw,link=link),raw)
                else:
                    with self.assertRaises(ValueError):
                        r.unpack_chain(path,op,payload,raw,link=link)

    def test_short_chain_paths_are_exact_and_allowlisted(self):
        r = self.relay
        tx = b"/tx/"+b"af"*32
        for path in (r.TIP_HEIGHT,b"/blocks/tip/hash",b"/fee-estimates",r.BLOCK_AT+b"0007",
                     tx+b"/raw",tx+b"/status",header_fixture()[0]):
            query, previous = r.chain_query(None,path)
            self.assertIsNone(previous)
            self.assertLess(len(query),len(path)+1)
            self.assertEqual(r.expand_path(query[1:]),path)
            self.assertEqual(r.expand_path(path),path)
        with patch.object(r,"chain_get") as upstream:
            for bad in (b"", b"\x04x", b"\x07", b"\x07../", b"\x08"+bytes(31),
                        b"\x09"+bytes(33), b"\x0a", b"/admin"):
                with self.assertRaises(ValueError):
                    r.relay_chain(None,bad)
            upstream.assert_not_called()

    def test_interleaved_tip_reads_tolerate_one_miss_then_back_off(self):
        r = self.relay
        a = Mock()
        reads = r.TipReads()
        path = r.BLOCK_AT+b"123"
        tip, block = r.HTTP_OK+b"123", r.HTTP_OK+b"ab"*32
        a.call.side_effect=lambda req:r.relay_chain(None,req[1:])
        with patch.object(r,"chain_get",side_effect=[tip]+[tip,block]*4+[tip]) as source:
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            self.assertIsNone(reads.read(a,path))
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip) # Isolated tip check.
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            self.assertIsNone(reads.read(a,b"/fee-estimates"))
            self.assertIsNone(reads.read(a,r.BLOCK_AT+b"122"))
            self.assertEqual(reads.read(a,path),block)
            self.assertIsNone(reads.read(a,path))
            for _ in range(3):
                self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            self.assertEqual(source.call_count,10)
            self.assertEqual(a.call.call_args.args[0],b"\x00"+r.short_path(r.TIP_HEIGHT))

    def test_session_proofs_survive_idle_but_not_eviction_or_reconnect(self):
        r = self.relay
        a,b = r.RecentRegistrations(), r.RecentRegistrations()
        raw, registration = self.mailbox(Random(76).randbytes(12000))
        with patch.object(r,"RPC_LIMIT",131072), patch("arkrelay.time.monotonic",return_value=1) as clock:
            for history in (a,b):
                self.assertTrue(history.incoming.remember(raw))
            clock.return_value = 14401
            with r.radio_encoding(Mock(session_proofs=True, slim=True)):
                wire = r.encode(self.reg,registration,self.meta,a,protocol=3,compact=True)
                self.assertEqual(r.fragments(len(wire)),1)
                self.assertEqual(r.decode(wire,b,protocol=3)[1],registration)
                with self.assertRaises(ValueError):
                    r.decode(wire,r.RecentRegistrations(),protocol=3)
                for i in range(4):
                    b.incoming.remember(self.mailbox(bytes([i])*250)[0])
                self.assertEqual(len(b.incoming.entries),4)
                with self.assertRaises(ValueError):
                    r.decode(wire,b,protocol=3)
            legacy = r.encode(self.reg,registration,self.meta,a,protocol=3,compact=True)
            self.assertGreater(r.fragments(len(legacy)),1)

    def test_slim_budget_applies_only_during_negotiated_exchange(self):
        r = self.relay
        with patch.object(r,"CHUNK",203):
            self.assertEqual(r.fragments(180),2)
            with r.radio_encoding(Mock(slim=True)):
                self.assertEqual(r.fragments(180),1)
                self.assertEqual(r.fragments(181),2)
                with r.radio_encoding(Mock(slim=False)):
                    self.assertEqual(r.fragments(180),2)
                self.assertEqual(r.fragments(180),1)
            self.assertEqual(r.fragments(180),2)

    def test_daemon_info_reuse_is_request_and_session_bound(self):
        r = self.relay
        peer = Mock(protocol=3)
        peer.call.return_value = (r.RESULT, b"info")
        link = Mock(current=peer)
        handler = r.SessionArk(link)
        ctx = Mock()
        ctx.invocation_metadata.return_value = tuple(self.meta.items())
        for name in ("Handshake", "GetArkInfo"):
            call = handler.service(Mock(method=r.ARK+name)).unary_unary
            peer.call.reset_mock()
            with patch("arkrelay.time.monotonic", return_value=0) as clock:
                self.assertEqual(call(b"",ctx), b"info")
                clock.return_value = 3599
                self.assertEqual(call(b"",ctx), b"info")
                self.assertEqual(peer.call.call_count, 1)
                clock.return_value = 3600
                call(b"",ctx)
                call(b"changed",ctx)
                self.assertEqual(peer.call.call_count, 3)
        link.current = Mock(protocol=3)
        link.current.call.return_value = (r.RESULT,b"new")
        call = handler.service(Mock(method=r.ARK+"GetArkInfo")).unary_unary
        with patch("arkrelay.time.monotonic", return_value=3601):
            self.assertEqual(call(b"changed",ctx), b"new")

    def test_tip_pair_is_one_use_exact_and_fresh(self):
        r = self.relay
        a = Mock()
        tip,block = r.HTTP_OK+b"123",r.HTTP_OK+b"ab"*32
        path = r.BLOCK_AT+b"123"
        reads = r.TipReads()
        a.call.side_effect=lambda req:r.relay_chain(None,req[1:])
        with patch.object(r,"chain_get",side_effect=[tip,tip,block,tip,block,tip,block]) as source:
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            self.assertIsNone(reads.read(a,path))  # First pair uses normal hash RPC.
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            self.assertEqual(reads.read(a,path),block)
            self.assertIsNone(reads.read(a,path))
            self.assertEqual(a.call.call_count,2)
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            with patch("arkrelay.time.monotonic",return_value=10**12):
                self.assertIsNone(reads.read(a,path))
            reads.prefer=a
            self.assertEqual(reads.read(a,r.TIP_HEIGHT),tip)
            self.assertIsNone(reads.read(Mock(),path))
            self.assertEqual([x.args[0] for x in source.call_args_list],
                             [r.TIP_HEIGHT]+[r.TIP_HEIGHT,path]*3)
        for missing in (TimeoutError(),r.HTTP_OK+b"wrong",b"\x01\x94missing"):
            with patch.object(r,"chain_get",side_effect=[tip,missing]):
                self.assertEqual(r.paired_tip(),(r.RESULT,tip))
        for invalid in (b"",bytes(36),bytes(37)):
            reads.prefer=a
            a.call.side_effect=None
            a.call.return_value=r.PACKED_RESULT,invalid
            with self.assertRaises(ValueError):
                reads.read(a,r.TIP_HEIGHT)

    def test_bundled_confirmations_use_fresh_reads_and_verify_on_a(self):
        from types import SimpleNamespace
        r = self.relay
        path, body = funding_fixture(True)
        first = r.HTTP_OK+funding_fixture()[1]
        final = r.HTTP_OK+body
        block = bytes.fromhex(json.loads(body)["status"]["block_hash"])
        a,b = SimpleNamespace(), SimpleNamespace()
        facts = [r.HTTP_OK+b"101",r.HTTP_OK+block.hex().encode()]
        with patch.object(r,"chain_get",side_effect=[first]+[final,*facts]*2) as upstream:
            def exchange(expected):
                query, base = r.chain_query(a,path,bundle=True)
                wire = r.relay_chain(b,query[1:])
                stub = Mock()
                reply = r.unpack_chain(path,*wire,base,link=stub)
                self.assertEqual(reply,expected)
                stub.call.assert_not_called()
                r.remember_tx(a,path,reply)
                return wire
            exchange(first)
            changed = exchange(final)
            same = exchange(final)
            self.assertEqual([c.args[0] for c in upstream.call_args_list],
                [path]+[path,b"/blocks/tip/height",b"/block-height/100"]*2)
            self.assertEqual(r.fragments(len(changed[1])),1)
            self.assertEqual(len(same[1]),38)
        for op, data, prev in [(r.UNCHANGED,b"",final),(r.RESULT,final,None),
                               (r.PACKED_RESULT,changed[1][38:],first)]:
            for tip,h in [(99,block),(10**8,block),(101,bytes(32))]:
                bad = b"C"+r.CONFIRM.pack(op,tip,h)+data
                with self.assertRaises(ValueError):
                    r.unpack_chain(path,r.PACKED_RESULT,bad,prev)
        for bad in [b"C", changed[1]+b"x",changed[1][38:],same[1]+b"x",
                    b"C"+r.CONFIRM.pack(r.RESULT,101,block)+first]:
            with self.assertRaises(ValueError):
                r.unpack_chain(path,r.PACKED_RESULT,bad,first)
        for missing in [[final,b"\x01\x94"],[final,facts[0],b"\x01\x94"]]:
            with patch.object(r,"chain_get",side_effect=missing),self.assertRaises(ValueError):
                r.relay_chain(b,r.chain_query(a,path,bundle=True)[0][1:])

    def test_funding_query_cold_changed_unchanged_and_session_loss(self):
        from types import SimpleNamespace
        r = self.relay
        a, b = SimpleNamespace(), SimpleNamespace()
        path, body = funding_fixture()
        first = r.HTTP_OK+body
        final = r.HTTP_OK+funding_fixture(True)[1]
        with patch.object(r,"chain_get",side_effect=[first,final,final,final]) as upstream:
            def exchange(peer, size, expected):
                query, base = r.chain_query(a,path)
                self.assertEqual(len(query),size)
                self.assertEqual(query[0],0)
                wire = r.relay_chain(peer,query[1:])
                reply = r.unpack_chain(path,*wire,base)
                self.assertEqual(reply,expected)
                r.remember_tx(a,path,reply)
                return wire

            cold = exchange(b,34,first)
            changed = exchange(b,66,final)
            self.assertEqual(cold[1][:1],b"H")
            self.assertEqual(changed[1][:1],b"D")
            self.assertEqual(r.fragments(len(changed[1])),1)
            self.assertEqual(exchange(b,66,final),(r.UNCHANGED,b""))
            # Only the smallest frame benefits from the binary layout here.
            expected = b"T" if r.CHUNK == 184 else b"H"
            self.assertEqual(exchange(SimpleNamespace(),66,final)[1][:1], expected)
            self.assertEqual([c.args[0] for c in upstream.call_args_list],[path]*4)
        with patch("arkrelay.time.monotonic",return_value=a.last_tx[1]):
            self.assertEqual(r.chain_query(a,path)[1],None)
        for q in (b"\x01",b"\x01"+bytes(31),b"\x01"+bytes(33),b"\x01"+bytes(65)):
            with self.assertRaises(ValueError):
                r.relay_chain(b,q)
        for op,data,prior in (
                (r.UNCHANGED,b"",None), (r.UNCHANGED,b"x",first),
                (*changed,None), (*changed,final),
                (r.PACKED_RESULT,changed[1]+b"x",first),
                (r.PACKED_RESULT,b"D"+bytes(32)+changed[1][33:],first),
                (r.PACKED_RESULT,r.pack_tx(bytes(r.LIMIT)),None)):
            with self.assertRaises(ValueError):
                r.unpack_chain(path,op,data,prior)

    def test_split_transaction_roundtrip_and_malformed_layouts(self):
        r = self.relay
        path, body = funding_fixture()
        wire = r.split_tx(path,body)
        self.assertEqual(r.join_tx(path,wire[1:]),body)
        size, digest = r.TX_LAYOUT.unpack_from(wire,1)
        self.assertTrue(size & r.RAW_LAYOUT)
        start = 1+r.TX_LAYOUT.size
        end = start+(size & ~r.RAW_LAYOUT)
        layout = r.inflate(wire[start:end],r.TX_JSON_LIMIT,r.TX_FIELDS,raw=True)
        legacy = zlib.compressobj(level=9,zdict=r.TX_FIELDS)
        wrapped = legacy.compress(layout)+legacy.flush()
        old = r.TX_LAYOUT.pack(len(wrapped),digest)+wrapped+wire[end:]
        self.assertEqual(r.join_tx(path,old),body)
        self.assertEqual(len(old)+1-len(wire),10)
        for bad in (wire[1:-1], wire[1:]+b"x", wire[1:3], wire[1:35]+b"x",
                    wire[1:-1]+bytes([wire[-1]^1])):
            with self.assertRaises(ValueError):
                r.join_tx(path,bad)
        with self.assertRaises(ValueError):
            r.join_tx(b"/tx/"+b"0"*64,wire[1:])
        for mark in (b"\xfe",b"\xff"):
            self.assertIsNone(r.split_tx(path,body+mark))
        encoder = zlib.compressobj(level=9,zdict=r.TX_FIELDS)
        bomb = encoder.compress(b"\xfe"*(r.TX_JSON_LIMIT//64+1))+encoder.flush()
        with self.assertRaisesRegex(ValueError, "layout"):
            r.join_tx(path,r.TX_LAYOUT.pack(len(bomb),bytes(32))+bomb)
        for tail in (b"a"*64,b"a"*95,b"a"*128,b"\xc3\xa9",path[4:]*2,b""):
            template = body+tail
            self.assertEqual(r.join_tx(path,r.split_tx(path,template)[1:]),template)

    def test_funding_json_can_exceed_wire_size_but_expansion_stays_bounded(self):
        r = self.relay
        path, body = funding_fixture()
        tx = json.loads(body)
        tx["vout"] *= 12
        large = json.dumps(tx,separators=(",",":")).encode()
        self.assertGreater(len(large),r.LIMIT)
        for data in (large,body.ljust(r.TX_JSON_LIMIT)):
            raw = r.HTTP_OK+data
            pair = r.pack_chain(path,raw)
            self.assertEqual(pair[0],r.PACKED_RESULT)
            self.assertLessEqual(len(pair[1]),r.LIMIT)
            self.assertEqual(r.unpack_chain(path,*pair),raw)
            with self.assertRaises(ValueError):
                r.unpack_chain(path,r.RESULT,raw)
        oversized = body.ljust(r.TX_JSON_LIMIT+1)
        with self.assertRaises(r.TransactionTooLarge):
            r.pack_chain(path,r.HTTP_OK+oversized)
        for prior in (None,r.HTTP_OK+body):
            with self.assertRaises(ValueError):
                r.unpack_chain(path,r.PACKED_RESULT,r.pack_tx(oversized,prior),prior)
        tx["extra"] = Random(41).randbytes(32000).hex()
        with self.assertRaises(r.TransactionTooLarge):
            r.pack_chain(path,r.HTTP_OK+json.dumps(tx).encode())
        with self.assertRaises(ValueError):
            r.pack_chain(path+b"/status",r.HTTP_OK+large)

    def test_one_connection_per_chain_exchange_and_one_retry_for_a_stale_socket(self):
        r = self.relay
        def response(body):
            return Mock(status=200,will_close=False,length=0,read=Mock(return_value=body))
        first, second, third = Mock(), Mock(), Mock()
        first.getresponse.side_effect = [response(b"123"),response(b"ab"*32)]
        second.getresponse.side_effect = [response(b"124"),r.http.client.RemoteDisconnected()]
        third.getresponse.return_value = response(b"cd"*32)
        with patch.object(r,"checked_host",return_value="fixture.invalid") as host, patch.object(
                r.http.client,"HTTPSConnection",side_effect=[first,second,third]) as connect:
            for height, value, count in ((123,"ab",1),(124,"cd",3)):
                result = r.relay_chain(None,b"\x03")
                self.assertEqual(result,(r.PACKED_RESULT,r.TIP_PAIR.pack(height,bytes.fromhex(value*32))))
                self.assertEqual(connect.call_count,count)
                self.assertEqual(host.call_count,count)
                self.assertIsNone(r._chain_batch.get())
            for c in (first,second,third):
                c.close.assert_called_once()
            self.assertEqual(first.request.call_count,2)
            self.assertEqual(second.request.call_args,third.request.call_args)
        for fault in (r.http.client.RemoteDisconnected(),response(b"123")):
            c = Mock()
            if isinstance(fault,Exception):
                c.getresponse.side_effect = fault
            else:
                fault.length = 1
                c.getresponse.return_value = fault
            with patch.object(r,"checked_host",return_value="fixture.invalid"), patch.object(
                    r.http.client,"HTTPSConnection",return_value=c) as connect:
                with self.assertRaises((OSError,ValueError)):
                    r.relay_chain(None,b"\x03")
                connect.assert_called_once()
                c.close.assert_called_once()
                self.assertIsNone(r._chain_batch.get())

    def test_mainnet_transaction_read_uses_only_the_configured_esplora(self):
        r = self.relay
        path, body = funding_fixture()
        with patch.dict("os.environ",BM_NETWORK="mainnet"), patch.object(
                r,"checked_host",return_value="example.invalid") as host, patch.object(
                r.http.client,"HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = body.ljust(r.TX_JSON_LIMIT)
            self.assertEqual(len(r.chain_get(path)),r.TX_JSON_LIMIT+2)
            host.assert_called_once_with("chain")
            conn.return_value.request.assert_called_once_with("GET","/api"+path.decode())
            response.read.assert_called_once_with(r.TX_JSON_LIMIT+1)
            response.read.return_value += b" "
            with self.assertRaises(r.TransactionTooLarge):
                r.chain_get(path)
            response.status = 404
            with self.assertRaises(ValueError):
                r.chain_get(path)
            response.read.assert_called_with(r.LIMIT-1)

    @patch("arkrelay.RPC_LIMIT", 16 * 1024)
    def test_v3_ark_replies_use_independent_streams_only_for_a_fragment_win(self):
        r = self.relay
        recent = r.RecentRegistrations()
        raw = b"".join(self.related_outputs())
        for method in r.FRESH_REPLIES:
            op, data = r.encode_reply(method, raw, recent, protocol=3)
            self.assertEqual(op, r.FRESH_RESULT)
            self.assertLess(r.fragments(len(data)), r.fragments(len(raw)))
            self.assertEqual(r.decode_reply(method,op,data,recent,protocol=3), raw)
            with self.assertRaises(ValueError):
                r.decode_reply(method,op,data,recent,protocol=2)
            self.assertEqual(r.encode_reply(method,raw,recent,protocol=2),(r.RESULT,raw))
            for plain in (bytes(150), Random(88).randbytes(2048)):
                self.assertEqual(r.encode_reply(method,plain,recent,protocol=3),(r.RESULT,plain))
            for bad in (data[:-1],data+b"x",r.pack_fresh(bytes(r.LIMIT+1)),bytes(r.LIMIT+1)):
                with self.assertRaises(ValueError):
                    r.decode_reply(method,op,bad,recent,protocol=3)
        for method in (r.POST, r.READ, r.ARK+"Handshake", r.REGISTRATIONS[0]):
            with self.assertRaises(ValueError):
                r.decode_reply(method,op,data,recent,protocol=3)
        self.assertFalse(recent.entries or recent.incoming.entries)

    def test_split_blocks_in_fresh_replies_need_no_peer_history(self):
        from vtxocache import Mailbox
        r = self.relay
        shared = Random(231).randbytes(2100)
        for chunk, length in ((184,1),(192,80)):
            box = Mailbox()
            box.messages.add(checkpoint=42).arkoor.vtxos.extend(
                [shared+Random(232).randbytes(length), shared])
            raw = box.SerializeToString()
            with patch.object(r,"CHUNK",chunk):
                prior = r.pack_fresh(raw)
                for method, version in ((r.READ,2),(r.READ,3),(r.ARK+"GetVtxosByIds",3)):
                    op, body = r.encode_reply(method,raw,r.RecentRegistrations(),protocol=version)
                    self.assertEqual((r.fragments(len(prior)),r.fragments(len(body))), (13,12))
                    self.assertEqual(r.unpack_fresh(body,len(raw)), raw)
                    self.assertEqual(r.decode_reply(method,op,body,r.RecentRegistrations(),
                                                    protocol=version), raw)
                    for bad in (body[:-1], body+b"x"):
                        with self.assertRaises(ValueError):
                            r.unpack_fresh(bad,len(raw))

    def test_fresh_streams_cross_a_fragment_boundary(self):
        r = self.relay
        # Keep both compressed fixtures just below the one-fragment limit.
        length = r.CHUNK - 59
        stop = {184: 30, 192: 32, 200: 34, 201: 34, 202: 35, 203: 35}[r.CHUNK]
        part = Random(2).randbytes(length)
        mail, _ = self.mailbox(part+part)
        rates = json.dumps({str(n):round(1+25/n,3) for n in range(1,stop)},separators=(",",":")).encode()
        for body in (mail,rates):
            wrapped = zlib.compress(body,9)
            wire = r.pack_fresh(body)
            self.assertEqual((r.fragments(len(wrapped)),r.fragments(len(wire))),(2,1))
            for frame in (wrapped,wire):
                self.assertEqual(r.unpack_fresh(frame,len(body)),body)
                for bad in (frame[:-1],frame+b"x",frame+frame):
                    with self.assertRaises(ValueError):
                        r.unpack_fresh(bad,len(body))
                with self.assertRaises(ValueError):
                    r.unpack_fresh(frame,len(body)-1)
        op, packed = r.encode_reply(r.READ,mail,r.RecentRegistrations())
        self.assertEqual(r.fragments(len(packed)),1)
        self.assertEqual(r.decode_reply(r.READ,op,packed,r.RecentRegistrations()),mail)

    def test_public_chain_json_bounded_and_only_when_it_saves_fragments(self):
        r = self.relay
        tx = b"/tx/" + b"a"*64
        raw = r.HTTP_OK + b"0"*(r.LIMIT-2)
        for path in (b"/fee-estimates", tx+b"/status", tx+b"/outspend/23"):
            wire = r.pack_chain(path, raw)
            self.assertEqual(wire[0], r.PACKED_RESULT)
            self.assertEqual(r.unpack_chain(path, *wire), raw)
            for plain in (raw[:153], b"\x01\x94"+raw[2:], r.HTTP_OK+Random(1).randbytes(500)):
                self.assertEqual(r.pack_chain(path, plain), (r.RESULT, plain))
            for bad in (wire[1][:-1], wire[1]+b"x", zlib.compress(raw)):
                with self.assertRaises(ValueError):
                    r.unpack_chain(path, r.PACKED_RESULT, bad)
        self.assertEqual(r.pack_chain(tx+b"/raw", raw), (r.RESULT, raw))
        with self.assertRaises(ValueError):
            r.pack_chain(b"/fee-estimates", raw+b"x")

    def test_no_other_compression_context(self):
        for method in set(self.relay.METHODS) - set(self.relay.REGISTRATIONS):
            request = self.relay.encode(method, b"x"*5000, self.meta)
            self.assertEqual(len(request), 5014)
            self.assertFalse(request[0] & self.relay.PACKED)
            with self.assertRaises(ValueError):
                self.relay.decode(bytes([request[0] | self.relay.PACKED])+request[1:])

    def test_post_reference_exact_match_or_fail_closed(self):
        r = self.relay
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        source = sample(2400)
        delivery = b"D"*40 + source[6:2816]
        a.remember(source)
        encoded = r.encode(r.POST, delivery, self.meta, a)
        self.assertLessEqual(len(encoded)+31, 184)
        with self.assertRaises(ValueError):
            r.decode(encoded, b)
        b.remember(source)
        self.assertEqual(r.decode(encoded, b)[1], delivery)
        with self.assertRaises(ValueError):
            r.decode(encoded[:-1]+bytes([encoded[-1]^1]), b)
        changed = delivery+b"x"
        self.assertEqual(r.decode(r.encode(r.POST, changed, self.meta, a))[1], changed)
        for i in range(5):
            b.remember(bytes([i])*1000)
        self.assertLessEqual(len(b.entries), 4)
        with self.assertRaises(ValueError):
            r.decode(encoded, b)

    @patch("arkrelay.RPC_LIMIT", 16 * 1024)
    def test_bounded_decode(self):
        request = self.relay.encode(self.reg, b"r"*5000, self.meta)
        for bad in (request[:-1], request+b"x", request[:14]+b"bad",
                    request[:14]+zlib.compress(b"a"*(self.relay.LIMIT+1))):
            with self.assertRaises(ValueError):
                self.relay.decode(bad)
        with self.assertRaises(ValueError):
            self.relay.encode(self.reg, b"x"*self.relay.LIMIT, self.meta)

    @staticmethod
    def mailbox(payload):
        from vtxocache import Mailbox
        mailbox = Mailbox()
        record = mailbox.messages.add(checkpoint=42)
        record.arkoor.vtxos.append(payload)
        return mailbox.SerializeToString(), record.arkoor.SerializeToString()

    def test_long_repeats_beyond_deflate_window_and_bounded_expansion(self):
        r = self.relay
        history = Random(22).randbytes(47500)
        raw,_ = self.mailbox(history + b"abc" + history)
        recent = r.RecentRegistrations()
        with patch.object(r,"RPC_LIMIT",131072):
            op, wire = r.encode_reply(r.READ,raw,recent,protocol=3)
            self.assertEqual((op,wire[:1]),(r.PACKED_RESULT,b"\x01"))
            self.assertLess(len(wire),len(r.pack_fresh(raw))*0.55)
            self.assertEqual(r.decode_reply(r.READ,op,wire,r.RecentRegistrations(),protocol=3),raw)
            for bad in (wire[:1]+bytes(32)+wire[33:],wire[:-1],wire+b"junk",wire[:12]):
                with self.assertRaises(ValueError):
                    r.unpack_fresh(bad,131072)
            with self.assertRaises(ValueError):
                r.unpack_fresh(wire,len(raw)-1)
            with self.assertRaises(ValueError):
                r.unpack_fresh(wire,r.LIMIT)
            noise,_ = self.mailbox(Random(32).randbytes(96000))
            self.assertEqual(r.encode_reply(r.READ,noise,recent,protocol=3),(r.RESULT,noise))

    def test_large_reordered_proofs_use_one_packet_with_full_digest(self):
        from vtxocache import Mailbox,Outputs
        r = self.relay
        for n in (17,21,32,64):
            parts = [Random(i).randbytes(96000//n) for i in range(n)]
            mail = Mailbox()
            mail.messages.add(checkpoint=7).arkoor.vtxos.extend(parts)
            a,b = r.RecentRegistrations(),r.RecentRegistrations()
            for recent in (a,b):
                self.assertTrue(recent.incoming.remember(mail.SerializeToString()))
            raw = Outputs(vtxos=parts[::-1]).SerializeToString()
            self.assertIsNone(a.incoming.reference(raw))
            with patch.object(r,"RPC_LIMIT",131072):
                wire=r.encode(self.reg,raw,self.meta,a,protocol=3,compact=True)
                self.assertEqual(len(wire),34+n)
                self.assertEqual(r.fragments(len(wire)),1)
                self.assertEqual(r.decode(wire,b,protocol=3)[1],raw)
                for bad in (wire[:-1],wire[:-1]+wire[-2:-1],wire[:2]+bytes(32)+wire[34:]):
                    with self.assertRaises(ValueError):
                        r.decode(bad,b,protocol=3)
                with self.assertRaises(ValueError):
                    r.decode(wire,b,protocol=2)
                with self.assertRaises(ValueError):
                    r.decode(wire,r.RecentRegistrations(),protocol=3)

    def test_cold_long_registration_uses_bounded_lzma_only_for_outputs(self):
        from vtxocache import Outputs
        r = self.relay
        gen = Random(49)
        common = gen.randbytes(38000)
        payload = Outputs(vtxos=[common+gen.randbytes(500) for _ in range(2)]).SerializeToString()
        with patch.object(r,"RPC_LIMIT",131072):
            wire = r.encode(self.reg,payload,self.meta,protocol=3,compact=True)
            self.assertEqual(wire[2],1)
            self.assertLess(len(wire),40000)
            self.assertEqual(r.decode(wire,protocol=3)[1],payload)
            with self.assertRaises(ValueError):
                r.decode(wire,protocol=2)
            with self.assertRaises(ValueError):
                r.decode(wire[:2]+r.pack_fresh_outputs(common*2),protocol=3)

    def test_large_registration_deflate_requires_canonical_outputs(self):
        from vtxocache import Outputs
        r = self.relay
        agent = self.meta["x-user-agent"].encode()
        with patch.object(r,"RPC_LIMIT",131072):
            raw = bytes(r.RPC_LIMIT+1)
            wire = (r.META.pack(r.METHOD_CODE[self.reg]|r.PACKED,6,len(agent))
                    + agent + zlib.compress(raw))
            with self.assertRaisesRegex(ValueError,"Expected registered outputs"):
                r.decode(wire,protocol=3)
            too_noisy = Outputs(vtxos=[Random(114).randbytes(140000)]).SerializeToString()
            with self.assertRaises(r.RequestTooLarge):
                r.encode(self.reg,too_noisy,self.meta,protocol=3)

    def test_long_range_registration_and_mailbox_restore_exact_bytes(self):
        r = self.relay
        gen = Random(77)
        shared = gen.randbytes(38000)
        _,old = self.mailbox(shared+gen.randbytes(500))
        raw,new = self.mailbox(shared+gen.randbytes(500))
        a,b = r.RecentRegistrations(), r.RecentRegistrations()
        a.remember(old)
        b.remember(old)
        with patch.object(r,"RPC_LIMIT",131072):
            wire = r.encode(self.reg,new,self.meta,a,protocol=3,compact=True)
            self.assertEqual(wire[0],r.METHOD_CODE[self.reg]|r.RANGE_DELTA)
            self.assertLess(len(wire),600)
            self.assertEqual(r.decode(wire,b,protocol=3)[1],new)
            with self.assertRaises(ValueError):
                r.decode(wire,r.RecentRegistrations(),protocol=3)
            with self.assertRaises(ValueError):
                r.decode(wire,b,protocol=2)
            op,response = r.encode_reply(r.READ,raw,b,protocol=3,mailbox_sources=b.mailbox_sources())
            self.assertEqual(op,r.FRESH_RESULT)
            self.assertLess(len(response),620)
            self.assertEqual(r.decode_reply(r.READ,op,response,a,protocol=3,
                                             mailbox_sources=a.mailbox_sources()),raw)
            with self.assertRaises(ValueError):
                r.decode_reply(r.READ,op,response,a,protocol=3,mailbox_sources={})
            head = response[:1+r.HASHES.size]
            for bad in (response[:-1],response+b"x",head+r.RANGE.pack(0,0),
                        head+r.RANGE.pack(0,131073),head+r.RANGE.pack(len(old),64),
                        head+r.RANGE.pack(r.LITERAL,200),head+r.RANGE.pack(0,1),
                        head+r.RANGE.pack(0,19000),head+r.RANGE.pack(r.LITERAL,1)*2):
                with self.assertRaises(ValueError):
                    r.restore_ranges(bad,a.mailbox_sources(),r.RPC_LIMIT)
            with patch.object(r.time,"monotonic",return_value=10**12):
                with self.assertRaises(ValueError):
                    r.decode(wire,b,protocol=3)

    def test_range_anchor_and_restored_message_have_independent_minimums(self):
        r = self.relay
        _, source = self.mailbox(Random(89).randbytes(500))
        key = r.hashlib.sha256(source).digest()
        sources = {key: (r.time.monotonic(), source)}
        raw = source[:256]
        hashes = r.HASHES.pack(key, r.hashlib.sha256(raw).digest())
        patch_bytes = r.RANGE.pack(0, len(raw))
        for tag in (r.RANGE_HEADER, r.RANGE_FINE, r.RANGE_PACKED):
            stream = zlib.compress(patch_bytes, wbits=-15) if tag == r.RANGE_PACKED else patch_bytes
            wire = tag + hashes + stream
            for minimum in (len(raw), r.LIMIT):
                with self.assertRaises(ValueError):
                    r.restore_ranges(wire, sources, r.LIMIT, minimum=minimum)
            self.assertEqual(r.restore_ranges(wire, sources, r.LIMIT, minimum=r.CHUNK), raw)

    def test_large_proof_source_survives_slow_radio_transfer(self):
        r = self.relay
        gen = Random(104)
        common = gen.randbytes(38000)
        _,old = self.mailbox(common+gen.randbytes(500))
        _,new = self.mailbox(common+gen.randbytes(500))
        a,b = r.RecentRegistrations(),r.RecentRegistrations()
        with patch.object(r,"RPC_LIMIT",131072):
            with patch.object(r.time,"monotonic",return_value=10000):
                a.remember(old)
                b.remember(old)
            with patch.object(r.time,"monotonic",return_value=10800):
                wire = r.encode(self.reg,new,self.meta,a,protocol=3)
            self.assertEqual(wire[0],r.METHOD_CODE[self.reg]|r.RANGE_DELTA)
            with patch.object(r.time,"monotonic",return_value=11900):
                self.assertEqual(r.decode(wire,b,protocol=3)[1],new)
            with patch.object(r.time,"monotonic",return_value=12500):
                with self.assertRaises(ValueError):
                    r.decode(wire,b,protocol=3)

    def test_large_incoming_reference_survives_human_review(self):
        r = self.relay
        mail,outputs = self.mailbox(Random(105).randbytes(38000))
        sender,receiver = r.RecentRegistrations(),r.RecentRegistrations()
        with patch.object(r,"RPC_LIMIT",131072):
            with patch.object(r.time,"monotonic",return_value=10000):
                sender.incoming.remember(mail)
                receiver.incoming.remember(mail)
            with patch.object(r.time,"monotonic",return_value=10800):
                wire = r.encode(self.reg,outputs,self.meta,sender,protocol=3)
            self.assertEqual(wire[0],r.METHOD_CODE[self.reg]|r.REFERENCE)
            with patch.object(r.time,"monotonic",return_value=11900):
                self.assertEqual(r.decode(wire,receiver,protocol=3)[1],outputs)

    @patch("arkrelay.RPC_LIMIT", 16 * 1024)
    def test_large_incoming_proofs_can_form_one_bounded_source(self):
        r = self.relay
        recent = r.RecentRegistrations()
        first,one = self.mailbox(Random(107).randbytes(25000))
        second,two = self.mailbox(Random(108).randbytes(25000))
        recent.incoming.remember(first)
        recent.incoming.remember(second)
        self.assertEqual(len(recent.sources()),2)
        with patch.object(r,"RPC_LIMIT",131072):
            sources = recent.sources()
            self.assertIn(one+two,[source for _,source in sources.values()])

    def test_repeated_patch_literals_use_bounded_independent_stream(self):
        import hashlib
        from vtxocache import Outputs
        r = self.relay
        body = Random(109).randbytes(80000)
        old = Outputs(vtxos=[body]).SerializeToString()
        new = Outputs(vtxos=[body[:40000]+b"z"*10000+body[40000:]]).SerializeToString()
        sources = {hashlib.sha256(old).digest():(10000,old)}
        with patch.object(r,"RPC_LIMIT",131072),patch.object(r.time,"monotonic",return_value=10010):
            encoded = r.large_delta(new,sources)
            plain = r.RANGE_HEADER+r.HASHES.pack(hashlib.sha256(old).digest(),hashlib.sha256(new).digest())+r.range_patch(new,old)
            self.assertTrue(encoded.startswith(r.RANGE_PACKED))
            self.assertLess(r.fragments(len(encoded)),r.fragments(len(plain)))
            self.assertEqual(r.restore_ranges(encoded,sources,r.RPC_LIMIT),new)
            for bad in (encoded[:-1],encoded+b"x",encoded[:65]+b"\xff"*20):
                with self.assertRaises(ValueError):
                    r.restore_ranges(bad,sources,r.RPC_LIMIT)
            bomb = r.RANGE_PACKED+encoded[1:65]+zlib.compress(bytes(2*r.RPC_LIMIT),9,wbits=-15)
            with self.assertRaises(ValueError):
                r.restore_ranges(bomb,sources,r.RPC_LIMIT)
            mail = r.Mailbox()
            mail.messages.add(checkpoint=7).arkoor.vtxos.append(body[:40000]+b"z"*10000+body[40000:])
            raw = mail.SerializeToString()
            op,wire = r.encode_reply(r.READ,raw,r.RecentRegistrations(),protocol=3,mailbox_sources=sources)
            self.assertEqual(op,r.FRESH_RESULT)
            self.assertTrue(wire.startswith(r.RANGE_PACKED))
            self.assertEqual(r.decode_reply(r.READ,op,wire,r.RecentRegistrations(),protocol=3,
                                            mailbox_sources=sources),raw)

    def test_match_extension_near_and_beyond_probe_boundaries(self):
        r = self.relay
        for left in (0, 1, 15, 16, 17, 128):
            for right in (0, 1, 31, 32, 33, 512):
                shared = b"a"*left + bytes(range(32)) + b"b"*right
                for prefix, suffix in ((b"", b""), (b"x"*180, b"x"*600)):
                    data = prefix + shared + suffix
                    base = b"y"*190 + shared + b"y"*605
                    self.assertEqual(r.extend_match(data, base, 190+left, len(prefix)+left),
                                     (len(prefix), len(prefix)+len(shared)))

    def test_large_source_half_step_uses_existing_range_decoder(self):
        import hashlib
        from sweep_round2 import fixture
        r = self.relay
        raw,(source,) = fixture("large",500009)
        with patch.object(r,"RPC_LIMIT",131072), patch.object(r,"CHUNK",211):
            sources = {hashlib.sha256(source).digest():(r.time.monotonic(),source)}
            aligned = r.large_delta(raw,sources)
            wire = r.mailbox_range_delta(raw,sources)
            self.assertLess(r.fragments(len(wire)),r.fragments(len(aligned)))
            self.assertEqual(r.restore_ranges(wire,sources,r.raw_limit()),raw)
            with self.assertRaises(ValueError):
                r.range_patch(raw,bytes(262145),stride=32,half_step=True)

    def test_sparse_mailbox_search_uses_spare_index_capacity(self):
        import hashlib
        from day_sweep import fixture
        r = self.relay
        # The shared span starts between 16-byte probes. Keep the old
        # spacing above 128 KiB so the index never exceeds 16,384 entries.
        source = Random(91).randbytes(131073)
        span = source[8:40]
        for size, offset in ((131072, 8), (131073, r.LITERAL)):
            patch_bytes = r.range_patch(span, source[:size], stride=32, half_step=True)
            self.assertEqual(r.RANGE.unpack_from(patch_bytes), (offset, 32))

        raw, (source,) = fixture("scattered", 1370001)
        with patch.object(r, "RPC_LIMIT", 131072), patch.object(r, "CHUNK", 211):
            sources = {hashlib.sha256(source).digest(): (r.time.monotonic(), source)}
            wire = r.mailbox_range_delta(raw, sources)
            # The 16-byte search needed 62 fragments for this fixture.
            self.assertLess(r.fragments(len(wire)), 62)
            self.assertEqual(r.restore_ranges(wire, sources, r.raw_limit()), raw)

    def test_reverse_search_preserves_existing_ranges_and_hashes(self):
        import hashlib
        from day_sweep import fixture
        r = self.relay
        raw, (source,) = fixture("scattered", 1799000)
        with patch.object(r, "RPC_LIMIT", 131072), patch.object(r, "CHUNK", 211):
            sources = {hashlib.sha256(source).digest(): (r.time.monotonic(), source)}
            with patch.object(r, "fill_literal_gaps", return_value=None):
                prior = r.mailbox_range_delta(raw, sources)
            wire = r.mailbox_range_delta(raw, sources)
            self.assertEqual(wire[1:65], prior[1:65])
            self.assertLess(r.fragments(len(wire)), r.fragments(len(prior)))
            self.assertEqual(r.restore_ranges(wire, sources, r.raw_limit()), raw)
            with self.assertRaises(ValueError):
                r.restore_ranges(wire, {}, r.raw_limit())

    def test_filtered_mailbox_patch_requires_a_whole_fragment_win(self):
        import hashlib
        from day_sweep import fixture
        r = self.relay
        with patch.object(r, "RPC_LIMIT", 131072), patch.object(r, "CHUNK", 211):
            for family, seed, win in (("large", 98123009, True), ("large", 98123089, False)):
                raw, (source,) = fixture(family, seed)
                sources = {hashlib.sha256(source).digest(): (r.time.monotonic(), source)}
                with patch.object(zlib, "Z_FILTERED", zlib.Z_DEFAULT_STRATEGY):
                    plain = r.mailbox_range_delta(raw, sources)
                wire = r.mailbox_range_delta(raw, sources)
                if win:
                    self.assertLess(r.fragments(len(wire)), r.fragments(len(plain)))
                    self.assertEqual(wire[:65], plain[:65])
                else:
                    self.assertEqual(wire, plain)
                self.assertEqual(r.restore_ranges(wire, sources, r.raw_limit()), raw)

    def test_reverse_search_respects_gap_edges_and_size_limits(self):
        r = self.relay
        source = Random(10).randbytes(1000)
        def literal(data):
            return r.RANGE.pack(r.LITERAL, len(data))+data
        left = literal(source[19:51])
        middle = r.RANGE.pack(64, 52)
        right = literal(b"x"+source[710:742]+b"y")
        self.assertIsNone(r.fill_literal_gaps(left+middle, source))
        self.assertIsNone(r.fill_literal_gaps(bytes(65545), source))
        self.assertIsNone(r.fill_literal_gaps(left+middle+right, bytes(262145)))
        refined = r.fill_literal_gaps(left+middle+right, source)
        self.assertEqual(refined, r.RANGE.pack(19, 32)+middle+literal(b"x")+
                         r.RANGE.pack(710, 32)+literal(b"y"))
        # Skip rebuilding and recompressing an unchanged patch.
        self.assertIsNone(r.fill_literal_gaps(left+middle+right, bytes(500)))

    def test_combined_winner_does_not_hide_dense_slot(self):
        from overnight import fixture
        r = self.relay
        with patch.object(r,"RPC_LIMIT",131072), patch.object(r,"CHUNK",211):
            for family,seed in (("striped",80018),("reorder",80004)):
                raw,entries = fixture(family,seed)
                cache = r.RecentRegistrations()
                cache.store = object()
                for entry in entries:
                    cache.remember(entry,persist=False)
                real = cache.mailbox_sources()
                sources = cache.range_sources(real)
                aligned = r.large_delta(raw,sources)
                self.assertNotIn(aligned[1:33],real)
                result = r.mailbox_range_delta(raw,sources)
                self.assertIn(result[1:33],real)
                self.assertLess(r.fragments(len(result)),r.fragments(len(aligned)))
                self.assertEqual(r.restore_ranges(result,sources,r.raw_limit()),raw)

    def test_dense_mailbox_search_saves_fragments_without_a_new_wire_format(self):
        import hashlib
        r = self.relay
        rng = Random(771)
        blocks = [rng.randbytes(rng.randrange(32,56)) for _ in range(720)]
        _, old = self.mailbox(b"".join(blocks))
        raw, _ = self.mailbox(b"".join(b+rng.randbytes(1) for b in blocks))
        sources = {hashlib.sha256(old).digest():(10000,old)}
        with patch.object(r,"RPC_LIMIT",131072), patch.object(r,"CHUNK",211), \
                patch.object(r.time,"monotonic",return_value=10010):
            before = r.large_delta(raw,sources)
            op, wire = r.encode_reply(r.READ,raw,r.RecentRegistrations(),protocol=3,mailbox_sources=sources)
            self.assertEqual(op,r.FRESH_RESULT)
            self.assertLess(r.fragments(len(wire)),r.fragments(len(before)))
            print("Dense mailbox bytes",len(before),len(wire),"fragments",
                  r.fragments(len(before)),r.fragments(len(wire)))
            self.assertEqual(r.decode_reply(r.READ,op,wire,r.RecentRegistrations(),
                                            protocol=3,mailbox_sources=sources),raw)
            self.assertEqual(r.mailbox_range_delta(old,sources),r.large_delta(old,sources))
            self.assertIsNone(r.mailbox_range_delta(raw,{}))
            with self.assertRaises(ValueError):
                r.range_patch(raw,bytes(65537),stride=32,dense=True)

    def test_fine_proof_anchors_recover_short_misaligned_matches(self):
        import hashlib
        from vtxocache import Outputs
        r = self.relay
        gen = Random(110)
        pieces = [gen.randbytes(58) for _ in range(1000)]
        old = Outputs(vtxos=pieces).SerializeToString()
        new = Outputs(vtxos=pieces[::-1]).SerializeToString()
        sources = {hashlib.sha256(old).digest():(10000,old)}
        with patch.object(r,"RPC_LIMIT",131072),patch.object(r.time,"monotonic",return_value=10010):
            old_patch = r.RANGE_HEADER+r.HASHES.pack(hashlib.sha256(old).digest(),hashlib.sha256(new).digest())+r.range_patch(new,old)
            encoded = r.large_delta(new,sources)
            self.assertTrue(encoded.startswith((r.RANGE_FINE,r.RANGE_PACKED)))
            self.assertLess(r.fragments(len(encoded)),r.fragments(len(old_patch)))
            self.assertEqual(r.restore_ranges(encoded,sources,r.RPC_LIMIT),new)

    def test_large_cosign_and_delivery_without_exact_reference_use_fresh_stream(self):
        r = self.relay
        gen = Random(106)
        shared = gen.randbytes(38000)
        raw = shared+gen.randbytes(500)+shared+gen.randbytes(500)
        with patch.object(r,"RPC_LIMIT",131072):
            for method in r.FRESH_REQUESTS:
                with self.subTest(method=method):
                    wire = r.encode(method,raw,self.meta,r.RecentRegistrations(),protocol=3)
                    self.assertEqual(wire[0],r.METHOD_CODE[method]|r.PACKED)
                    self.assertLess(r.fragments(len(wire)),r.fragments(len(raw)))
                    self.assertEqual(r.decode(wire,protocol=3)[1],raw)
                    with self.assertRaises(ValueError):
                        r.decode(wire,protocol=2)
                    if wire[14] == 1:
                        broken = wire[:15]+bytes([wire[15]^1])+wire[16:]
                        with self.assertRaises(ValueError):
                            r.decode(broken,protocol=3)

    def test_changed_large_delivery_reuses_only_registered_proof_bytes(self):
        from vtxocache import Outputs
        r = self.relay
        gen = Random(111)
        shared = gen.randbytes(38000)
        old = Outputs(vtxos=[shared+gen.randbytes(500)]).SerializeToString()
        changed = b"m"*40+Outputs(vtxos=[shared+gen.randbytes(500)]).SerializeToString()
        sender,receiver = r.RecentRegistrations(),r.RecentRegistrations()
        sender.remember(old)
        receiver.remember(old)
        with patch.object(r,"RPC_LIMIT",131072):
            wire = r.encode(r.POST,changed,self.meta,sender,protocol=3)
            self.assertEqual(wire[0],r.METHOD_CODE[r.POST]|r.RANGE_DELTA)
            self.assertLess(r.fragments(len(wire)),r.fragments(len(changed)))
            self.assertEqual(r.decode(wire,receiver,protocol=3)[1],changed)
            with self.assertRaises(ValueError):
                r.decode(wire,r.RecentRegistrations(),protocol=3)
            with self.assertRaises(ValueError):
                r.decode(wire,receiver,protocol=2)

    def test_large_cosign_reuses_exact_registered_proof_ranges(self):
        from vtxocache import Outputs
        r = self.relay
        proof = Outputs(vtxos=[Random(115).randbytes(96000)]).SerializeToString()
        raw = bytes(80) + proof + bytes(range(109))
        sender,receiver = r.RecentRegistrations(),r.RecentRegistrations()
        sender.remember(proof)
        receiver.remember(proof)
        method = r.ARK+"RequestArkoorCosign"
        with patch.object(r,"RPC_LIMIT",131072):
            wire = r.encode(method,raw,self.meta,sender,protocol=3)
            self.assertEqual(wire[0],r.METHOD_CODE[method]|r.RANGE_DELTA)
            self.assertLessEqual(r.fragments(len(wire)),2)
            self.assertEqual(r.decode(wire,receiver,protocol=3)[1],raw)
            with self.assertRaises(ValueError):
                r.decode(wire,r.RecentRegistrations(),protocol=3)
            with self.assertRaises(ValueError):
                r.decode(wire,receiver,protocol=2)

    def test_small_cosign_reuses_a_registered_output_subset(self):
        from vtxocache import Outputs
        r = self.relay
        gen = Random(116)
        source = Outputs(vtxos=[gen.randbytes(4500),gen.randbytes(4500)]).SerializeToString()
        cosign = bytes(80) + source[11:4511] + gen.randbytes(279)
        sender,receiver = r.RecentRegistrations(),r.RecentRegistrations()
        sender.remember(source)
        receiver.remember(source)
        method = r.ARK+"RequestArkoorCosign"
        with patch.object(r,"RPC_LIMIT",131072):
            wire = r.encode(method,cosign,self.meta,sender,protocol=3)
            self.assertEqual(wire[0],r.METHOD_CODE[method]|r.RANGE_DELTA)
            self.assertLess(r.fragments(len(wire)),r.fragments(len(cosign)))
            self.assertEqual(r.decode(wire,receiver,protocol=3)[1],cosign)
            with self.assertRaises(ValueError):
                r.decode(wire,r.RecentRegistrations(),protocol=3)
            with self.assertRaises(ValueError):
                r.decode(wire,receiver,protocol=2)

    def test_upstream_mailbox_over_radio_cap_compresses_and_registers_exactly(self):
        from vtxocache import Outputs
        r = self.relay
        gen = Random(112)
        common = gen.randbytes(6000)
        parts = [common+gen.randbytes(120) for _ in range(23)]
        mail = r.Mailbox()
        mail.messages.add(checkpoint=8).arkoor.vtxos.extend(parts)
        raw = mail.SerializeToString()
        output = Outputs(vtxos=parts).SerializeToString()
        with patch.object(r,"RPC_LIMIT",131072):
            self.assertGreater(len(raw),r.RPC_LIMIT)
            self.assertLess(len(raw),r.raw_limit())
            op,wire = r.encode_reply(r.READ,raw,r.RecentRegistrations(),protocol=3)
            self.assertEqual(op,r.PACKED_RESULT)
            self.assertLess(len(wire),r.RPC_LIMIT)
            a,b = r.RecentRegistrations(),r.RecentRegistrations()
            self.assertEqual(r.decode_reply(r.READ,op,wire,a,protocol=3),raw)
            self.assertEqual(r.decode_reply(r.READ,op,wire,b,protocol=3),raw)
            request = r.encode(self.reg,output,self.meta,a,protocol=3)
            self.assertEqual(r.fragments(len(request)),1)
            self.assertEqual(r.decode(request,b,protocol=3)[1],output)

    def test_incompressible_large_mailbox_fails_before_radio_write(self):
        r = self.relay
        mail = r.Mailbox()
        mail.messages.add(checkpoint=8).arkoor.vtxos.append(Random(113).randbytes(140000))
        recent = r.RecentRegistrations()
        for i in range(4):
            recent.incoming.remember(self.mailbox(bytes([i])*250)[0])
        before = list(recent.incoming.entries.items())
        with patch.object(r,"RPC_LIMIT",131072):
            for mixed in (False, True):
                if mixed:
                    mail.messages.add(checkpoint=9, round_notice=b"notice")
                with self.subTest(mixed=mixed):
                    with self.assertRaises(r.RequestTooLarge):
                        r.encode_reply(r.READ,mail.SerializeToString(),recent,protocol=3)
                    self.assertEqual(list(recent.incoming.entries.items()), before)

    def test_large_payment_limits_and_wide_delivery(self):
        r = self.relay
        recent = r.RecentRegistrations()
        source = Random(123).randbytes(96000)
        with patch.object(r, "RPC_LIMIT", 131072):
            recent.remember(source)
            delivery = b"m"*40+source
            encoded = r.encode(r.POST,delivery,self.meta,recent,protocol=3)
            self.assertEqual(r.fragments(len(encoded)),1)
            self.assertEqual(r.decode(encoded,recent,protocol=3)[1],delivery)
            with self.assertRaises(ValueError):
                r.decode(encoded[:-1]+bytes([encoded[-1]^1]),recent,protocol=3)
            for method in (r.READ,r.ARK+"Handshake",r.ROUND_STATUS):
                with self.assertRaises(ValueError):
                    r.encode(method,source,self.meta,recent)
            with self.assertRaises(ValueError):
                r.encode_reply(r.ARK+"Handshake",source,recent)
            with self.assertRaises(ValueError):
                r.encode_reply(r.READ,bytes(131073),recent)
            with self.assertRaises(ValueError):
                r.decode_reply(r.READ,r.PACKED_RESULT,r.pack_fresh(bytes(131073)),recent)
            with self.assertRaises(ValueError):
                r.decode(r.encode(r.READ,b"read",self.meta)+source,recent)
            with self.assertRaises(ValueError):
                r.encode(self.reg,bytes(131073),self.meta,recent)

    @patch("arkrelay.RPC_LIMIT", 131072)
    def test_large_mixed_registration_skips_long_codec_only_on_a_hit(self):
        from vtxocache import Outputs
        r = self.relay
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        first, second = (Random(seed).randbytes(19000) for seed in (45, 46))
        for cache in (a, b):
            cache.incoming.remember(self.mailbox(first)[0])
            cache.remember(Outputs(vtxos=[second]).SerializeToString())
        raw = Outputs(vtxos=[first, second]).SerializeToString()
        with patch.object(r.lzma, "compress", wraps=r.lzma.compress) as slow:
            wire = r.compact_rpc(r.encode(self.reg, raw, self.meta, a, protocol=3, compact=True))
            slow.assert_not_called()
            self.assertEqual(wire[0], r.METHOD_CODE[self.reg] | r.MIXED_REFERENCE)
            self.assertEqual(len(wire), 36)
            self.assertEqual(r.decode_call(wire, b, protocol=3)[1], raw)
            changed = raw[:-1]+bytes([raw[-1]^1])
            other = r.encode(self.reg, changed, self.meta, a, protocol=3)
            self.assertTrue(slow.called)
            self.assertEqual(r.decode(other, b, protocol=3)[1], changed)

    def test_mixed_selectors_round_trip_and_reject_stale_or_changed_context(self):
        from itertools import permutations
        from vtxocache import Outputs
        r = self.relay
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        parts = [Random(i).randbytes(640) for i in range(8)]
        for cache in (a, b):
            for item in parts[:4]:
                cache.incoming.remember(self.mailbox(item)[0])
            for item in parts[4:]:
                cache.remember(Outputs(vtxos=[item]).SerializeToString())
        for method in r.REGISTRATIONS:
            for left, right in permutations(range(8), 2):
                if left < 4 and right < 4:
                    continue
                raw = Outputs(vtxos=[parts[left],parts[right]]).SerializeToString()
                wire = r.compact_rpc(r.encode(method,raw,self.meta,a,protocol=3))
                self.assertEqual(len(wire),36)
                self.assertEqual(wire[0], r.METHOD_CODE[method] | r.MIXED_REFERENCE)
                self.assertEqual(r.decode_call(wire,b,protocol=3)[:2],(method,raw))
                with self.assertRaises(ValueError):
                    r.decode(wire,b,protocol=2)
        raw = Outputs(vtxos=[parts[0],parts[4]]).SerializeToString()
        wire = r.compact_rpc(r.encode(self.reg,raw,self.meta,a,protocol=3))
        legacy = r.compact_rpc(r.encode(self.reg,raw,self.meta,a,protocol=2))
        self.assertEqual(r.decode(legacy,b)[1],raw)
        self.assertGreater(r.fragments(len(legacy)),1)
        for bad in (wire[:-2], wire[:-1]+wire[-2:-1], wire[:-2]+wire[-2:][::-1],
                    wire[:2]+bytes(32)+wire[-2:],
                    bytes([r.METHOD_CODE[r.POST]|r.MIXED_REFERENCE])+wire[1:]):
            with self.assertRaises(ValueError):
                r.decode(bad,b,protocol=3)
        with patch("arkrelay.time.monotonic",return_value=10**12):
            with self.assertRaises(ValueError):
                r.decode(wire,b,protocol=3)
        b.remember(Outputs(vtxos=[b"new"]).SerializeToString())
        with self.assertRaises(ValueError):
            r.decode(wire,b,protocol=3)

    def test_mixed_form_keeps_all_original_mailbox_indices(self):
        from vtxocache import Mailbox, Outputs
        r = self.relay
        cache = r.RecentRegistrations()
        parts = [Random(i).randbytes(220) for i in range(64)]
        mail = Mailbox()
        mail.messages.add(checkpoint=1).arkoor.vtxos.extend(parts)
        self.assertTrue(cache.incoming.remember(mail.SerializeToString()))
        raw = Outputs(vtxos=[parts[63],parts[32]]).SerializeToString()
        wire = r.encode(self.reg,raw,self.meta,cache,protocol=3)
        self.assertEqual(wire[-2:],bytes([63,32]))
        self.assertEqual(r.decode(wire,cache,protocol=2)[1],raw)

    def test_receive_then_register_with_exact_reference(self):
        r = self.relay
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        data = Random(3).randbytes(2500)
        reply, registration = self.mailbox(data+data[:512])
        op, wire = r.encode_reply(r.READ, reply, b)
        self.assertEqual(op, r.PACKED_RESULT)
        self.assertLess(r.fragments(len(wire)), r.fragments(len(reply)))
        self.assertEqual(r.decode_reply(r.READ, op, wire, a), reply)
        request = r.encode(self.reg, registration, self.meta, a)
        self.assertEqual(len(request), 46)
        self.assertEqual(r.fragments(len(request)), 1)
        self.assertEqual(r.decode(request, b)[1], registration)
        self.assertEqual(r.decode(r.encode(self.reg, registration+b"x", self.meta, a))[1],
                         registration+b"x")
        with self.assertRaises(ValueError):
            r.decode(request, r.RecentRegistrations())
        with self.assertRaises(ValueError):
            r.decode(request[:-1]+bytes([request[-1]^1]), b)
        with self.assertRaises(ValueError):
            r.decode(bytes([request[0] | r.PACKED])+request[1:], b)
        with patch("vtxocache.time.monotonic", return_value=10**12):
            self.assertIsNone(a.incoming.reference(registration))
            with self.assertRaises(ValueError):
                r.decode(request, b)

    @staticmethod
    def related_outputs(suffix=b""):
        from vtxocache import Outputs
        # Use two synthetic outputs with 3 KiB of shared history.
        gen = Random(50)
        history = gen.randbytes(2304)
        shared = history + history[:768]
        before = gen.randbytes(96) + shared + gen.randbytes(224)
        after = gen.randbytes(128) + shared + gen.randbytes(448) + suffix
        return tuple(Outputs(vtxos=[p]).SerializeToString() for p in (before, after))

    def test_mailbox_hint_requires_spare_room_and_matching_registration_history(self):
        r = self.relay
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        old, new = self.related_outputs()
        query = r.encode(r.READ, bytes(128), self.meta, compact=True)
        self.assertEqual(r.conditional_mailbox(query, a), (query, None))
        a.remember(old)
        request, sources = r.conditional_mailbox(query, a)
        self.assertEqual(len(request), len(query)+8)
        self.assertEqual(r.open_mailbox_request(request, b), (query, None))
        b.remember(new)
        self.assertEqual(r.open_mailbox_request(request, b), (query, None))
        a.remember(new)
        b.remember(old)
        request, sources = r.conditional_mailbox(query, a)
        original, matched = r.open_mailbox_request(request, b)
        self.assertEqual((original, matched.keys()), (query, sources.keys()))
        self.assertEqual(r.decode(original)[1], bytes(128))
        with self.assertRaises(ValueError):
            r.open_mailbox_request(request[:8], b)
        with self.assertRaises(ValueError):
            r.decode(request)
        for other in (query+bytes(r.CHUNK-31-len(query)), r.encode(r.READ, bytes(128), self.meta)):
            self.assertEqual(r.conditional_mailbox(other, a), (other, None))
        with patch.object(r.time, "monotonic", return_value=10**12):
            self.assertEqual(r.conditional_mailbox(query, a), (query, None))
            self.assertEqual(r.open_mailbox_request(request, b), (query, None))

    def test_mailbox_delta_validates_envelope_and_frozen_source_before_caching(self):
        from vtxocache import Mailbox
        r = self.relay
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        old, new = self.related_outputs()
        a.remember(old)
        b.remember(old)
        box = Mailbox(have_more=True)
        box.messages.add(checkpoint=2**64-1).arkoor.ParseFromString(new)
        raw = box.SerializeToString()
        sources = a.mailbox_sources()
        op, data = r.encode_reply(r.READ, raw, b, protocol=3, mailbox_sources=b.mailbox_sources())
        self.assertEqual(op, r.FRESH_RESULT)
        def decode(body, bases=sources, version=3):
            return r.decode_reply(r.READ, op, body, a, protocol=version, mailbox_sources=bases)
        for broken in (data[:3], data[:-1], data+b"x", b"\x02"+data[1:], data[:1]+b"\x02"+data[2:],
                       *(data[:i]+bytes([data[i]^1])+data[i+1:] for i in (1, 8, 10, 42, 75))):
            with self.assertRaises(ValueError):
                decode(broken)
        with self.assertRaises(ValueError):
            decode(data, None)
        with self.assertRaises(ValueError):
            decode(data, version=2)
        with patch.object(r.time, "monotonic", return_value=10**12), self.assertRaises(ValueError):
            decode(data)
        self.assertFalse(a.incoming.entries)
        for seed in range(4):
            a.remember(self.mailbox(Random(seed).randbytes(400))[1])
        with self.assertRaises(ValueError):
            decode(data, a.mailbox_sources())
        self.assertEqual(decode(data), raw)
        self.assertEqual([item for _,item in a.incoming.entries.values()], [new])
        request = r.encode(self.reg, new, self.meta, a)
        self.assertEqual(r.decode(request, b)[1], new)

    @staticmethod
    def mailbox_batch(count, checkpoint=100, tail=210):
        from vtxocache import Mailbox, Outputs
        batch = Mailbox(have_more=True)
        history = []
        for i in range(count):
            shared = Random(301+i).randbytes(2100)
            history.append(Outputs(vtxos=[shared]).SerializeToString())
            batch.messages.add(checkpoint=checkpoint+i).arkoor.vtxos.append(
                shared+Random(i).randbytes(tail))
        return history, batch.SerializeToString()

    def test_compact_mailbox_checkpoint_width_and_negotiation(self):
        r = self.relay
        for checkpoint in (0, 1, 255, 256, 65536, 2**64-1):
            history, raw = self.mailbox_batch(1,checkpoint)
            b = r.RecentRegistrations()
            b.remember(history[0])
            opts = dict(protocol=3, mailbox_sources=b.mailbox_sources())
            op, old = r.encode_reply(r.READ,raw,b,**opts)
            current, data = r.encode_reply(r.READ,raw,b,**opts,compact=True)
            self.assertEqual((op,current),(r.FRESH_RESULT,r.FRESH_RESULT))
            self.assertEqual(len(old)-len(data),51-max(1,(checkpoint.bit_length()+7)//8))
            for body in (old, data):
                self.assertEqual(r.decode_reply(r.READ,op,body,r.RecentRegistrations(),
                                                **opts,compact=True),raw)
            a = r.RecentRegistrations()
            with self.assertRaises(ValueError):
                r.decode_reply(r.READ,op,data,a,**opts)
            for bad in (data[:2],data[:-1],data+b"x",b"\x11\0"+data[1:],
                        *(data[:i]+bytes([data[i]^1])+data[i+1:] for i in (0,1,10,25))):
                with self.assertRaises(ValueError):
                    r.decode_reply(r.READ,op,bad,a,**opts,compact=True)
            self.assertFalse(a.incoming.entries)

    def test_compact_batch_preserves_order_and_binds_frozen_history(self):
        r = self.relay
        for size in (2,3,4):
            history, raw = self.mailbox_batch(size)
            a,b = r.RecentRegistrations(),r.RecentRegistrations()
            for item in history:
                b.remember(item)
            for item in reversed(history):
                a.remember(item)
            def send(compact):
                return r.encode_reply(r.READ,raw,b,protocol=3,mailbox_sources=b.mailbox_sources(),
                                      compact=compact)
            op, wire = send(True)
            self.assertEqual((op,wire[0]),(r.FRESH_RESULT,0x20))
            self.assertLess(r.fragments(len(wire)),r.fragments(len(send(False)[1])))
            sources = a.mailbox_sources()
            def read(data, cache=sources):
                return r.decode_reply(r.READ,op,data,a,protocol=3,mailbox_sources=cache,compact=True)
            with self.assertRaises(ValueError):
                read(wire, dict(list(sources.items())[1:]))
            with patch.object(r.time,"monotonic",return_value=10**12),self.assertRaises(ValueError):
                read(wire)
            with self.assertRaises(ValueError):
                read(wire[:1]+bytes(32)+wire[33:])
            self.assertFalse(a.incoming.entries)
            self.assertEqual(read(wire),raw)
            self.assertEqual(len(a.incoming.entries), size)

    def test_compact_batch_excludes_notices_and_bounds_expansion(self):
        from vtxocache import Mailbox
        r = self.relay
        history, raw = self.mailbox_batch(2)
        a = r.RecentRegistrations()
        for data in history:
            a.remember(data)
        opts = dict(protocol=3,mailbox_sources=a.mailbox_sources(),compact=True)
        box = Mailbox.FromString(raw)
        box.messages.add(recovery_notice=b"notice")
        mixed = box.SerializeToString()
        self.assertEqual(r.encode_reply(r.READ,mixed,a,**opts),(r.RESULT,mixed))
        for bad in (mixed,b"x"*(r.LIMIT+1)):
            dictionary, keys = r.mailbox_dictionary(opts["mailbox_sources"])
            encoder = zlib.compressobj(9,wbits=-15,zdict=dictionary)
            wire = b"\x20"+r.mailbox_commitment(keys,bad)+encoder.compress(bad)+encoder.flush()
            other = r.RecentRegistrations()
            with self.assertRaises(ValueError):
                r.decode_reply(r.READ,r.FRESH_RESULT,wire,other,**opts)
            self.assertFalse(other.incoming.entries)

    def test_mailbox_delta_keeps_existing_format_without_a_packet_win(self):
        from vtxocache import Mailbox, Outputs
        r = self.relay
        old, new = self.related_outputs()
        b = r.RecentRegistrations()
        b.remember(old)
        sources = b.mailbox_sources()
        raw, _ = self.mailbox(Outputs.FromString(new).vtxos[0])
        mixed = Mailbox.FromString(raw)
        mixed.messages.add(round_notice=b"notice")
        for body in (raw+raw, raw+b"\x18\x01", mixed.SerializeToString(),
                     self.mailbox(Random(1).randbytes(3000))[0], self.mailbox(b"a"*3000)[0]):
            ordinary = r.encode_reply(r.READ, body, b, protocol=3)
            self.assertEqual(r.encode_reply(r.READ, body, b, protocol=3, mailbox_sources=sources), ordinary)
        with patch.object(r, "CHUNK", 192):
            _, ordinary = r.encode_reply(r.READ, raw, b, protocol=3)
            _, delta = r.encode_reply(r.READ, raw, b, protocol=3, mailbox_sources=sources)
            self.assertEqual((r.fragments(len(ordinary)), r.fragments(len(delta))), (16, 4))

    def test_reordered_incoming_outputs_across_messages(self):
        from vtxocache import Mailbox, Outputs
        r = self.relay
        a,b = r.RecentRegistrations(),r.RecentRegistrations()
        items = [Random(seed).randbytes(1304) for seed in (31,32)]
        batch = Mailbox()
        for i,item in enumerate(items):
            batch.messages.add(checkpoint=i+1).arkoor.vtxos.append(item)
        reply = batch.SerializeToString()
        op,wire = r.encode_reply(r.READ,reply,b)
        self.assertEqual(r.decode_reply(r.READ,op,wire,a),reply)
        raw = Outputs(vtxos=items[::-1]).SerializeToString()
        delta = r.encode(self.reg,raw,self.meta,a)
        self.assertEqual(len(r.compact_rpc(delta)),36)
        self.assertEqual(r.fragments(len(delta)),1)
        self.assertEqual(r.decode(delta,b)[1],raw)
        with self.assertRaises(ValueError):
            r.decode(delta,r.RecentRegistrations())
        with self.assertRaises(ValueError):
            r.decode(delta[:-1]+bytes([delta[-1]^1]),b)
        with patch("arkrelay.time.monotonic",return_value=10**12):
            self.assertEqual(r.encode(self.reg,raw,self.meta,a),r.encode(self.reg,raw,self.meta))
            with self.assertRaises(ValueError):
                r.decode(delta,b)

    def test_every_order_of_two_to_four_recent_outputs_fits_one_packet(self):
        from itertools import permutations, product
        from vtxocache import Mailbox, Outputs
        r = self.relay
        rng = Random(238)
        cases = 0
        for length, count in product((180,320,640,1280,2400,3584),(2,3,4)):
            parts = [rng.randbytes(length) for _ in range(count)]
            batch = Mailbox()
            for i, part in enumerate(parts):
                batch.messages.add(checkpoint=i+5).arkoor.vtxos.append(part)
            a,b = r.RecentRegistrations(),r.RecentRegistrations()
            mail = batch.SerializeToString()
            op,wire = r.encode_reply(r.READ,mail,b)
            self.assertEqual(r.decode_reply(r.READ,op,wire,a),mail)
            for order in permutations(parts):
                body = Outputs(vtxos=order).SerializeToString()
                wire = r.compact_rpc(r.encode(self.reg,body,self.meta,a))
                self.assertEqual(len(wire),34+count)
                self.assertEqual(r.fragments(len(wire)),1)
                self.assertEqual(r.decode(wire,b)[:2], (self.reg,body))
                cases += 1
        self.assertEqual(cases,192)

    def test_indexed_outputs_are_exact_ordered_bounded_and_session_local(self):
        from vtxocache import Mailbox, Outputs
        r = self.relay
        a, b = r.RecentRegistrations(),r.RecentRegistrations()
        batch = Mailbox()
        parts = [Random(s).randbytes(260) for s in range(20)]
        for i in range(4):
            batch.messages.add(checkpoint=i+1).arkoor.vtxos.extend(parts[i*5:i*5+5])
        raw = batch.SerializeToString()
        op, packed = r.encode_reply(r.READ,raw,b)
        self.assertEqual(r.decode_reply(r.READ,op,packed,a),raw)
        for order in ([0],[19,0,10],list(range(16))[::-1]):
            body = Outputs(vtxos=[parts[i] for i in order]).SerializeToString()
            ref = a.incoming.reference(body)
            self.assertEqual(len(ref),32+len(order))
            self.assertEqual(b.incoming.expand(ref,len(body)),body)
            with self.assertRaises(ValueError):
                b.incoming.expand(ref,len(body)-1)
        for invalid in (ref[:31],ref+b"x",ref[:-1]+b"\xff",ref[:-1]+ref[-2:-1],
                        ref[:32]+ref[32:][::-1],bytes(32)+ref[32:]):
            with self.assertRaises(ValueError):
                b.incoming.expand(invalid,r.LIMIT)
        for other in (parts[:17],parts[:2]*2,[b"missing"]):
            self.assertIsNone(a.incoming.reference(Outputs(vtxos=other).SerializeToString()))
        # A different slot order must fail, with no upstream submission.
        b.incoming.remember(self.mailbox(Random(91).randbytes(400))[0])
        with self.assertRaises(ValueError):
            b.incoming.expand(ref,r.LIMIT)

    def test_registration_delta_saves_whole_packets_only(self):
        r = self.relay
        # Add incompressible bytes to keep the legacy form above four
        # fragments while its compact commitment still fits in four.
        suffix = Random(8).randbytes(max(0, 4*(r.CHUNK-192)+1))
        previous, new = self.related_outputs(suffix)
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        plain = r.encode(self.reg, new, self.meta, a)
        self.assertEqual(r.fragments(len(plain)), {184: 17, 192: 16}.get(r.CHUNK, 15))
        a.remember(previous)
        a.remember(self.mailbox(Random(9).randbytes(2300))[1])
        delta = r.encode(self.reg, new, self.meta, a)
        self.assertTrue(delta[0] & r.DELTA)
        self.assertEqual(r.fragments(len(delta)), 4)
        with self.assertRaises(ValueError):
            r.decode(delta, b)
        b.remember(previous)
        # Try the wrong cached dictionaries first. Only the exact input and
        # original registration method may restore this request.
        for seed in range(3):
            b.remember(self.mailbox(Random(seed).randbytes(2048))[1])
        self.assertEqual(r.decode(delta, b)[1], new)
        self.assertEqual(delta[0],r.DELTA | 29)
        other = r.encode(r.REGISTRATIONS[1],new,self.meta,a)
        self.assertEqual(other[0],r.DELTA | 30)
        self.assertEqual(r.decode(other,b)[:2],(r.REGISTRATIONS[1],new))
        with self.assertRaises(ValueError):
            r.decode(other[:1]+delta[1:],b)
        legacy = bytes([r.DELTA | r.METHOD_CODE[self.reg]])+delta[1:14]+a.delta(new)
        self.assertEqual(r.fragments(len(legacy)), 5)
        self.assertEqual(r.decode(legacy,b)[1],new)
        b.remember(self.mailbox(Random(90).randbytes(2048))[1])
        with self.assertRaises(ValueError):
            r.decode(delta,b)
        # Unrelated data and non-canonical fields never use a shared dictionary.
        for payload in (new+b"\x10\x01", self.mailbox(Random(2).randbytes(3648))[1]):
            self.assertEqual(r.encode(self.reg, payload, self.meta, a),
                             r.encode(self.reg, payload, self.meta))
        with patch("arkrelay.time.monotonic", return_value=10**12):
            self.assertEqual(r.encode(self.reg, new, self.meta, a), plain)
            with self.assertRaises(ValueError):
                r.decode(delta, b)

    @staticmethod
    def boundary_outputs(length=406):
        from vtxocache import Outputs
        rng = Random(775)
        source = rng.randbytes(2600)
        tail = rng.randbytes(560)[:length]
        return [Outputs(vtxos=[raw]).SerializeToString() for raw in (source,source+tail)]

    def test_raw_delta_crosses_a_packet_boundary(self):
        r = self.relay
        a,b = r.RecentRegistrations(),r.RecentRegistrations()
        before,after = self.boundary_outputs(3*r.CHUNK-146)
        a.remember(before)
        b.remember(before)
        baseline = len(a.delta(after))+14
        data = r.encode(self.reg,after,self.meta,a)
        self.assertEqual((r.fragments(baseline),r.fragments(len(data))),(4,3))
        self.assertEqual(data[46],0)
        self.assertEqual(r.decode(data,b)[1],after)
        for bad in (data[:-1],data+b"extra",data[:14]+bytes(32)+data[46:]):
            with self.assertRaises(ValueError):
                r.decode(bad,b)
        with self.assertRaises(ValueError):
            r.decode(data,r.RecentRegistrations())

    def test_registration_decision_includes_final_metadata(self):
        from vtxocache import Outputs
        r = self.relay
        rng = Random(775)
        source, tail = rng.randbytes(2600), rng.randbytes(768)
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        for cache in (a,b):
            cache.remember(Outputs(vtxos=[source]).SerializeToString())
        for chunk, length in ((184,67),(192,75)):
            with patch.object(r, "CHUNK", chunk):
                raw = Outputs(vtxos=[source+tail[:length]]).SerializeToString()
                for method in r.REGISTRATIONS:
                    old = r.compact_rpc(r.encode(method,raw,self.meta,a))
                    wire = r.encode(method,raw,self.meta,a,compact=True)
                    self.assertEqual((r.fragments(len(old)), r.fragments(len(wire))), (2,1))
                    self.assertEqual(r.decode(wire,b), r.decode(old,b))
                    other = {"x-user-agent":"other/1.0","pver":"6"}
                    self.assertEqual(r.encode(method,raw,other,a,compact=True),
                                     r.encode(method,raw,other,a))

    def test_split_deflate_preserves_dictionary_and_saves_a_registration_packet(self):
        r = self.relay
        for chunk, length in ((184,78),(192,85)):
            before, after = self.boundary_outputs(length)
            a, b = r.RecentRegistrations(), r.RecentRegistrations()
            a.remember(before)
            b.remember(before)
            with patch.object(r, "CHUNK", chunk):
                for method in r.REGISTRATIONS:
                    def encode():
                        return r.encode(method, after, self.meta, a, protocol=3, compact=True)
                    with patch.object(r, "split_blocks", lambda data, packed, *args: packed):
                        prior = encode()
                    current = encode()
                    self.assertEqual((r.fragments(len(prior)), r.fragments(len(current))), (2,1))
                    for request in (prior, current):
                        self.assertEqual(r.decode(request,b,protocol=3)[:2], (method,after))
                    with self.assertRaises(ValueError):
                        r.decode(current,r.RecentRegistrations(),protocol=3)
                    with self.assertRaises(ValueError):
                        r.decode(current[:-1],b,protocol=3)

    def test_split_blocks_match_interior_and_keep_original_on_ties(self):
        r = self.relay
        rng = Random(917)
        shared = rng.randbytes(2345)
        base = rng.randbytes(192)+shared+rng.randbytes(321)
        raw = rng.randbytes(128)+shared+rng.randbytes(336)
        self.assertEqual(r.repeated_span(raw,base), (128,2473))
        self.assertIsNone(r.repeated_span(b"x"*127,base))
        self.assertIsNone(r.repeated_span(rng.randbytes(256),base))
        self.assertIsNone(r.repeated_span(b"b"*90+b"a"*40+b"b"*90,b"a"*220))
        self.assertEqual(r.repeated_span(shared+shared,None), (2345,4690))
        with patch.object(r,"CHUNK",192):
            same = zlib.compress(shared+shared,9)
            self.assertIs(r.split_blocks(shared+shared, same, 0), same)
            with patch.object(r,"repeated_span",side_effect=AssertionError):
                self.assertEqual(r.split_blocks(raw,b"tiny",2), b"tiny")

    def test_fallback_anchor_finds_a_shared_first_and_last_output(self):
        r = self.relay
        from vtxocache import Outputs
        rng = Random(323)
        shared = rng.randbytes(900)
        data = Outputs(vtxos=[shared, rng.randbytes(2500), shared+b"x"]).SerializeToString()
        p = len(data)//4
        self.assertEqual(data.find(data[p:p+32],p+32), -1)
        start,end = r.repeated_span(data,None)
        self.assertIn(shared, data[start:end])
        base = shared+rng.randbytes(1700)
        start,end = r.repeated_span(data,base)
        self.assertIn(shared, data[start:end])

    def test_alternate_deflate_saves_a_packet_at_both_frame_sizes(self):
        from vtxocache import Outputs
        r = self.relay
        rng = Random(775)
        source, tail = rng.randbytes(2600), rng.randbytes(960)
        base = Outputs(vtxos=[source]).SerializeToString()

        def ordinary(data, overhead, source=None):
            options = {} if source is None else {"zdict": source}
            encoder = zlib.compressobj(level=9, **options)
            return encoder.compress(data)+encoder.flush()

        for chunk, reg_end, mail_end in ((184,426,379),(192,448,402)):
            with patch.object(r, "CHUNK", chunk):
                payload = Outputs(vtxos=[source+tail[:reg_end]]).SerializeToString()
                mail, _ = self.mailbox(source+tail[:mail_end])

                def send():
                    a, b = r.RecentRegistrations(), r.RecentRegistrations()
                    for cache in (a,b):
                        cache.remember(base)
                    bases = b.mailbox_sources()
                    request = r.encode(self.reg, payload, self.meta, a, protocol=3, compact=True)
                    op, reply = r.encode_reply(r.READ, mail, b, protocol=3, mailbox_sources=bases)
                    self.assertEqual(r.decode(request, b, protocol=3)[1], payload)
                    self.assertEqual(r.decode_reply(r.READ,op,reply,a,protocol=3,
                                                   mailbox_sources=a.mailbox_sources()),mail)
                    return r.fragments(len(request)), r.fragments(len(reply))
                with patch.object(r, "pack_outputs", ordinary):
                    self.assertEqual(send(), (4,4))
                self.assertEqual(send(), (3,3))

    def test_alternate_deflate_preserves_ties_and_skips_distant_boundaries(self):
        r = self.relay
        from vtxocache import Outputs
        block = Random(51).randbytes(2101)
        data = Outputs(vtxos=[block+b"x",block]).SerializeToString()
        with patch.object(r, "CHUNK", 184):
            packed = r.pack_outputs(data, 2)
            self.assertEqual(r.inflate(packed, r.LIMIT), data)
            self.assertEqual((r.fragments(len(zlib.compress(data,9))+2),
                              r.fragments(len(packed)+2)), (13,12))
            # The same two encodings both fit if the header moves the boundary.
            self.assertEqual(r.pack_outputs(data, 56), zlib.compress(data,9))
            with patch.object(zlib, "compressobj", wraps=zlib.compressobj) as encoder:
                for raw in (b"a"*512, Random(2).randbytes(300)):
                    self.assertEqual(r.pack_outputs(raw, 2), zlib.compress(raw,9))
                self.assertEqual(encoder.call_count, 2)

    def test_delta_rejects_confusion_corruption_and_large_expansion(self):
        import hashlib
        from vtxocache import Outputs
        r = self.relay
        previous, new = self.related_outputs()
        cache = r.RecentRegistrations()
        cache.remember(previous)
        delta = r.encode(self.reg, new, self.meta, cache)
        with self.assertRaises(ValueError):
            r.decode(delta)
        for flag in (r.REFERENCE, r.PACKED):
            with self.assertRaises(ValueError):
                r.decode(bytes([delta[0] | flag])+delta[1:], cache)
        for method in set(r.METHODS)-set(r.REGISTRATIONS):
            with self.assertRaises(ValueError):
                r.decode(bytes([r.DELTA | (r.METHODS.index(method)+1)])+delta[1:], cache)
        for offset in (14, 46, 78, len(delta)-1):
            with self.assertRaises(ValueError):
                r.decode(delta[:offset]+bytes([delta[offset]^1])+delta[offset+1:], cache)
        for bad in (delta[:40], delta[:-1], delta+b"junk"):
            with self.assertRaises(ValueError):
                r.decode(bad, cache)
        for bad in (Outputs(vtxos=[b"f"*r.LIMIT]).SerializeToString(), new+b"\x10\x01"):
            encoder = zlib.compressobj(zdict=previous)
            packed = encoder.compress(bad) + encoder.flush()
            with self.assertRaises(ValueError):
                tag = r.delta_commitment(self.reg,hashlib.sha256(previous).digest(),hashlib.sha256(bad).digest())
                r.decode(delta[:14]+tag+packed,cache)

    def test_mixed_mailbox_keeps_only_payment_for_an_exact_registration(self):
        from vtxocache import Mailbox
        r = self.relay
        a,b = r.RecentRegistrations(),r.RecentRegistrations()
        raw, outputs = self.mailbox(Random(77).randbytes(817))
        batch = Mailbox.FromString(raw)
        batch.messages.add(checkpoint=43,round_notice=b"opaque"*80)
        batch.messages.add(checkpoint=44,recovery_notice=b"other"*80)
        mixed = batch.SerializeToString()
        self.assertEqual(r.encode_reply(r.READ,mixed,b),(r.RESULT,mixed))
        self.assertEqual(r.decode_reply(r.READ,r.RESULT,mixed,a),mixed)
        wire = r.encode(self.reg,outputs,self.meta,a)
        self.assertEqual((len(outputs)+14,len(wire)),(834,46))
        self.assertEqual(r.decode(wire,b)[1],outputs)
        self.assertEqual([entry[1] for entry in a.incoming.entries.values()],[outputs])
        fresh = r.RecentRegistrations()
        with self.assertRaises(ValueError):
            r.decode_reply(r.READ,r.PACKED_RESULT,zlib.compress(mixed),fresh)
        batch.messages[0].round_notice = b"bad"
        r.encode_reply(r.READ,batch.SerializeToString(),fresh)
        self.assertFalse(fresh.incoming.entries)

    def test_opaque_or_unrelated_mailbox_data_goes_unmodified(self):
        r = self.relay
        recent = r.RecentRegistrations()
        raw, _ = self.mailbox(b"f"*900)
        for method, payload in ((r.POST, raw), (r.READ, b"bad"*400),
                                (r.READ, raw+b"\x18\x01"), (r.READ, b"")):
            self.assertEqual(r.encode_reply(method, payload, recent), (r.RESULT, payload))
            with self.assertRaises(ValueError):
                r.decode_reply(method, r.PACKED_RESULT, zlib.compress(payload), recent)
        self.assertFalse(recent.incoming.entries)
        packed = zlib.compress(raw)
        for bad in (packed[:-1], packed+packed, zlib.compress(b"x"*(r.LIMIT+1))):
            with self.assertRaises(ValueError):
                r.decode_reply(r.READ, r.PACKED_RESULT, bad, recent)
        for seed in range(6):
            reply, _ = self.mailbox(Random(seed).randbytes(1000))
            self.assertEqual(r.encode_reply(r.READ, reply, recent), (r.RESULT, reply))
        self.assertEqual(len(recent.incoming.entries), 4)

    def test_timeout_discards_only_sessions_with_uncertain_proof_slots(self):
        r = self.relay
        for method in (r.READ, *r.REGISTRATIONS, r.ARK+"Handshake"):
            with self.subTest(method=method):
                link, ctx = Mock(protocol=3), Mock()
                ctx.invocation_metadata.return_value = tuple(self.meta.items())
                ctx.abort.side_effect = RuntimeError("aborted")
                link.call.side_effect = TimeoutError()
                rpc = r.LocalArk(link).service(Mock(method=method)).unary_unary
                with self.assertRaisesRegex(RuntimeError, "aborted"):
                    rpc(b"payload", ctx)
                ctx.abort.assert_called_once_with(r.grpc.StatusCode.UNAVAILABLE, "Radio unavailable")
                link.call.assert_called_once()
                self.assertEqual(link.close.call_count, int(method != r.ARK+"Handshake"))

    def test_mailbox_failure_preserves_session_but_bad_success_retires_it(self):
        r = self.relay
        link, ctx = Mock(protocol=3), Mock()
        ctx.invocation_metadata.return_value = tuple(self.meta.items())
        ctx.abort.side_effect = RuntimeError("aborted")
        link.call.side_effect = [(r.FAILURE, b""), (r.PACKED_RESULT, b"bad")]
        rpc = r.LocalArk(link).service(Mock(method=r.READ)).unary_unary
        for expected in (0, 1):
            with self.assertRaisesRegex(RuntimeError, "aborted"):
                rpc(b"read", ctx)
            self.assertEqual(link.close.call_count, expected)
        self.assertEqual(link.call.call_count, 2)

    def test_queued_registration_can_use_inflight_mailbox_reply(self):
        r = self.relay
        link, ctx = Mock(), Mock()
        ctx.invocation_metadata.return_value = tuple(self.meta.items())
        handler = r.LocalArk(link)
        mail, output = self.mailbox(Random(201).randbytes(820))
        peer = r.RecentRegistrations()
        read = handler.service(Mock(method=r.READ)).unary_unary
        register = handler.service(Mock(method=self.reg)).unary_unary
        started, release, queued = Event(), Event(), Event()
        def forward(request, stage, timeout=None):
            if stage=="mailbox":
                started.set()
                self.assertTrue(release.wait(3))
                return r.encode_reply(r.READ,mail,peer)
            self.assertEqual(stage,"register")
            self.assertEqual(r.decode(request,peer)[1],output)
            self.assertEqual(len(request),34)
            return r.RESULT,b""
        link.call.side_effect = forward
        original = handler.register_once
        def queue(key,submit):
            queued.set()
            return original(key,submit)
        handler.register_once = queue
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(read,b"read",ctx)
            self.assertTrue(started.wait(1))
            second = pool.submit(register,output,ctx)
            self.assertTrue(queued.wait(1))
            release.set()
            self.assertEqual(first.result(),mail)
            self.assertEqual(second.result(),b"")
        self.assertEqual(link.call.call_count,2)
        ctx.abort.assert_not_called()

    def test_concurrent_registration(self):
        link = Mock()
        started, done = Event(), Event()

        def forward(_request, stage, timeout=None):
            self.assertEqual(stage, "register")
            started.set()
            self.assertTrue(done.wait(3))
            return self.relay.RESULT, b""

        link.call.side_effect = forward
        handler = self.relay.LocalArk(link)
        ctx = Mock()
        ctx.invocation_metadata.return_value = tuple(self.meta.items())
        register = handler.service(Mock(method=self.reg)).unary_unary
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(register,b"registration",ctx)
            self.assertTrue(started.wait(1))
            shared, = handler.registrations.values()
            original = shared.result

            def release(**opts):
                done.set()
                return original(**opts)

            shared.result = release
            second = pool.submit(register,b"registration",ctx)
            self.assertEqual(first.result(), second.result())
        self.assertEqual(link.call.call_count, 1)
        self.assertFalse(handler.registrations)
        register(b"registration",ctx)
        self.assertEqual(link.call.call_count, 2)
