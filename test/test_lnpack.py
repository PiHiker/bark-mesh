"""Synthetic, deliberately unpayable invoice strings. No wallet or network."""
import random
import unittest

import lnpack as p


def field(data):
    return b"\x0a"+p.varint(len(data))+data


class PackingTest(unittest.TestCase):
    def test_roundtrip(self):
        rng = random.Random(5948)
        for prefix in p.PREFIX:
            for amount in (b"1",b"210n",b"4m",b"500u",b"2000p",b"1234567890123p"):
                for size in (117,118,119,120,121,122,123,124,127,128,215,250,505,1150):
                    text = prefix+amount+b"1"+bytes(rng.choices(p.ALPHABET,k=size))
                    raw = field(text)+b"\x12\x04tail"
                    for nested in (False,True):
                        body = field(raw)+b"\x12\x04more" if nested else raw
                        packed = p.pack(body,nested=nested)
                        self.assertLess(len(packed),len(body))
                        self.assertEqual(body,p.unpack(packed,len(body),nested=nested))
                        with self.assertRaises(ValueError):
                            p.unpack(packed,len(body)-1,nested=nested)

    def test_unsupported_sends_remain_raw(self):
        text = b"lnbc1u1"+b"q"*240
        for bad in (text.upper(),b"lnbc1"+b"q"*240,b"lnbc00m1"+b"q"*240,
                    text+b"b",text+b"Q",text+b"q"*1050,text[:45],b"tark1"+text):
            self.assertIsNone(p.pack(field(bad)))
        for raw in (b"",b"\x12",b"\x0a\x81\x00x",field(text)[:-1],b"\x0a\x80\x80\x80\x01"):
            self.assertIsNone(p.pack(raw))

    def test_noncanonical_wire_rejected(self):
        text = b"lntbs10n1"+b"q"*125
        wire = p.pack_text(text)
        self.assertEqual(p.unpack_text(wire),text)
        for bad in (b"",b"\x00"+wire[1:],wire[:2]+b"\x01"+wire[3:],
                    wire[:1]+b"\xff"+wire[2:],wire[:3]+b"\xfd\x00"+wire[4:],
                    wire[:4]+b"\xff"+wire[5:],wire+b"\0"):
            with self.assertRaises(ValueError):
                p.unpack(field(bad),4096)
        for n in range(len(wire)):
            with self.assertRaises(ValueError):
                p.unpack(field(wire[:n]),4096)


class RelayPackingTest(unittest.TestCase):
    def setUp(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch
        import arkrelay
        self.r = arkrelay
        self.enterContext(patch.dict(os.environ,BM_NETWORK="signet",BM_LIGHTNING="1",BM_EGRESS="tor"))
        self.meta = {"x-user-agent":"barkd/0.9.3","pver":"6"}
        self.link = SimpleNamespace(ln_pack=True,slim=True)
        self.raw = field(b"lntbs1u1"+b"q"*224)+b"\x10\x64"

    def test_packed_send_requires_negotiation(self):
        r = self.r
        raw = field(b"lntbs1u1"+b"q"*430)+b"\x22\x21"+bytes(33)
        for compact in (True,False):
            plain = r.encode(r.INVOICE_SEND, raw, self.meta,protocol=3,compact=compact)
            with r.radio_encoding(self.link):
                packed = r.encode(r.INVOICE_SEND, raw, self.meta,protocol=3,compact=compact)
                self.assertLess(len(packed),len(plain))
                self.assertEqual(r.decode(packed,protocol=3),r.decode(plain,protocol=3))
                with self.assertRaises(ValueError):
                    r.decode(packed,protocol=2)
                with self.assertRaises(ValueError):
                    r.decode(packed[:4],protocol=3)
            with self.assertRaises(ValueError):
                r.decode(packed,protocol=3)

    def test_reply_paths_are_scoped(self):
        r = self.r
        for method in r.LIGHTNING:
            raw = field(self.raw)+b"\x12\x01x" if method==r.INVOICE_PREPARE else self.raw
            with r.radio_encoding(self.link):
                op,wire = r.encode_reply(method,raw,None,protocol=3)
                if method in r.INVOICE_REPLIES:
                    self.assertEqual(op,r.FRESH_RESULT)
                    self.assertLess(r.fragments(len(wire)),r.fragments(len(raw)))
                else:
                    self.assertEqual((op,wire),(r.RESULT,raw))
                self.assertEqual(r.decode_reply(method,op,wire,None,protocol=3),raw)
            if op==r.FRESH_RESULT:
                with self.assertRaises(ValueError):
                    r.decode_reply(method,op,wire,None,protocol=3)

    def test_single_frame_and_no_fragment_gain_keep_old_bytes(self):
        r = self.r
        for n in (120,295):
            raw = field(b"lntbs1u1"+b"q"*n)
            plain = r.encode(r.INVOICE_SEND,raw,self.meta,protocol=3,compact=True)
            with r.radio_encoding(self.link):
                self.assertEqual(r.encode(r.INVOICE_SEND,raw,self.meta,protocol=3,compact=True),plain)
                self.assertEqual(r.encode_reply(r.INVOICE_REPLIES[0],raw,None,protocol=3),(r.RESULT,raw))
