"""Bounded, canonical messages for an already paired pair of radios."""
import base64
import hashlib
import re
import struct
from bark import valid_address
from routes import wire_prefix, address_prefix

START = {"gift": "G", "send": "D", "request": "R"}
NAMES = {"G": "Gift drop", "D": "Direct send", "R": "Request", "C": "Pickup",
         "A": "Address", "S": "Sent notice", "Q": "Challenge", "P": "Response", "T": "Chat"}


def chat_frame(ident, expires, message):
    if not isinstance(message, str) or not message.strip() or not message.isprintable():
        raise ValueError("Use a single line of chat")
    payload = message.encode("utf-8")
    if len(payload) > 108:
        raise ValueError("Use at most 108 UTF-8 bytes")
    return f"{wire_prefix()}|T|{ident}|{expires}|" + base64.b64encode(payload).decode("ascii")


def proof(nonce):
    return hashlib.sha256((nonce + "|BARKMESH").encode()).hexdigest()[:24]


def parse(text):
    if not isinstance(text, str) or not text.isascii() or len(text) > 200:
        raise ValueError("Packet exceeds budget or contains non-ASCII text")
    fields = text.split("|")
    if len(fields) < 3 or fields[0] != wire_prefix() or fields[1] not in NAMES:
        raise ValueError("Unknown packet")
    op, ident = fields[1:3]
    if op in ("Q", "P"):
        if len(fields) != 3 or not re.fullmatch("[a-f0-9]{24}", ident):
            raise ValueError("Invalid probe")
        return op, ident, 0, 0, ""
    if not re.fullmatch("[a-f0-9]{32}", ident):
        raise ValueError("Invalid payment ID")
    if op == "T":
        if len(fields) != 5 or not re.fullmatch("[1-9][0-9]{9}", fields[3]):
            raise ValueError("Invalid chat")
        message = base64.b64decode(fields[4], validate=True).decode("utf-8")
        if chat_frame(ident, int(fields[3]), message) != text:
            raise ValueError("Invalid chat encoding")
        return op, ident, 0, int(fields[3]), message
    needs_address = op in ("R", "C", "A")
    if len(fields) != (6 if needs_address else 5):
        raise ValueError("Invalid fields")
    if not re.fullmatch("[1-9][0-9]{0,2}", fields[3]) or int(fields[3]) > 500:
        raise ValueError("Amount outside the 1–500 sat lab limit")
    if not re.fullmatch("[1-9][0-9]{9}", fields[4]):
        raise ValueError("Invalid expiry")
    if needs_address and not valid_address(fields[5]):
        raise ValueError("Incompatible network or address")
    return op, ident, int(fields[3]), int(fields[4]), fields[5] if needs_address else ""


def frame(op, ident, amount, expires, address=""):
    text = f"{wire_prefix()}|{op}|{ident}|{amount}|{expires}"
    if address:
        text += "|" + address
    parse(text)
    return text


# A compact representation of a canonical BM1 frame inside the hybrid session.
# The address suffix includes its checksum. Bark still validates the address.
SYMBOLS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
COMPACT_HEADER = struct.Struct("!c16sQH")


def pack_message(text):
    op, ident, amount, expires, value = parse(text)
    header = COMPACT_HEADER.pack(op.encode("ascii"), bytes.fromhex(ident), expires, amount)
    if op in ("D", "G", "S"):
        return header
    if op == "T":
        return header + value.encode("utf-8")
    if op not in ("R", "A", "C"):
        raise ValueError("Unsupported compact message")
    suffix = value[len(address_prefix()):]
    bits = 0
    for symbol in suffix:
        bits = bits << 5 | SYMBOLS.index(symbol)
    return header + bytes([len(suffix)]) + bits.to_bytes((len(suffix)*5+7)//8, "big")


def unpack_message(body):
    if len(body) < COMPACT_HEADER.size:
        raise ValueError("Truncated compact message")
    op, ident, expires, amount = COMPACT_HEADER.unpack_from(body)
    payload = body[COMPACT_HEADER.size:]
    if not payload:
        if op not in (b"D", b"G", b"S"):
            raise ValueError("Missing compact payload")
        return frame(op.decode("ascii"), ident.hex(), amount, expires)
    if op == b"T" and amount == 0:
        text = chat_frame(ident.hex(), expires, payload.decode("utf-8"))
        parse(text)
        return text
    count = payload[0]
    if (op not in (b"R", b"A", b"C") or not 60 <= count <= 145
            or len(payload)-1 != (count*5+7)//8):
        raise ValueError("Invalid compact address")
    bits = int.from_bytes(payload[1:], "big")
    if bits.bit_length() > count*5:
        raise ValueError("Nonzero address padding")
    suffix = "".join(SYMBOLS[(bits >> (i*5)) & 31] for i in reversed(range(count)))
    return frame(op.decode("ascii"), ident.hex(), amount, expires, address_prefix() + suffix)
