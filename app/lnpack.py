"""Stateless transport encoding for one BOLT11 field. Bark validates invoices."""
import re

ALPHABET = b"qpzry9x8gf2tvdw0s3jn54khce6mua7l"
TABLE = bytes(ALPHABET.find(bytes([c])) & 255 for c in range(256))
DIGITS = b"0123456789munp"
PREFIX = (b"lnbc", b"lntbs")
AMOUNT = re.compile(rb"[1-9][0-9]{0,12}[munp]?")
MAX_TEXT = 1200


def varint(n):
    if not 0 <= n < 1 << 21:
        raise ValueError("Invalid field size")
    if n < 128:
        return bytes([n])
    return bytes([128 | (n & 127)]) + varint(n >> 7)


def take_size(data, pos):
    n = 0
    for shift in (0, 7, 14):
        if pos >= len(data):
            break
        b = data[pos]
        pos += 1
        n |= (b & 127) << shift
        if b < 128:
            if shift and not b:
                break
            return n, pos
    raise ValueError("Invalid field length")


def pack_text(text):
    if len(text) > MAX_TEXT:
        raise ValueError("Oversize invoice")
    hrp, _, body = text.rpartition(b"1")
    net = 1 if hrp.startswith(PREFIX[1]) else 0
    amount = hrp[len(PREFIX[net]):]
    if not hrp.startswith(PREFIX[net]) or not AMOUNT.fullmatch(amount) or len(body) < 117:
        raise ValueError("Unsupported invoice")
    digits = [DIGITS.index(c) for c in amount]
    if len(digits) % 2:
        digits.append(15)
    header = bytes([64 + 16*net + len(amount)])
    encoded = bytes(a*16+b for a,b in zip(digits[::2], digits[1::2]))
    words = body.translate(TABLE)
    if 255 in words:
        raise ValueError("Unsupported alphabet")
    bits = 0
    for word in words:
        bits = (bits << 5) | word
    return header + encoded + varint(len(words)) + bits.to_bytes((len(words)*5+7)//8, "big")


def unpack_text(data):
    if not data or not 64 <= data[0] < 96:
        raise ValueError("Unknown invoice format")
    size = data[0] & 15
    pos = 1 + (size+1)//2
    count, start = take_size(data, pos)
    prefix = PREFIX[(data[0] >> 4) & 1]
    if (count < 117 or len(prefix)+size+1+count > MAX_TEXT or
            len(data)-start != (count*5+7)//8):
        raise ValueError("Invalid invoice size")
    digits = [d for b in data[1:pos] for d in (b >> 4, b & 15)]
    if (size % 2 and digits.pop() != 15) or any(d >= len(DIGITS) for d in digits):
        raise ValueError("Invalid amount encoding")
    amount = bytes(DIGITS[d] for d in digits)
    bits = int.from_bytes(data[start:], "big")
    if not AMOUNT.fullmatch(amount) or bits.bit_length() > count*5:
        raise ValueError("Noncanonical invoice")
    body = bytes(ALPHABET[(bits >> shift) & 31] for shift in range(5*(count-1), -1, -5))
    return prefix + amount + b"1" + body


def transform(raw, convert, nested):
    # Only canonical protobuf field 1 is rewritten. Keep all other bytes opaque.
    if raw[:1] != b"\x0a":
        raise ValueError("Missing invoice field")
    length, pos = take_size(raw, 1)
    end = pos+length
    if end > len(raw) or (not nested and length > MAX_TEXT):
        raise ValueError("Invalid invoice field")
    field = raw[pos:end]
    changed = transform(field, convert, False) if nested else convert(field)
    return b"\x0a" + varint(len(changed)) + changed + raw[end:]


def pack(raw, *, nested=False):
    try:
        return transform(raw, pack_text, nested)
    except ValueError:
        return None  # Unsupported, uppercase or noncanonical input stays byte-for-byte raw.


def unpack(raw, limit, *, nested=False):
    if len(raw) > limit:
        raise ValueError("Oversize encoded RPC")
    result = transform(raw, unpack_text, nested)
    if len(result) > limit:
        raise ValueError("Oversize restored RPC")
    return result
