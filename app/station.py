"""A single writer for the radio, payment journal and operator socket."""
import json
import os
from pathlib import Path
import queue
import re
import selectors
import socket
import threading
import time

from bark import Bark, BarkError
from engine import Engine
from radio import Radio
from recovery import Recovery
import lnwatch
import debit
from renewal import Renewal
from routes import chain_burst_enabled, relay_only_enabled, checked_host, require_loopback, network, egress, lightning_enabled, onchain_enabled

CONTROL = "/tmp/control.sock"
REPORT = Path("/report/status.json")


def bind_pair(engine):
    db = engine.db
    db.execute("CREATE TABLE IF NOT EXISTS chain_binding (name TEXT NOT NULL)")
    row = db.execute("SELECT name FROM chain_binding").fetchone()
    if not row:
        if network() == "mainnet" and db.execute(
                "SELECT 1 FROM payments UNION ALL SELECT 1 FROM external_ark LIMIT 1").fetchone():
            raise RuntimeError("Refusing to import an unmarked payment journal")
        db.execute("INSERT INTO chain_binding VALUES (?)", (network(),))
    elif row[0] != network():
        raise RuntimeError("Wrong network for this payment journal")
    pair = tuple(os.environ[k] for k in ("OWN", "PEER", "PIN"))
    db.execute("CREATE TABLE IF NOT EXISTS pairing (own TEXT, peer TEXT, pin TEXT)")
    row = db.execute("SELECT * FROM pairing").fetchone()
    if row is None:
        db.execute("INSERT INTO pairing VALUES (?,?,?)", pair)
    elif tuple(row) != pair:
        # Meshtastic 2.8 derives node numbers from the existing identity key.
        # Require an explicit, one-time migration anchored to both old pins.
        old_own, old_peer, old_pin = row
        current = engine.radio.radio
        expected = os.getenv("BM_PAIR_MIGRATE_OWN_PIN", "")
        previous = os.getenv("BM_PAIR_MIGRATE_FROM", "")
        if (previous != f"{old_own}:{old_peer}" or
                not re.fullmatch("[a-f0-9]{64}", expected) or
                old_pin != pair[2] or
                current.identity_pin != expected or not current.ready() or
                current.own != int(pair[0], 16) or
                current.peer != int(pair[1], 16) or
                engine.pending_debits() or
                db.execute("SELECT count(*) FROM pairing").fetchone()[0] != 1):
            raise RuntimeError("Station journal belongs to a different pairing")
        db.execute("UPDATE pairing SET own=?, peer=?, pin=?", pair)


def snapshot(e, balance, full=False):
    now = e.now()
    transfers = []
    for row in e.db.execute("""SELECT p.id,kind,role,sats,state,expires,updated,movement,t.started
                            FROM payments p LEFT JOIN payment_timing t ON t.id=p.id
                            ORDER BY (role='pay' AND state IN ('sending','submitted','uncertain')) DESC,
                            updated DESC,p.rowid DESC LIMIT 30"""):
        p = dict(row)
        if p["id"] in e.recovering:
            p["state"] = "recovering"
        if not full:
            p["id"] = p["id"][:8]
        if p["expires"] <= now and p["state"] in ("offered", "available", "review", "requested"):
            p["state"] = "expired"
        transfers.append(p)
    events = [dict(row) for row in e.db.execute("SELECT * FROM log ORDER BY rowid DESC LIMIT 40")]
    pending = getattr(e.wallet, "pending_round", None)
    return dict(side=os.environ["SIDE"], as_of=now, paired=e.radio.ready(), balance=balance,
                relay_only=getattr(e,"relay_only",False),
                onchain_enabled=onchain_enabled() and not getattr(e,"relay_only",False),
                onchain=e.onchain.activity(),
                lightning_enabled=lightning_enabled() and not getattr(e,"relay_only",False),
                lightning=e.lightning.activity(),
                lightning_auto=dict(checks=e.lightning.auto_checks,wakes=e.lightning.auto_wakes,
                                    checking=e.lightning.checking,
                                    receive_only=lnwatch.mainnet_receive(),
                                    armed=e.lightning.watching(), last_receive_ms=e.lightning.last_receive_ms,
                                    last_receive_path=e.lightning.last_receive_path,
                                    last_receive_stages=e.lightning.last_receive_stages)
                    if lnwatch.enabled() and os.getenv("LINK_MODE")=="hybrid" and os.getenv("SIDE")=="a" else None,
                pending_debits=e.pending_debits(),
                pending_round=pending if type(pending) is int and pending >= 0 else None,
                renewal=e.renewal.report() if hasattr(e, "renewal") else {"state":"idle"},
                profile=os.getenv("LINK_MODE", "direct"), network=network(), egress=egress(),
                payments=transfers, events=events, external=e.external_activity())


def export(e, balance):
    tmp = REPORT.with_suffix(".tmp")
    public = snapshot(e, balance)
    tmp.write_text(json.dumps(public))
    tmp.replace(REPORT)
    private = {"payments": snapshot(e, balance, full=True)["payments"],
               "messages": [dict(r) for r in e.db.execute(
                   "SELECT * FROM messages ORDER BY rowid DESC LIMIT 50")]}
    if e.lightning.settled_tag:
        private["lightning_receipt"] = dict(tag=e.lightning.settled_tag,
            ms=e.lightning.last_receive_ms, path=e.lightning.last_receive_path)
    if hasattr(e, "inbox"):
        private["inbox"] = e.inbox.report()
    tmp.write_text(json.dumps(private))
    tmp.replace(REPORT.with_name("demo.json"))


def command(e, args):
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError("Bad arguments")
    if getattr(e,"relay_only",False) and args and args[0] not in ("status","probe","chat"):
        raise ValueError("This gateway has no wallet")
    confirmed = False
    if network() == "mainnet" and args and args[0] in ("debit-abandon","gift","send","approve","refresh","resend","confirm-send","confirm-gateway-fee","ln-pay","ln-sync"):
        if args[-1] != "--confirm-mainnet":
            raise ValueError("Confirm real bitcoin with --confirm-mainnet")
        confirmed = True
        args = args[:-1]
    match args:
        case ["status"]:
            balance = None if getattr(e,"relay_only",False) else e.wallet.balance()
            return dict(snapshot(e, balance, full=True), model=e.radio.model,
                        firmware=e.radio.firmware, preset=e.radio.preset)
        case ["probe"]:
            e.probe()
        case ["chat", message]:
            return {"id": e.chat(message)}
        case ["sync"]:
            e.sync()
        case ["debit-review", kind]:
            return debit.review(e, kind)
        case ["debit-abandon", ticket, "--verified-unpaid"]:
            return debit.abandon(e, ticket, confirmed=confirmed)
        case ["btc-address"]:
            return e.onchain.receive()
        case ["btc-scan"]:
            return e.onchain.status(scan=True)
        case ["btc-status"] | ["btc-sync"]:
            return e.onchain.status(sync=args[0]=="btc-sync")
        case ["btc-review", source, dest, amount] if re.fullmatch("[0-9]{3}", amount):
            return e.onchain.prepare(source,dest,int(amount))
        case ["btc-pay", ticket]:
            return e.onchain.pay(ticket)
        case ["ln-invoice", amount] if re.fullmatch("[1-9][0-9]{0,2}", amount):
            return e.lightning.invoice(int(amount))
        case ["ln-review", invoice]:
            return e.lightning.prepare(invoice)
        case ["ln-pay", ticket]:
            return e.lightning.pay(ticket, confirmed=confirmed)
        case ["ln-status"]:
            return e.lightning.check()
        case ["ln-sync"]:
            return e.lightning.check(sync=True)
        case ["inbox-mode", mode] if hasattr(e, "inbox"):
            return e.inbox.select(e.radio.current, mode)
        case ["receive-address"]:
            result = e.receive_address()
            watch = getattr(getattr(e.radio, "current", None), "mailwatch", None)
            if watch is not None and (not hasattr(e, "inbox") or e.inbox.mode != "scheduled"):
                if hasattr(e, "inbox"):
                    e.inbox.stop_until = 0  # This address requests a replacement watch.
                watch.request()
            return result
        case ["review-send", address, amount] if re.fullmatch("[1-9][0-9]{0,2}", amount):
            return e.review_destination(address, int(amount))
        case ["confirm-send" | "confirm-gateway-fee", ticket]:
            return e.send_external(ticket, confirm_mainnet=confirmed, gateway_fee=args[0]=="confirm-gateway-fee")
        case ["check-external"]:
            return e.check_external(sync=True)
        case ["external", "--abandon"]:
            return e.clear_external()
        case ["peer", "--abandon", ident] if re.fullmatch("[0-9a-f]{32}", ident):
            return e.clear_peer(ident)
        case ["refresh-info"]:
            return e.renewal.preview()
        case ["refresh", "--delegate-all"]:
            return e.renewal.start()
        case ["refresh", "--abandon"]:
            return e.renewal.poll(abandon=True)
        case ["refresh-status"]:
            return e.renewal.poll()
        case [("gift" | "send" | "request") as kind, amount, *ttl] if len(ttl) <= 1:
            return {"id": e.start(kind, int(amount), int(ttl[0]) if ttl else 15)}
        case ["check-receipt", ident] if re.fullmatch("[0-9a-f]{32}", ident):
            return e.action("check-receipt", ident)
        case [("pickup" | "approve" | "resend") as action, ident] if re.fullmatch("[0-9a-f]{32}", ident):
            e.action(action, ident)
        case _:
            raise ValueError("See ctl.py --help")
    return "ok"


def failure(e, operation, exc):
    # Never pass arbitrary exceptions, destinations or packet bodies to the LAN.
    label = str(exc) if isinstance(exc, BarkError) else type(exc).__name__
    message = f"{operation} failed ({label})"
    e.record(message)
    print(message)
    return message


def update_balance(e):
    waiting = e.wallet.started_waiting is not None
    updated = e.wallet.update_report()
    if not waiting and e.wallet.started_waiting is not None:
        e.record("Waiting for local wallet startup")
    elif updated and waiting:
        e.wallet.started_waiting = None
        e.record("Local wallet ready")
    return updated


def lightning_step(e, recovery):
    if not e.lightning.tick(recovery.sync_for_lightning, read_ready=recovery.read_ready_mailbox,
                            wait_ready=recovery.wait_for_mailbox):
        return False
    # A second radio operation can block for minutes. Publish the verified
    # state and fresh local balance before starting unrelated recovery.
    e.wallet.report_due = 0
    try:
        update_balance(e)
    except Exception as exc:
        failure(e, "Balance", exc)
    e.publish()
    return True


def demo_command(e, request):
    """Bind each browser command to the selected network and confirm real spends."""
    if not isinstance(request, dict):
        raise ValueError("Invalid demo command")
    request = dict(request)
    chain = request.pop("network", "signet")
    if chain != network():
        raise ValueError("Network changed. Check the active wallet")
    confirm = request.pop("confirm", None)
    if set(request) != {"action", "value", "nonce"}:
        raise ValueError("Invalid demo command")
    action, value, nonce = request["action"], request["value"], request["nonce"]
    if getattr(e,"relay_only",False) and action != "chat":
        raise ValueError("This gateway has no wallet")
    if not isinstance(nonce, str) or not re.fullmatch("[0-9a-f]{32}", nonce):
        raise ValueError("Missing action ID")
    if not e.radio.ready() and not (action == "approve" and e.gateway):
        raise ValueError("Radio unavailable")
    if action in ("gift", "send", "request") and type(value) is int and 1 <= value <= 100:
        args = [action, str(value)]
    elif action == "chat" and isinstance(value, str):
        args = ["chat", value]
    elif action == "renew" and isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value):
        args = ["refresh", "--delegate-all"]
    elif action in ("refresh-info", "refresh-status") and value is None:
        args = [action]
    elif (action=="btc-review" and isinstance(value,dict) and set(value)=={"source","address","sats"}
          and value["source"] in ("ark","bitcoin") and isinstance(value["address"],str)
          and type(value["sats"]) is int and 330<=value["sats"]<=500):
        args = [action,value["source"],value["address"],str(value["sats"])]
    elif action in ("ln-invoice","ln-invoice-watch") and type(value) is int and 1<=value<=100:
        if action=="ln-invoice-watch" and (chain!="mainnet" or confirm!="WATCH MAINNET"):
            raise ValueError("Confirm one automatic wallet-wide Mainnet sync")
        args = [action,str(value)]
    elif action in ("ln-review","ln-pay","btc-pay") and isinstance(value,str):
        args = [action,value]
    elif action=="btc-sync" and value=="resume":
        args = [action]
    elif action in ("ln-sync","ln-status","btc-scan","btc-status","btc-address") and value is None:
        args = [action]
    elif action == "inbox-mode" and isinstance(value, str) and hasattr(e, "inbox"):
        args = [action, value]
    elif action in ("receive-address","check-external") and value is None:
        args = [action]
    elif (action=="review-send" and isinstance(value,dict)
          and set(value)=={"address","sats"} and isinstance(value["address"],str)
          and type(value["sats"]) is int and 1 <= value["sats"] <= 100):
        args = [action, value["address"], str(value["sats"])]
    elif action in ("confirm-send","confirm-gateway-fee") and isinstance(value,str):
        args = [action, value]
    elif action in ("approve", "pickup", "check-receipt", "resend-request") and isinstance(value, str):
        row = e.get(value)
        if not row or row["sats"] > 100:
            raise ValueError("Outside demo limit")
        if action == "resend-request":
            if row["kind"] != "request" or row["role"] != "receive" or row["state"] != "requested":
                raise ValueError("Only waiting requests can be resent")
            args = ["resend", value]
        else:
            args = [action, value]
    else:
        raise ValueError("Demo limit is 1–100 sats")
    if network() == "mainnet" and args[0] in ("gift", "send", "approve", "refresh", "resend", "confirm-send", "confirm-gateway-fee", "ln-pay", "ln-sync"):
        if confirm != "MAINNET":
            raise ValueError("Confirm real bitcoin on Mainnet")
        args.append("--confirm-mainnet")
    e.db.execute("CREATE TABLE IF NOT EXISTS demo_actions (nonce TEXT PRIMARY KEY)")
    if not e.db.execute("INSERT OR IGNORE INTO demo_actions VALUES (?)", (nonce,)).rowcount:
        raise ValueError("Already submitted. Check activity")
    if action == "refresh-info":
        return e.renewal.preview(browser=True)
    if action == "renew":
        return e.renewal.start(ticket=value)
    if action=="ln-invoice-watch":
        return e.lightning.invoice(value,limit=100,watch=True)
    if action=="ln-review":
        return e.lightning.prepare(value,limit=100)
    if action=="ln-pay":
        return e.lightning.pay(value,limit=100,confirmed=confirm=="MAINNET")
    if action in ("confirm-send","confirm-gateway-fee"):
        return e.send_external(value, limit=100, confirm_mainnet=confirm=="MAINNET",
                               gateway_fee=action=="confirm-gateway-fee")
    return command(e, args)


def control(e, client, demo=False):
    client.settimeout(2)
    try:
        line = client.makefile("rb").readline(2048)
        if not line.endswith(b"\n"):
            raise ValueError("Incomplete command")
        result = {"result": (demo_command if demo else command)(e, json.loads(line))}
    except Exception as exc:
        if isinstance(exc, ValueError) and type(exc) is ValueError:
            result = {"error": str(exc)}
        else:
            result = {"error": failure(e, "Command", exc)}
    try:
        client.sendall(json.dumps(result).encode() + b"\n")
    except OSError:
        pass  # A lost client reply must never repeat a payment.


def relay_stats(link):
    path = REPORT.with_name("link.json")
    while True:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(link.report(), at=int(time.time()))))
        tmp.replace(path)
        if link.stopped.is_set():
            return
        time.sleep(2)


class StationWake:
    """Only a signal crosses this socket. The station thread still owns wallet work."""
    def __init__(self):
        self.reader, self.writer = socket.socketpair()
        self.writer.setblocking(False)
        self.reader.setblocking(False)

    def signal(self):
        try:
            self.writer.send(b"\x01")
        except OSError:
            # Already readable if full. A late signal during shutdown is harmless.
            pass

    def drain(self):
        self.reader.recv(4096)


def run():
    os.umask(0o077)
    mode = os.getenv("LINK_MODE", "direct")
    if mode not in ("direct", "hybrid"):
        raise ValueError("Unknown link mode")
    offline = mode == "hybrid" and os.environ["SIDE"] == "a"
    relay_only = relay_only_enabled(os.environ)
    chain_burst_enabled(os.environ)
    require_loopback()
    if not offline:
        checked_host("ark")
        checked_host("chain")
    REPORT.with_name("link.json").unlink(missing_ok=True)
    import arkrelay
    if os.getenv("BM_CPU", "auto") == "auto":
        print("Proof matcher", arkrelay.MATCHER.name if arkrelay.MATCHER else "python (fallback)")
    import mailwatch
    from meshlink import ReconnectingLink, ack_window, piggyback_enabled
    window = ack_window(os.getenv("BM_ACK_WINDOW", "1"))
    piggyback = piggyback_enabled(os.getenv("BM_PIGGYBACK", "0"))
    relay = mode == "hybrid"
    wake = StationWake()
    radio = ReconnectingLink(Radio(), os.environ["SIDE"],
                             arkrelay.attach if relay else lambda link: None, relay=relay,
                             window=window, piggyback=piggyback, wake=wake.signal)
    threading.Thread(target=relay_stats, args=(radio,), daemon=True).start()
    servers = arkrelay.start(radio) if offline else None
    e = Engine("/state/lab.sqlite", Bark(), radio, gateway=relay and os.environ["SIDE"] == "b")
    e.relay_only = relay_only
    if offline:
        e.gateway_fee_address = os.getenv("BM_GATEWAY_FEE_ADDRESS", "")
    if offline and egress() == "tor":
        e.inbox = mailwatch.Inbox(e.db)
    bind_pair(e)
    e.renewal = Renewal(e, automatic=os.getenv("BM_AUTO_RENEW_SIGNET") == "1")
    e.record("Station started")
    e.publish = lambda: export(e, e.wallet.last_balance)
    recovery = Recovery(e, e.publish) if offline else None
    export_at = sync_at = notice_at = 0
    with wake.reader, wake.writer, selectors.DefaultSelector() as listeners:
        listeners.register(wake.reader, selectors.EVENT_READ)
        for path in (CONTROL, "/report/demo.sock"):
            Path(path).unlink(missing_ok=True)
            server = socket.socket(socket.AF_UNIX)
            server.bind(path)
            server.listen(4)
            listeners.register(server, selectors.EVENT_READ, path != CONTROL)
        while True:
            try:
                if not e.radio.ready():
                    raise queue.Empty
                event = e.radio.events.get_nowait()
            except queue.Empty:
                pass
            else:
                try:
                    e.receive(*event)
                except Exception as exc:
                    failure(e, "Packet", exc)
                export_at = 0
            # One message per pass keeps controls and timers responsive. A drained
            # wake byte can stand for several messages, so never sleep on a backlog.
            queued = not e.radio.events.empty() and e.radio.ready()
            for selected, _ in listeners.select(0 if queued else 0.2):
                if selected.fileobj is wake.reader:
                    wake.drain()
                    continue
                client, _ = selected.fileobj.accept()
                with client:
                    control(e, client, selected.data)
                export_at = 0
            now = time.monotonic()
            if now >= notice_at:
                e.flush_notice()
                notice_at = now + 15
            try:
                if not relay_only and e.renewal.tick():
                    export_at = 0
            except Exception as exc:
                failure(e, "Renewal check", exc)
                export_at = 0
            if offline and not relay_only:
                try:
                    if lightning_step(e, recovery):
                        export_at = time.monotonic() + 3
                except Exception as exc:
                    failure(e, "Lightning settlement", exc)
                    export_at = 0
            if recovery:
                try:
                    if recovery.run():
                        export_at = e.wallet.report_due = 0
                except Exception as exc:
                    failure(e, "Recovery", exc)
                    export_at = 0
            if time.monotonic() >= sync_at and not offline and not relay_only:
                try:
                    e.sync()
                except Exception as exc:
                    failure(e, "Sync", exc)
                sync_at = time.monotonic() + 30
            if not relay_only and (not offline or radio.ready()):
                try:
                    if update_balance(e):
                        export_at = 0
                except Exception as exc:
                    failure(e, "Balance", exc)
                    export_at = 0
            now = time.monotonic()
            if now >= export_at:
                export(e, e.wallet.last_balance)
                export_at = now + 3


if __name__ == "__main__":
    run()
