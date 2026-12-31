"""Operator-only review of an unbound send. Never submit or repeat a debit."""
import re
import secrets

from chainproof import confirmed as mined, transactions, unrelated_deposit
from onchain import history, history_digest, prior_txids
from renewal import movement_ids
from routes import network


def candidate(e, kind):
    if e.pending_debits() != 1 or e.unresolved():
        raise ValueError("Need one unresolved debit and no open peer payment")
    if kind == "lightning":
        e.lightning.require()
        row = e.db.execute("""SELECT l.hash AS ref, l.sats, l.updated, a.prior_history,
                a.prior_id, a.expires, a.chain FROM lightning l JOIN lightning_attempt a USING(hash)
                WHERE l.role='pay' AND l.state='uncertain' AND a.observed=0""").fetchone()
        if row and (row["chain"] != network() or not row["expires"] or e.now() < row["expires"]):
            raise ValueError("Wait for the original invoice to expire on its network")
    elif kind in ("ark", "bitcoin"):
        e.onchain.require()
        row = e.db.execute("""SELECT ticket AS ref, * FROM btc_payments WHERE source=?
            AND state='uncertain' AND movement IS NULL AND txid IS NULL AND digest IS NOT NULL""",
                           (kind,)).fetchone()
    else:
        raise ValueError("Choose bitcoin, ark or lightning")
    if not row or row["prior_txs" if kind == "bitcoin" else "prior_history"] is None:
        raise ValueError("No unbound attempt with complete pre-send evidence")
    if e.now() < row["updated"] + 600:
        raise ValueError("Wait ten minutes after the last state change")
    return row


def review(e, kind):
    e.debit_review = None
    row = candidate(e, kind)
    ticket = secrets.token_hex(16)
    deadline = e.now() + 300
    e.debit_review = (ticket, network(), kind, dict(row), deadline)
    warning = "Verify unpaid independently. Clearing syncs the wallet and only releases local tracking."
    if kind == "bitcoin" and row["prior_unconfirmed"]:
        warning += " Earlier unconfirmed transactions may have disappeared. Check replacements before clearing."
    return dict(ticket=ticket, expires=deadline, network=network(), source=kind, sats=row["sats"],
                updated=row["updated"], warning=warning)


def unrelated_movement(move, meta):
    change = move.get("effective_balance_sat")
    if type(change) is not int or move.get("sent_to") != [] or move.get("exited_vtxos") != []:
        return False
    subsystem = move.get("subsystem")
    if not isinstance(subsystem, dict) or subsystem.get("name") in ("bark.offboard", "bark.lightning_send"):
        return False
    if move["status"] in ("failed", "canceled"):
        return (subsystem in ({"name": "bark.arkoor", "kind": "receive"},
                              {"name": "bark.lightning_receive", "kind": "receive"})
                and change == 0 and move.get("input_vtxos") == [] and move.get("output_vtxos") == [])
    if subsystem == {"name": "bark.round", "kind": "refresh"}:
        # Bark 0.9.3 records the fee as the entire net debit and adds the
        # funding txid and replacement outputs on successful completion.
        fee, intended = move.get("offchain_fee_sat"), move.get("intended_balance_sat")
        old, new = movement_ids(move, "input_vtxos"), movement_ids(move, "output_vtxos")
        funding = meta.get("funding_txid")
        return (type(fee) is int and fee >= 0 and change == -fee
                and type(intended) is int and intended == 0 and move.get("received_on") == []
                and isinstance(funding, str) and re.fullmatch("[0-9a-f]{64}", funding) is not None
                and old and new and len(set(old + new)) == len(old) + len(new))
    return (change > 0 and move.get("input_vtxos") == []
            and isinstance(move.get("received_on"), list) and bool(move["received_on"]))


def verify_history(row, moves):
    prior = row["prior_id"]
    if (type(prior) is not int or history_digest(i for i in moves if i <= prior) != row["prior_history"]
            or any(m.get("status") not in ("failed", "successful", "canceled") for m in moves.values())):
        raise ValueError("Missing or pending Bark history")
    for ident, move in moves.items():
        meta = move.get("metadata", {})
        if not isinstance(meta, dict) or meta.get("payment_hash") == row["ref"]:
            raise ValueError("A related payment exists. Check Bark")
        if ident > prior and not unrelated_movement(move, meta):
            raise ValueError("Movement since review. Reconcile in Bark")


def abandon(e, ticket, *, confirmed=False):
    pending, e.debit_review = getattr(e, "debit_review", None), None
    if (not pending or ticket != pending[0] or pending[1] != network() or e.now() >= pending[4]
            or (network() == "mainnet" and confirmed is not True)):
        raise ValueError("Review the unresolved debit again")
    _, _, kind, original, _ = pending
    row = candidate(e, kind)
    if dict(row) != original:
        raise ValueError("Debit changed during review")
    call = e.wallet.call
    call("wallet/sync", {})
    if kind == "bitcoin":
        call("onchain/sync", {})
        txs = transactions(call)
        prior = prior_txids(row, txs)
        if (any(not mined(t) for t in txs.values())
                or any(not unrelated_deposit(row, txs[k]) for k in txs.keys() - prior)):
            raise ValueError("Bitcoin history changed or has unconfirmed transactions")
    else:
        verify_history(row, history(call))
    if kind == "lightning":
        info = call("lightning/sends/" + row["ref"])
        if (info.get("payment_hash") != row["ref"] or info.get("state") != "unknown"
                or info.get("preimage", False) is not None or info.get("invoice", False) is not None):
            raise ValueError("Check the Lightning payment in Bark")
    balance = call("wallet/balance")
    for field in ("pending_lightning_send_sat", "pending_offboard_sat", "pending_arkoor_send_sat",
                  "pending_in_round_sat", "pending_board_sat"):
        if type(balance.get(field)) is not int or balance[field] != 0:
            raise ValueError("Pending or incomplete Bark balance")
    if e.now() >= pending[4] or not e.radio.ready() or dict(candidate(e, kind)) != original:
        raise ValueError("Check the connection and review again")
    if kind == "lightning":
        sql = """UPDATE lightning SET state='abandoned',updated=?
                 WHERE hash=? AND role='pay' AND state='uncertain'"""
    else:
        sql = """UPDATE btc_payments SET state='abandoned',updated=?,prior_txs=NULL,prior_unconfirmed=NULL
                 WHERE ticket=? AND state='uncertain' AND txid IS NULL AND movement IS NULL"""
    if e.db.execute(sql, (e.now(), row["ref"])).rowcount != 1:
        raise ValueError("Attempt changed")
    e.record("Operator cleared local debit tracking after review")
    return dict(source=kind, state="abandoned", sats=row["sats"])
