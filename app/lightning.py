"""Fixed-amount BOLT11 through local Barkd. Only Bark signs or settles."""
from datetime import datetime
import os
import time
import queue
import lnwatch
import re
import secrets

from onchain import history as movements, history_digest

from renewal import outputs
from routes import lightning_enabled, network


def parse_invoice(wallet, text, now, limit):
    """Restrict input before Bark parses the invoice and checks its network."""
    if (not isinstance(text,str) or len(text)>1200 or not text.isascii()
            or (text.lower()!=text and text.upper()!=text)):
        raise ValueError("Use a single BOLT11 invoice up to 1200 characters")
    prefix = "lnbc" if network()=="mainnet" else "lntbs"
    match = re.fullmatch(prefix+r"([1-9][0-9]{0,12})([munp]?)1[023456789acdefghjklmnpqrstuvwxyz]{117,}",text.lower())
    if not match:
        raise ValueError("Use a fixed-amount BOLT11 invoice for this network")
    pico = int(match[1])*{"":10**12,"m":10**9,"u":10**6,"n":1000,"p":1}[match[2]]
    sats, fraction = divmod(pico,10000)
    if fraction or not 1<=sats<=limit:
        raise ValueError(f"Use 1–{limit} whole sats")
    parsed = wallet.call("wallet/parse-destination",{"destination":text})
    options = parsed["options"]
    if (len(options)!=1 or options[0].get("kind")!="lightning" or options[0].get("errors")!=[]
            or options[0].get("requires_amount") is not False or parsed.get("amount_sat") not in (None,sats)):
        raise ValueError("Incompatible Lightning invoice")
    key = options[0].get("payment_hash")
    try:
        expiry = datetime.fromisoformat(options[0]["expires_at"])
    except (TypeError, KeyError, ValueError):
        raise ValueError("Invalid invoice expiry") from None
    if (not isinstance(key,str) or not re.fullmatch("[0-9a-f]{64}",key)
            or expiry.tzinfo is None or int(expiry.timestamp())<=now):
        raise ValueError("Missing payment hash or expired invoice")
    return sats,key,int(expiry.timestamp())


class Lightning:
    def __init__(self, engine):
        self.e = engine
        self.receive_cursor = 0
        self.cleared_cursor = 0
        self.auto_due = 0
        self.auto_scan = 0
        self.auto_seen = {}
        self.auto_checks = self.auto_wakes = 0
        self.checking = False
        self.receive_once = None
        self.display_watch = self.settled_tag = None
        self.last_receive_ms = self.last_receive_path = self.last_receive_stages = None
        self.mailbox_checks = ()
        self.review = None
        engine.db.execute("""CREATE TABLE IF NOT EXISTS lightning (
            hash TEXT PRIMARY KEY, role TEXT NOT NULL, sats INTEGER NOT NULL,
            state TEXT NOT NULL, updated INTEGER NOT NULL)""")
        engine.db.execute("""CREATE TABLE IF NOT EXISTS lightning_watch (
            hash TEXT PRIMARY KEY, deadline INTEGER NOT NULL)""")
        engine.db.execute("""CREATE TABLE IF NOT EXISTS lightning_attempt (
            hash TEXT PRIMARY KEY, prior_id INTEGER NOT NULL)""")
        columns = {col[1] for col in engine.db.execute("PRAGMA table_info(lightning_attempt)")}
        for name, kind in (("prior_history", "BLOB"), ("expires", "INTEGER"),
                           ("chain", "TEXT"), ("observed", "INTEGER")):
            if name not in columns:
                engine.db.execute(f"ALTER TABLE lightning_attempt ADD COLUMN {name} {kind}")
        engine.db.execute("UPDATE lightning SET state='uncertain' WHERE state='sending'")

    def require(self):
        if not lightning_enabled() or getattr(self.e,"relay_only",False):
            raise ValueError("Lightning requires an enabled wallet station over Tor")
        self.e.require_external()  # Includes the local Bark network check.

    def pending(self):
        return self.e.db.execute("SELECT count(*) FROM lightning WHERE role='pay' AND state NOT IN ('paid','failed','abandoned')").fetchone()[0]

    def activity(self):
        return [dict(row) for row in self.e.db.execute("""SELECT role,sats,state,updated
            FROM lightning ORDER BY updated DESC,rowid DESC LIMIT 12""")]

    def estimate(self, action, amount):
        info = self.e.wallet.call(f"fees/lightning/{action}?amount_sat={amount}")
        gross, net, fee = (info[k] for k in ("gross_amount_sat","net_amount_sat","fee_sat"))
        if (any(type(n) is not int for n in (gross,net,fee)) or fee<0 or net<=0 or
                net+fee!=gross or amount!=(net if action=="pay" else gross)):
            raise ValueError("Check the Lightning fee estimate")
        if action == "pay":
            self.check_inputs(info.get("vtxos_spent"), gross)
        return fee

    def check_inputs(self, ids, gross):
        # Reject Bark's fallback fee without inputs. An expired Ark output
        # can still fund Lightning. The invoice and HTLC have their own deadlines.
        if (not isinstance(ids, list) or not ids or
                not all(isinstance(k, str) and k for k in ids) or len(set(ids)) != len(ids)):
            raise ValueError("Bark did not identify usable Lightning inputs")
        coins = outputs(self.e.wallet)
        if not set(ids).issubset(coins) or sum(coins[k][1] for k in ids) < gross:
            raise ValueError("Check the selected Lightning inputs and available balance")

    def invoice(self, amount, limit=500, *, watch=False):
        if type(amount) is not int or not 1<=amount<=limit:
            raise ValueError(f"Use 1–{limit} sats")
        self.require()
        if watch and (not lnwatch.mainnet_receive() or os.getenv("SIDE")!="a"
                      or self.e.gateway or self.watching() or not self.idle()):
            raise ValueError("One automatic check requires idle Mainnet Station A in receive mode")
        fee = self.estimate("receive",amount)
        if watch:
            lnwatch.issuing.set()
        try:
            reply = self.e.wallet.call("lightning/receives/invoice",{"amount_sat":amount})
        finally:
            if watch:
                lnwatch.issuing.clear()
        sats, key, expiry = parse_invoice(self.e.wallet,reply["invoice"],self.e.now(),limit)
        if sats!=amount or reply["payment_hash"]!=key:
            raise ValueError("Bark invoice details did not match")
        self.e.db.execute("INSERT INTO lightning VALUES (?,'receive',?,'waiting',?)",
                          (key,sats,self.e.now()))
        if watch:
            # Bind permission to this process, paired session and invoice only.
            deadline = min(expiry, self.e.now()+lnwatch.TTL)
            self.receive_once = (key, deadline, time.monotonic()+lnwatch.TTL, self.e.radio.current)
            self.last_receive_ms = self.last_receive_path = self.last_receive_stages = None
            self.mailbox_checks = ()
        self.arm(key,expiry)
        self.auto_scan = 0
        self.auto_due = min(self.auto_due or self.e.now()+120,self.e.now()+120)
        info = dict(invoice=reply["invoice"],sats=sats,fee=fee,expires=expiry,network=network())
        if watch:
            # Bind only the current QR dialog, without publishing a payment hash.
            info["receipt_tag"] = secrets.token_hex(16)
            self.display_watch = (key, info["receipt_tag"])
            self.settled_tag = None
            info["watch_until"] = deadline
        return info

    def preflight(self, invoice, limit, expected=None):
        self.require()
        sats, key, expiry = parse_invoice(self.e.wallet,invoice,self.e.now(),limit)
        if expected is not None and key!=expected:
            raise ValueError("Invoice details changed")
        if self.e.db.execute("SELECT 1 FROM lightning WHERE hash=?",(key,)).fetchone():
            raise ValueError("Invoice already tracked here")
        status = self.e.wallet.call("lightning/sends/"+key)
        if status.get("payment_hash")!=key or status.get("state")!="unknown":
            raise ValueError("Check the prior Lightning payment")
        # An active renewal can block spending locally. Avoid a chain lookup for a useless quote.
        if self.e.pending_debits():
            raise ValueError("Check outstanding debits before paying")
        available = self.e.available()
        fee = self.estimate("pay",sats)
        if available<sats+fee:
            raise ValueError("Check outstanding debits and available balance including fees")
        return sats,key,expiry,fee

    def prepare(self, invoice, limit=500):
        self.review = None
        sats,key,expiry,fee = self.preflight(invoice,limit)
        self.review_hash = key
        self.review = dict(ticket=secrets.token_hex(16),invoice=invoice,sats=sats,fee=fee,
                           network=network(),expires=min(expiry,self.e.now()+300))
        return dict(self.review)

    def pay(self, ticket, limit=500, *, confirmed=False):
        review,self.review = self.review,None
        if network()=="mainnet" and confirmed is not True:
            raise ValueError("Confirm real bitcoin on Mainnet")
        if (not review or ticket!=review["ticket"] or review["network"]!=network() or
                self.e.now()>=review["expires"]):
            raise ValueError("Review the invoice again")
        sats,key,expiry,fee = self.preflight(review["invoice"],limit,self.review_hash)
        history = movements(self.e.wallet.call)
        prior = max(history, default=-1)
        if (fee!=review["fee"] or self.e.now()>=review["expires"] or not self.e.radio.ready()):
            raise ValueError("Review the invoice and fees again")
        # Persist the debit and its recovery evidence together before contacting Bark.
        with self.e.db:
            self.e.db.execute("BEGIN IMMEDIATE")
            self.e.db.execute("INSERT INTO lightning VALUES (?,'pay',?,'sending',?)",
                              (key,sats,self.e.now()))
            self.e.db.execute("""INSERT INTO lightning_attempt
                (hash,prior_id,prior_history,expires,chain,observed) VALUES (?,?,?,?,?,0)""",
                (key,prior,history_digest(history),expiry,network()))
            self.arm(key)
        self.auto_due = self.auto_scan = 0
        self.e.publish_sending()
        state = "uncertain"
        try:
            reply = self.e.wallet.call("lightning/pay",{"destination":review["invoice"]})
            self.observed(key)
            if reply.get("payment_hash")==key:
                state = self.status(key,"pay",sats)
        except Exception:
            # A lost response can follow settlement. Never submit again.
            pass
        self.update(key,state)
        return dict(state=state,sats=sats)

    def verified_failure(self,key,sats):
        # Bark 0.9.3 returns unknown both for unseen and revoked sends.
        # Only a new, uniquely matching, fully recovered failure is final.
        attempt = self.e.db.execute("SELECT prior_id FROM lightning_attempt WHERE hash=?",
                                    (key,)).fetchone()
        if attempt is None:
            return False
        history = self.e.wallet.call("history")
        if not isinstance(history,list):
            return False
        matches = [m for m in history if m.get("subsystem")=={"name":"bark.lightning_send","kind":"send"}
                   and (m.get("metadata") or {}).get("payment_hash")==key]
        if len(matches)!=1:
            return False
        m = matches[0]
        if (type(m.get("id")) is not int or m["id"]<=attempt[0] or m.get("status")!="failed"
                or m.get("exited_vtxos")!=[] or m["metadata"].get("payment_preimage") is not None
                or type(m.get("intended_balance_sat")) is not int or m["intended_balance_sat"]!=-sats
                or type(m.get("effective_balance_sat")) is not int or m["effective_balance_sat"]!=0):
            return False
        pending = self.e.wallet.call("wallet/balance").get("pending_lightning_send_sat")
        if type(pending) is not int or pending!=0:
            return False
        htlcs = m["metadata"].get("htlc_vtxos")
        ids = m.get("output_vtxos" if htlcs else "input_vtxos")
        if (not isinstance(htlcs,list) or not isinstance(ids,list) or not ids
                or not all(isinstance(i,str) and i for i in ids+htlcs)):
            return False
        return set(ids).issubset(outputs(self.e.wallet))

    def observed(self,key):
        self.e.db.execute("UPDATE lightning_attempt SET observed=1 WHERE hash=? AND observed=0",(key,))

    def status(self,key,role,sats):
        path = "lightning/sends/" if role=="pay" else "lightning/receives/"
        info = self.e.wallet.call(path+key)
        if info.get("payment_hash")!=key:
            return "uncertain"
        if role=="pay":
            if info.get("state")!="unknown" or info.get("preimage") is not None:
                self.observed(key)
            if info.get("state")=="paid":
                return "paid"
            if (info.get("state")=="unknown" and info.get("preimage") is None
                    and self.verified_failure(key,sats)):
                return "failed"
            if info.get("state") in ("revocable-htlcs","revocation-stuck"):
                return info["state"]
            if info.get("state") in ("start","inputs-locked","htlc-received","payment-initiated"):
                return "pending"
            return "uncertain"
        if info.get("state")=="settled":
            return "settled" if type(info.get("amount_sat")) is int and info["amount_sat"]==sats else "uncertain"
        return "waiting"

    def update(self,key,state):
        if state=="settled" and self.display_watch and self.display_watch[0]==key:
            self.settled_tag = self.display_watch[1]
            self.display_watch = None
        if state=="settled" and self.receive_once and self.receive_once[0]==key:
            self.receive_once = None
        self.e.db.execute("UPDATE lightning SET state=?,updated=? WHERE hash=? AND state!=?",
                          (state,self.e.now(),key,state))
        self.e.wallet.report_due = 0

    def arm(self,key,expiry=None):
        if lnwatch.enabled() and network()=="signet":
            deadline = self.e.now()+lnwatch.TTL
            self.e.db.execute("DELETE FROM lightning_watch WHERE deadline<=?",(self.e.now(),))
            self.e.db.execute("INSERT INTO lightning_watch VALUES (?,?)",
                              (key,min(deadline,expiry) if expiry else deadline))

    def idle(self):
        return self.e.pending_debits()==0 and self.e.wallet.pending_round==0

    def watch_valid(self, watch):
        _, deadline, until, link = watch
        return (self.e.now()<deadline and time.monotonic()<until
                and self.e.radio.ready() and link is self.e.radio.current)

    def watching(self):
        if self.receive_once and not self.watch_valid(self.receive_once):
            self.receive_once = None
        return self.receive_once is not None

    def after_mailbox(self):
        # Bark may claim an incoming Lightning payment during the regular
        # mailbox sync. Read only this invoice locally, even if B's wait failed.
        if not self.watching() or not lnwatch.mainnet_receive():
            return
        # The local claim may commit just after the mailbox call returns.
        now = time.monotonic()
        self.mailbox_checks = (now+1, now+5)
        self.local_receipt()

    def local_receipt(self):
        key = self.receive_once[0]
        row = self.e.db.execute("""SELECT sats FROM lightning WHERE hash=?
            AND role='receive' AND state IN ('waiting','uncertain')""", (key,)).fetchone()
        if not row:
            return
        try:
            state = self.status(key, "receive", row["sats"])
        except Exception:
            return  # A missing local receipt must not interrupt Ark reconciliation.
        if state=="settled":
            self.update(key, state)
            return True

    def receive_hint(self, sync_mailbox, read_ready, wait_ready):
        e = self.e
        armed = self.watching()
        if armed and self.mailbox_checks and time.monotonic() >= self.mailbox_checks[0]:
            self.mailbox_checks = self.mailbox_checks[1:]
            if self.local_receipt():
                return True
        for _ in range(12):
            try:
                ident = e.radio.current.ln_ready.get_nowait()
            except queue.Empty:
                break
            if not armed or ident!=lnwatch.token(bytes.fromhex(self.receive_once[0])):
                continue
            watch = self.receive_once
            key, _, until, _ = watch
            self.receive_once = None  # Consume before any RPC, even on failure.
            row = e.db.execute("""SELECT sats FROM lightning WHERE hash=?
                AND role='receive' AND state='waiting'""", (key,)).fetchone()
            if not row or not self.idle() or e.gateway or os.getenv("SIDE")!="a":
                return False
            start = time.monotonic_ns()
            self.require()
            # A delayed alert can follow a successful mailbox claim.
            current = self.status(key, "receive", row["sats"])
            if current!="waiting":
                self.update(key, current)
                return True
            self.auto_checks += 1
            self.auto_wakes += 1
            self.checking = True
            try:
                e.record("Lightning receive wakeup")
                e.publish_sending()
                if not self.watch_valid(watch) or not self.idle():
                    return False
                # Only the exact local receipt proves that Bark claimed the payment.
                stage_start = time.monotonic_ns()
                sync_mailbox()
                stages = dict(mailbox_ms=(time.monotonic_ns()-stage_start)//1_000_000,
                              queued_mailbox_ms=None, wallet_sync_ms=None)
                state = self.status(key, "receive", row["sats"])
                path = "mailbox"
                # A mailbox notice may still be in flight. Wait locally only
                # for an existing subscription, then recheck all permissions.
                if (state=="waiting" and wait_ready is not None and os.getenv("BM_LIGHTNING_GRACE")=="1"
                        and self.watch_valid(watch) and self.idle() and lnwatch.mainnet_receive()):
                    stage_start = time.monotonic_ns()
                    if wait_ready(min(.25, until-time.monotonic())):
                        stages["grace_ms"] = (time.monotonic_ns()-stage_start)//1_000_000
                        state = self.status(key, "receive", row["sats"])
                # Recovery would otherwise handle this queued read after the full sync.
                if (state=="waiting" and read_ready is not None and self.watch_valid(watch)
                        and self.idle() and lnwatch.mainnet_receive()):
                    stage_start = time.monotonic_ns()
                    if read_ready():
                        stages["queued_mailbox_ms"] = (time.monotonic_ns()-stage_start)//1_000_000
                        state = self.status(key, "receive", row["sats"])
                if (state=="waiting" and self.watch_valid(watch) and self.idle()
                        and lnwatch.mainnet_receive()):
                    # A notice may beat mailbox delivery. Use the original
                    # single sync approval only while its scope is still valid.
                    path = "wallet"
                    stage_start = time.monotonic_ns()
                    e.wallet.call("wallet/sync", {})
                    stages["wallet_sync_ms"] = (time.monotonic_ns()-stage_start)//1_000_000
                    state = self.status(key, "receive", row["sats"])
                self.update(key, state)
                if state=="settled":
                    self.last_receive_path = path
                    self.last_receive_stages = stages
                    self.last_receive_ms = round((time.monotonic_ns()-start)/1_000_000)
            finally:
                self.checking = False
                e.wallet.report_due = 0
            return True
        return False

    def tick(self, sync_mailbox=None, *, read_ready=None, wait_ready=None):
        """Offline station only. A hint can schedule sync, never a payment."""
        e = self.e
        if not lnwatch.enabled() or getattr(e,"relay_only",False) or not e.radio.ready():
            return False
        if sync_mailbox is None:
            sync_mailbox = e.sync_mailbox
        if lnwatch.mainnet_receive():
            return self.receive_hint(sync_mailbox, read_ready, wait_ready)
        now = e.now()
        notices = e.radio.current.ln_ready
        if now < self.auto_scan and notices.empty():
            return False
        self.auto_scan = now+1
        rows = e.db.execute(
            """SELECT l.hash,l.role,l.sats,l.state FROM lightning_watch w JOIN lightning l USING(hash)
               WHERE state IN ('waiting','pending','uncertain','revocable-htlcs','sending')
               AND deadline>? ORDER BY role='pay' DESC,l.rowid DESC LIMIT 12""",(now,)).fetchall()
        active = {lnwatch.token(bytes.fromhex(r["hash"])) for r in rows}
        self.auto_seen = {k:t for k,t in self.auto_seen.items() if k in active and now<t}
        wake = False
        for _ in range(12):
            try:
                ident = notices.get_nowait()
            except queue.Empty:
                break
            if ident in active and ident not in self.auto_seen:
                self.auto_seen[ident] = now+5
                wake = True
        if not active or (not wake and now<self.auto_due):
            return False
        if e.pending_debits()>self.pending():
            return False
        self.auto_wakes += int(wake)
        self.auto_checks += 1
        e.record("Lightning wakeup" if wake else "Lightning settlement check")
        self.checking = True
        try:
            e.publish_sending()
            # Bark can finish either direction via a mailbox notification.
            # Mixed activity and scheduled recovery still use the full check.
            if (wake and len(rows)==1 and rows[0]["role"]=="pay"
                    and rows[0]["state"]=="pending" and self.pending()==1):
                key, sats = rows[0]["hash"], rows[0]["sats"]
                self.require()
                state = self.status(key, "pay", sats)
                if state=="pending":
                    sync_mailbox()
                    state = self.status(key, "pay", sats)
                if state=="paid":
                    self.update(key, state)
                    return True
            if (wake and len(rows)==1 and rows[0]["role"]=="receive"
                    and rows[0]["state"]=="waiting" and not self.pending()):
                key = rows[0]["hash"]
                self.require()
                sync_mailbox()
                state = self.status(key, "receive", rows[0]["sats"])
                if state!="waiting":
                    self.update(key, state)
                    return True
            self.check(sync=True)
        finally:
            self.checking = False
            self.auto_due = e.now()+30
        self.auto_due = e.now()+(30 if self.pending() else 120)
        return True

    def check_cleared(self):
        # One read per manual check. Never sync, relock or retry an abandoned send.
        row = self.e.db.execute("""SELECT l.rowid, l.hash FROM lightning l
            JOIN lightning_attempt a USING(hash) WHERE l.state='abandoned'
            AND l.role='pay' AND a.chain=? ORDER BY l.rowid<=? DESC,l.rowid DESC LIMIT 1""",
            (network(), self.cleared_cursor)).fetchone()
        if not row:
            return
        self.cleared_cursor = row["rowid"] - 1
        try:
            info = self.e.wallet.call("lightning/sends/" + row["hash"])
        except Exception:
            return
        if isinstance(info, dict) and info.get("payment_hash") == row["hash"] and info.get("state") == "paid":
            self.update(row["hash"], "paid")
            self.e.record("Payment found after clearing · Lightning")

    def check(self, *, sync=False):
        self.require()
        # Keep checking an outstanding debit first. Rotate through open
        # invoices so an older payment can settle beyond the display limit.
        rows = self.e.db.execute("""SELECT rowid,* FROM lightning WHERE state NOT IN ('paid','settled','failed','abandoned')
            ORDER BY role='pay' DESC, rowid<=? DESC, rowid DESC LIMIT 12""",
            (self.receive_cursor,)).fetchall()
        if sync and rows:
            self.receive_once = None
            # Explicit checks also drive sends and receives without a mailbox notice.
            self.e.wallet.call("wallet/sync",{})
        for row in rows:
            if row["role"]=="receive":
                self.receive_cursor = row["rowid"]-1
            try:
                state = self.status(row["hash"],row["role"],row["sats"])
            except Exception:
                state = "uncertain"
            self.update(row["hash"],state)
        if not self.checking:
            self.check_cleared()
        return self.activity()
