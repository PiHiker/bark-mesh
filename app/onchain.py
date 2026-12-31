"""Manual Signet operations. Only the local Bark wallet may sign."""
from collections import Counter
import hashlib
import json
import re
import secrets

import chainproof

from routes import onchain_enabled

# Bark quotes a rate before selecting inputs. Use a conservative demo floor
# to reject tiny fee margins. Transactions with more inputs can cost more.
FEE_BUFFER_VBYTES = 140


def address(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"tb1(?:q[023456789acdefghjklmnpqrstuvwxyz]{38}|p[023456789acdefghjklmnpqrstuvwxyz]{58})", value):
        raise ValueError("Use a Signet P2WPKH or Taproot address")
    return value


def fingerprint(dest, sats, fee, inputs):
    # Keep raw destination and input IDs out of the reconciliation journal.
    if (not isinstance(inputs, list) or not inputs or
            any(not isinstance(v, str) or not v for v in inputs) or len(set(inputs)) != len(inputs)):
        raise ValueError("Missing or ambiguous offboard inputs")
    data = json.dumps([address(dest), sats, fee, sorted(inputs)], separators=(",", ":"))
    return hashlib.sha256(data.encode()).digest()


def history(call):
    rows = call("history")
    if not isinstance(rows, list):
        raise ValueError("Missing Bark history")
    by_id = {}
    for m in rows:
        ident = m.get("id") if isinstance(m, dict) else None
        if type(ident) is not int or ident <= 0 or ident in by_id:
            raise ValueError("Ambiguous Bark history")
        by_id[ident] = m
    return by_id


def history_digest(ids):
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode()).digest()


def unpack_ids(raw):
    if not isinstance(raw, bytes) or len(raw) % 32:
        raise ValueError("Missing Bitcoin history snapshot")
    ids = {raw[i:i+32].hex() for i in range(0, len(raw), 32)}
    if len(ids) * 32 != len(raw):
        raise ValueError("Duplicate Bitcoin history entry")
    return ids


def prior_txids(row, current):
    prior = unpack_ids(row["prior_txs"])
    # A legacy snapshot has no evidence that any prior transaction could drop out.
    raw = row["prior_unconfirmed"]
    optional = unpack_ids(raw) if raw is not None else set()
    if not optional <= prior or not prior - optional <= current.keys():
        raise ValueError("Missing prior Bitcoin transactions")
    return prior


def matches(row, movement):
    if (movement.get("subsystem") != {"name": "bark.offboard", "kind": "send_onchain"}
            or movement.get("received_on") != [] or movement.get("exited_vtxos") != []):
        return False
    try:
        target, = movement["sent_to"]
        dest = target["destination"]
        fee = movement["offchain_fee_sat"]
        amount = target["amount_sat"]
        return (dest["type"] == "bitcoin" and type(amount) is int and amount == row["sats"]
                and movement["intended_balance_sat"] == -amount and type(fee) is int and fee >= 0
                and row["digest"] == fingerprint(dest["value"], amount, fee, movement["input_vtxos"]))
    except (TypeError, KeyError, ValueError):
        return False


class Onchain:
    def __init__(self, engine):
        self.e = engine
        self.review = None
        engine.db.execute("""CREATE TABLE IF NOT EXISTS btc_payments (
            ticket TEXT PRIMARY KEY, source TEXT, sats INTEGER, state TEXT,
            updated INTEGER, txid TEXT)""")
        # Older rows lack evidence. Never infer a payment match from amount alone.
        columns = {col[1] for col in engine.db.execute("PRAGMA table_info(btc_payments)")}
        for name, kind in (("digest", "BLOB"), ("prior_id", "INTEGER"), ("movement", "INTEGER"),
                           ("prior_txs", "BLOB"), ("prior_unconfirmed", "BLOB"), ("prior_history", "BLOB")):
            if name not in columns:
                engine.db.execute(f"ALTER TABLE btc_payments ADD COLUMN {name} {kind}")
        engine.db.execute("UPDATE btc_payments SET state='uncertain' WHERE state='sending'")

    def require(self):
        if not onchain_enabled() or getattr(self.e, "relay_only", False):
            raise ValueError("Enable on-chain payments on a Signet wallet over Tor")
        self.e.require_external()

    def pending(self):
        return self.e.db.execute("""SELECT count(*) FROM btc_payments
            WHERE state IN ('sending','uncertain')""").fetchone()[0]

    def activity(self):
        return [dict(row) for row in self.e.db.execute("""SELECT source,sats,updated,
            CASE WHEN state='uncertain' AND movement IS NOT NULL THEN 'pending'
                 ELSE state END AS state
            FROM btc_payments ORDER BY updated DESC,rowid DESC LIMIT 10""")]

    def receive(self):
        self.require()
        result = self.e.wallet.call("onchain/addresses/next", {})
        return dict(network="signet", address=address(result["address"]))

    def reconcile(self, pending):
        db = self.e.db
        rows = db.execute("""SELECT * FROM btc_payments WHERE source='ark'
            AND state IN ('uncertain','submitted','abandoned') AND digest IS NOT NULL
            AND prior_id IS NOT NULL""").fetchall()
        if not rows:
            return
        movements = history(self.e.wallet.call)
        attempts = Counter(r["digest"] for r in rows)
        active = Counter(r["digest"] for r in rows if r["state"] != "abandoned")
        for row in rows:
            # The Ark digest binds exact inputs, amount, fee and destination.
            # One completed spend consumes those inputs once. If a cleared
            # attempt overlaps it, reconcile only the single open row.
            duplicate = row["movement"] is None and attempts[row["digest"]] > 1
            if duplicate and (row["state"] == "abandoned" or active[row["digest"]] != 1):
                continue
            ids = [i for i, m in movements.items() if i > row["prior_id"] and matches(row, m)]
            if len(ids) != 1 or row["movement"] not in (None, ids[0]):
                continue
            ident = ids[0]
            if db.execute("SELECT 1 FROM btc_payments WHERE movement=? AND ticket!=?",
                          (ident, row["ticket"])).fetchone():
                continue
            m = movements[ident]
            meta = m.get("metadata")
            if not isinstance(meta, dict):
                continue
            txid = meta.get("offboard_txid")
            if row["txid"] and txid != row["txid"]:
                continue
            if txid is not None and (not isinstance(txid, str) or not re.fullmatch("[0-9a-f]{64}", txid)):
                continue
            effective = m.get("effective_balance_sat")
            if type(effective) is not int or type(pending) is not int:
                continue
            gross = row["sats"] + m["offchain_fee_sat"]
            if m.get("status") == "pending" and effective == -gross and pending == gross:
                if row["state"] != "uncertain" or row["movement"] is not None:
                    continue
                # Older builds must still see this as a spending block.
                state = "uncertain"
            elif m.get("status") == "successful" and effective == -gross and txid and pending == 0:
                # Bark can accept a mempool transaction when configured for zero
                # confirmations. Only a local chain record proves a block was seen.
                state = "settled"
            elif (m.get("status") == "failed" and effective == pending == 0
                  and txid is None and "offboard_tx" not in meta):
                state = "failed"
            else:
                continue
            if (duplicate or row["state"] == "abandoned") and state != "settled":
                continue
            db.execute("""UPDATE btc_payments SET state=?,movement=?,txid=?,updated=?
                          WHERE ticket=?""", (state, ident, txid, self.e.now(), row["ticket"]))

            if row["state"] == "abandoned":
                self.e.record("Payment found after clearing · Ark offboard")

    def reconcile_bitcoin(self, rows, txs):
        db = self.e.db
        attempts = Counter((r["digest"], r["sats"]) for r in rows)
        for row in rows:
            if attempts[row["digest"], row["sats"]] != 1:
                continue
            try:
                prior = prior_txids(row, txs)
            except ValueError:
                continue
            txid = chainproof.matching_tx(row, prior, txs)
            if not txid or db.execute("SELECT 1 FROM btc_payments WHERE txid=?", (txid,)).fetchone():
                continue
            db.execute("""UPDATE btc_payments SET state='confirmed',updated=?,txid=?,
                prior_txs=NULL,prior_unconfirmed=NULL WHERE ticket=? AND state=?""",
                (self.e.now(), txid, row["ticket"], row["state"]))
            if row["state"] == "abandoned":
                self.e.record("Payment found after clearing · Bitcoin")

    def status(self, sync=False, *, scan=False):
        self.require()
        call = self.e.wallet.call
        pending = call("wallet/balance")["pending_offboard_sat"]
        if sync and pending:
            # Only the explicit resume path may advance the whole wallet.
            call("wallet/sync", {})
            pending = call("wallet/balance")["pending_offboard_sat"]
        if scan or sync:
            call("onchain/sync", {})
        self.reconcile(pending)
        balance = call("onchain/balance")
        db = self.e.db
        unresolved = db.execute("""SELECT * FROM btc_payments WHERE source='bitcoin'
            AND state IN ('uncertain','abandoned') AND prior_txs IS NOT NULL AND digest IS NOT NULL
            AND txid IS NULL""").fetchall() if scan or sync else []
        tracked = db.execute("""SELECT DISTINCT txid FROM btc_payments
            WHERE state IN ('submitted','settled')""").fetchall()
        if unresolved or tracked:
            txs = chainproof.transactions(call)
            self.reconcile_bitcoin(unresolved, txs)
            for (txid,) in tracked:
                if txid in txs and chainproof.confirmed(txs[txid]):
                    db.execute("""UPDATE btc_payments SET state='confirmed', updated=?
                        WHERE txid=? AND state IN ('submitted','settled')""", (self.e.now(), txid))
        return dict(network="signet", activity=self.activity(), pending_offboard_sat=pending, **{
            key: balance[key] for key in ("total_sat", "trusted_spendable_sat", "confirmed_sat",
                                         "trusted_pending_sat", "untrusted_pending_sat", "immature_sat")})

    def quote(self, source, dest, sats):
        self.require()
        if source not in ("ark", "bitcoin") or type(sats) is not int or not 330 <= sats <= 500:
            raise ValueError("Choose Ark or Bitcoin and 330–500 Signet sats")
        address(dest)
        self.e.check_spending()
        call = self.e.wallet.call
        opts = call("wallet/parse-destination", {"destination": dest})["options"]
        if (len(opts) != 1 or opts[0].get("kind") != "onchain" or opts[0].get("errors") != []
                or opts[0].get("requires_amount") is not True):
            raise ValueError("Invalid Signet destination")
        if source == "bitcoin":
            rate = call("fees/onchain")["regular_sat_per_vb"]
            if type(rate) is not int or rate <= 0:
                raise ValueError("Missing Bitcoin fee rate")
            buffer_sat = rate * FEE_BUFFER_VBYTES
            available = call("onchain/balance")["trusted_spendable_sat"]
            if type(available) is not int or available < sats + buffer_sat:
                raise ValueError(f"Need at least {sats + buffer_sat} spendable sats "
                                 f"including a {buffer_sat}-sat fee buffer")
            return dict(rate=rate, fee_buffer_sat=buffer_sat)
        result = call(f"fees/send-onchain?address={dest}&amount_sat={sats}")
        fee = result["fee_sat"]
        if (type(fee) is not int or fee < 0 or result["net_amount_sat"] != sats or
                result["gross_amount_sat"] != sats + fee or not result["vtxos_spent"]):
            raise ValueError("Invalid offboard estimate")
        if self.e.available() < sats + fee:
            raise ValueError("Insufficient available Ark funds")
        return dict(fee=fee, gross=sats + fee,
                    digest=fingerprint(dest, sats, fee, result["vtxos_spent"]))

    def prepare(self, source, dest, sats):
        self.review = None
        estimate = self.quote(source, dest, sats)
        self.review = dict(network="signet", ticket=secrets.token_hex(16), source=source,
                           address=dest, sats=sats, expires=self.e.now()+300, **estimate)
        return {k: v for k, v in self.review.items() if k != "digest"}

    def pay(self, ticket):
        r = self.review
        if not r or r["ticket"] != ticket or self.e.now() >= r["expires"]:
            raise ValueError("Review the payment again")
        self.review = None
        source, dest, sats = r["source"], r["address"], r["sats"]
        quote = self.quote(source, dest, sats)
        call = self.e.wallet.call
        movements = history(call) if source == "ark" else None
        prior = max(movements, default=0) if movements is not None else None
        prior_txs = unconfirmed = None
        if source == "bitcoin":
            txs = chainproof.transactions(call)
            prior_txs = b"".join(bytes.fromhex(k) for k in txs)
            # Bark 0.9.3 explicitly reports null for unconfirmed transactions.
            unconfirmed = b"".join(bytes.fromhex(k) for k, tx in txs.items()
                                   if tx.get("confirmation", False) is None)
        if (any(r[k] != v for k, v in quote.items()) or self.e.now() >= r["expires"]
                or not self.e.radio.ready()):
            raise ValueError("Fee, inputs or connection changed. Review again")
        ark = source == "ark"
        db = self.e.db
        db.execute("""INSERT INTO btc_payments (ticket,source,sats,state,updated,digest,prior_id,
                        prior_txs,prior_unconfirmed,prior_history) VALUES (?,?,?,'sending',?,?,?,?,?,?)""",
                   (ticket, source, sats, self.e.now(), quote["digest"] if ark else chainproof.script_digest(dest),
                    prior, prior_txs, unconfirmed, history_digest(movements) if ark else None))
        self.e.publish_sending()
        try:
            result = self.e.wallet.call("wallet/send-onchain" if ark else "onchain/send",
                                        dict(destination=dest, amount_sat=sats))
            txid = result["offboard_txid" if ark else "txid"]
            ident = result["movement_id"] if ark else None
            if ark and (type(ident) is not int or ident <= prior):
                raise ValueError("Invalid offboard movement")
            if not re.fullmatch("[0-9a-f]{64}", txid):
                raise ValueError("Invalid transaction ID")
        except Exception:
            db.execute("UPDATE btc_payments SET state='uncertain',updated=? WHERE ticket=?",
                       (self.e.now(), ticket))
            raise RuntimeError("Submission uncertain. Check Bark before spending again") from None
        finally:
            self.e.wallet.report_due = 0
        db.execute("""UPDATE btc_payments SET state='submitted',txid=?,movement=?,updated=?,prior_txs=NULL,prior_unconfirmed=NULL
                      WHERE ticket=?""", (txid, ident, self.e.now(), ticket))
        return dict(network="signet", state="submitted", source=source, sats=sats)
