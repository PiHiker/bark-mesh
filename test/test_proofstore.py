import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from importlib.util import find_spec

@unittest.skipUnless(find_spec("grpc"), "install gateway requirements first")
class StoreTests(unittest.TestCase):
    def setUp(self):
        from proofstore import ProofStore
        from vtxocache import Outputs
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("proofstore.ROOT", self.root))
        self.open = lambda network="signet", side="a", pair=b"p"*32: ProofStore(network,side,pair,1024)
        self.items = [Outputs(vtxos=[bytes([i])*800]).SerializeToString() for i in range(6)]

    def test_restarted_mailbox_uses_only_shared_sources(self):
        import arkrelay as r
        from random import Random
        from unittest.mock import Mock
        from test_packing import PackingTests
        rng = Random(999)
        common = rng.randbytes(34000)
        _, old = PackingTests.mailbox(common+rng.randbytes(1800))
        raw, _ = PackingTests.mailbox(common+rng.randbytes(1800))
        from proofstore import ProofStore
        ProofStore("signet","a",b"p"*32,524288).save([self.items[0],old,self.items[1]])
        ProofStore("signet","b",b"p"*32,524288).save([self.items[1],old,self.items[2]])
        a, b = r.RecentRegistrations(),r.RecentRegistrations()
        client = Mock(side="a",cache_pair=b"p"*32,session_proofs=True,slim=True)
        gateway = Mock(side="b",cache_pair=b"p"*32,session_proofs=True)
        def inventory(request, stage):
            self.assertEqual(request[:1],r.PROOF_OFFER)
            self.assertEqual(r.fragments(len(request)),1)
            return r.RESULT,b.accept(gateway,request[1:])
        client.call.side_effect = inventory
        with patch.object(r,"RPC_LIMIT",131072), patch.object(r,"CHUNK",203), \
                patch.object(r,"network",return_value="signet"), r.radio_encoding(client):
            a.offer(client)
            a.offer(client)
            client.call.assert_called_once()
            self.assertEqual(list(a.entries),list(b.entries))
            self.assertEqual(len(a.entries),2)
            request = bytes([16])+b"query"
            hinted, sources = r.conditional_mailbox(request,a)
            plain, shared = r.open_mailbox_request(hinted,b)
            self.assertEqual(plain,request)
            op,wire = r.encode_reply(r.READ,raw,b,protocol=3,mailbox_sources=shared)
            self.assertEqual(op,r.FRESH_RESULT)
            self.assertLessEqual(r.fragments(len(wire)),10)
            self.assertEqual(r.decode_reply(r.READ,op,wire,a,protocol=3,mailbox_sources=sources),raw)

    def test_bad_inventory_cannot_seed_slots(self):
        import arkrelay as r
        from unittest.mock import Mock
        link = Mock(side="a",cache_pair=b"p"*32,session_proofs=True)
        self.open().save(self.items[:1])
        with patch.object(r,"network",return_value="signet"):
            for payload in (b"", b"x"*31, b"x"*64, b"x"*160):
                with self.assertRaises(ValueError):
                    r.RecentRegistrations().accept(link,payload)
            link.call.return_value = (r.RESULT,b"\x02")
            recent = r.RecentRegistrations()
            with self.assertRaises(ValueError):
                recent.offer(link)
            link.close.assert_called_once()
            self.assertFalse(recent.entries)

    def test_restart_and_eviction(self):
        self.open().save(self.items)
        self.assertEqual(list(self.open().load().values()),self.items[-4:])
        self.assertEqual(self.open().path.stat().st_mode & 0o777,0o600)
        self.assertFalse(self.open(network="mainnet").load())
        self.assertFalse(self.open(side="b").load())
        self.assertFalse(self.open(pair=b"q"*32).load())

    def test_invalid_size_damage_and_permissions(self):
        store = self.open()
        store.save([b"invalid",self.items[0]*2,self.items[1]])
        self.assertEqual(list(store.load().values()),self.items[1:2])
        raw = store.path.read_bytes()
        for bad in (raw[:-1],raw[:-1]+b"Q",raw+b"X",b"Z"*5000):
            store.path.write_bytes(bad)
            self.assertFalse(store.load())
        store.path.write_bytes(raw)
        store.path.chmod(0o644)
        self.assertFalse(store.load())
        store.path.rename(self.root/"other")
        store.path.symlink_to(self.root/"other")
        self.assertFalse(store.load())

    def test_failed_replace_keeps_previous_snapshot(self):
        store = self.open()
        store.save(self.items[:1])
        with patch.object(os,"replace",side_effect=OSError):
            store.save(self.items[1:])
        self.assertEqual(list(store.load().values()),self.items[:1])
        self.assertEqual(list(self.root.iterdir()),[store.path])

    @patch("arkrelay.RPC_LIMIT", 131072)
    @patch("arkrelay.CHUNK", 211)
    def test_multi_round_registration_and_mailbox(self):
        import arkrelay as r
        from random import Random
        from test_packing import PackingTests
        rng = Random(771)
        rounds = [rng.randbytes(33000) for _ in range(2)]
        a, b = r.RecentRegistrations(), r.RecentRegistrations()
        for peer, order in ((a, rounds), (b, reversed(rounds))):
            for body in order:
                peer.remember(PackingTests.mailbox(body)[1])
        raw, outputs = PackingTests.mailbox(rounds[0]+rng.randbytes(1700)+rounds[1])
        meta = {"pver":"6", "x-user-agent":"barkd/0.9.3"}
        def encode():
            send = r.encode(r.REGISTRATIONS[0], outputs, meta, a, protocol=3)
            op, receive = r.encode_reply(r.READ, raw, b, protocol=3, mailbox_sources=b.mailbox_sources())
            return send, op, receive
        cold, _, plain = encode()
        a.store, b.store = self.open(), self.open(side="b")
        send, op, receive = encode()
        print("Synthetic two-round registration and mailbox bytes", len(cold), len(send), len(plain), len(receive))
        self.assertLess(r.fragments(len(send)), r.fragments(len(cold)))
        self.assertLess(r.fragments(len(receive)), r.fragments(len(plain)))
        self.assertEqual(r.decode(send, b, protocol=3)[1], outputs)
        self.assertEqual(r.decode_reply(r.READ, op, receive, a, protocol=3,
                                        mailbox_sources=a.mailbox_sources()), raw)
        self.assertEqual(len(b.entries), 2)
        self.assertEqual(len(b.mailbox_sources()), 2)
        b.entries.popitem()
        with self.assertRaises(ValueError):
            r.decode(send, b, protocol=3)
