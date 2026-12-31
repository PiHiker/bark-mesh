"""Match a local Bark 0.9.3 WalletTxInfo after a lost Signet send response."""
import hashlib
import re


def script_digest(address):
    # Only called for a P2WPKH/P2TR destination already validated by Bark.
    alphabet = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    program = 0
    for c in address[4:-6]:
        program = (program << 5) | alphabet.index(c)
    if address.startswith("tb1p"):
        script = b"\x51\x20" + (program >> 4).to_bytes(32, "big")
    else:
        script = b"\x00\x14" + program.to_bytes(20, "big")
    return hashlib.sha256(script).digest()


def transactions(call):
    records = call("onchain/transactions")
    if not isinstance(records, list):
        raise ValueError("Missing Bitcoin transaction history")
    by_id = {}
    for tx in records:
        key = tx.get("txid") if isinstance(tx, dict) else None
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key) or key in by_id:
            raise ValueError("Ambiguous Bitcoin transaction history")
        by_id[key] = tx
    return by_id


def confirmed(tx):
    block = tx.get("confirmation")
    return (isinstance(block, dict) and type(block.get("height")) is int
            and block["height"] > 0 and isinstance(block.get("hash"), str)
            and re.fullmatch("[0-9a-f]{64}", block["hash"]) is not None)


def outputs(tx):
    """Extract serialized outputs and verify the txid without witness bytes."""
    text = tx.get("tx")
    if not isinstance(text, str) or not 120 <= len(text) <= 800000 or not re.fullmatch("[0-9a-f]+", text):
        raise ValueError("Invalid wallet transaction")
    raw = bytes.fromhex(text)
    pos = 0

    def read(n):
        nonlocal pos
        if n > len(raw) - pos:
            raise ValueError("Short wallet transaction")
        pos += n
        return raw[pos-n:pos]

    def size():
        n = read(1)[0]
        if n < 253:
            return n
        value = int.from_bytes(read(1 << (n-252)), "little")
        if value < (253, 65536, 4294967296)[n-253] or value > len(raw):
            raise ValueError("Invalid transaction count")
        return value

    version = read(4)
    witness = raw[pos:pos+2] == b"\x00\x01"
    if witness:
        read(2)
    start = pos
    count = size()
    if not count:
        raise ValueError("Missing inputs")
    for _ in range(count):
        read(36)
        read(size())
        read(4)
    result = [(int.from_bytes(read(8), "little"), read(size())) for _ in range(size())]
    base = version + raw[start:pos]
    if witness:
        for _ in range(count):
            for _ in range(size()):
                read(size())
    digest = hashlib.sha256(hashlib.sha256(base + read(4)).digest()).digest()
    if pos != len(raw) or not result or digest[::-1].hex() != tx["txid"]:
        raise ValueError("Inconsistent wallet transaction")
    return result


def unrelated_deposit(row, tx):
    """Exclude a positive net change that also pays the reviewed destination."""
    change = tx.get("balance_change_sat")
    fee = tx.get("onchain_fee_sat", 0)
    if (type(change) is not int or change <= 0 or not confirmed(tx)
            or tx.get("is_cpfp") is not False or type(fee) is not int or fee < 0):
        return False
    try:
        payments = outputs(tx)
    except ValueError:
        return False
    return (change <= sum(amount for amount, _ in payments)
            and all(hashlib.sha256(script).digest() != row["digest"] for _, script in payments))


def matching_tx(row, prior, current):
    """Only a unique new confirmed payment with an exact wallet debit counts."""
    match = None
    for key in current.keys() - prior:
        tx = current[key]
        change = tx.get("balance_change_sat")
        if type(change) is not int:
            return None
        if change >= 0:
            if not unrelated_deposit(row, tx):
                return None
            continue
        fee = tx.get("onchain_fee_sat")
        if (not confirmed(tx) or tx.get("is_cpfp") is not False
                or type(fee) is not int or fee < 0):
            return None
        try:
            amounts = [n for n, script in outputs(tx)
                       if hashlib.sha256(script).digest() == row["digest"]]
        except ValueError:
            return None
        # A later unrelated spend must not hide a late confirmation. Only a
        # cleared attempt can ignore it. Never weaken an active spending lock.
        if not amounts and row["state"] == "abandoned":
            continue
        if match or amounts != [row["sats"]] or change != -row["sats"]-fee:
            return None
        match = key
    return match
