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
