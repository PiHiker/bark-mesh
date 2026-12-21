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
from renewal import Renewal
from routes import checked_host, require_loopback, network, egress

CONTROL = "/tmp/control.sock"
REPORT = Path("/report/status.json")


def bind_pair(engine):
    db = engine.db
    db.execute("CREATE TABLE IF NOT EXISTS chain_binding (name TEXT NOT NULL)")
    row = db.execute("SELECT name FROM chain_binding").fetchone()
    if not row:
        if network() == "mainnet" and db.execute("SELECT 1 FROM payments LIMIT 1").fetchone():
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
        raise RuntimeError("Station journal belongs to a different pairing")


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
                pending_debits=e.pending_debits(),
                pending_round=pending if type(pending) is int and pending >= 0 else None,
                renewal=e.renewal.report() if hasattr(e, "renewal") else {"state":"idle"},
                profile=os.getenv("LINK_MODE", "direct"), network=network(), egress=egress(),
                payments=transfers, events=events, external=e.external_activity() if network()=="signet" else [])


def export(e, balance):
    tmp = REPORT.with_suffix(".tmp")
    public = snapshot(e, balance)
    tmp.write_text(json.dumps(public))
    tmp.replace(REPORT)
    private = {"payments": snapshot(e, balance, full=True)["payments"],
               "messages": [dict(r) for r in e.db.execute(
                   "SELECT * FROM messages ORDER BY rowid DESC LIMIT 50")]}
    tmp.write_text(json.dumps(private))
    tmp.replace(REPORT.with_name("demo.json"))


def command(e, args):
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError("Bad arguments")
    if network() == "mainnet" and args and args[0] in ("gift","send","approve","refresh","resend"):
        if args[-1] != "--confirm-mainnet":
            raise ValueError("Confirm real bitcoin with --confirm-mainnet")
        args = args[:-1]
    match args:
        case ["status"]:
            return dict(snapshot(e, e.wallet.balance(), full=True), model=e.radio.model,
                        firmware=e.radio.firmware, preset=e.radio.preset)
        case ["probe"]:
            e.probe()
        case ["chat", message]:
            return {"id": e.chat(message)}
        case ["sync"]:
            e.sync()
        case ["receive-address"]:
            return e.receive_address()
        case ["review-send", address, amount] if re.fullmatch("[1-9][0-9]{0,2}", amount):
            return e.review_destination(address, int(amount))
        case ["confirm-send", ticket]:
            return e.send_external(ticket)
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


def demo_command(e, request):
    """The unlocked operator can review an external destination on Signet only."""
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
    elif network()=="signet" and action in ("receive-address","check-external") and value is None:
        args = [action]
    elif (network()=="signet" and action=="review-send" and isinstance(value,dict)
          and set(value)=={"address","sats"} and isinstance(value["address"],str)
          and type(value["sats"]) is int and 1 <= value["sats"] <= 100):
        args = [action, value["address"], str(value["sats"])]
    elif network()=="signet" and action=="confirm-send" and isinstance(value,str):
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
    if network() == "mainnet" and args[0] in ("gift", "send", "approve", "refresh", "resend"):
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
    if action == "confirm-send":
        return e.send_external(value, limit=100)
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


def run():
    os.umask(0o077)
    mode = os.getenv("LINK_MODE", "direct")
    if mode not in ("direct", "hybrid"):
        raise ValueError("Unknown link mode")
    offline = mode == "hybrid" and os.environ["SIDE"] == "a"
    require_loopback()
    if not offline:
        checked_host("ark")
        checked_host("chain")
    REPORT.with_name("link.json").unlink(missing_ok=True)
    import arkrelay
    from meshlink import ReconnectingLink, ack_window, piggyback_enabled
    window = ack_window(os.getenv("BM_ACK_WINDOW", "1"))
    piggyback = piggyback_enabled(os.getenv("BM_PIGGYBACK", "0"))
    relay = mode == "hybrid"
    radio = ReconnectingLink(Radio(), os.environ["SIDE"],
                             arkrelay.attach if relay else lambda link: None, relay=relay,
                             window=window, piggyback=piggyback)
    threading.Thread(target=relay_stats, args=(radio,), daemon=True).start()
    servers = arkrelay.start(radio) if offline else None
    e = Engine("/state/lab.sqlite", Bark(), radio, gateway=relay and os.environ["SIDE"] == "b")
    bind_pair(e)
    e.renewal = Renewal(e, automatic=os.getenv("BM_AUTO_RENEW_SIGNET") == "1")
    e.record("Station started")
    e.publish = lambda: export(e, e.wallet.last_balance)
    recovery = Recovery(e, e.publish) if offline else None
    export_at = sync_at = notice_at = 0
    with selectors.DefaultSelector() as listeners:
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
            for selected, _ in listeners.select(0.2):
                client, _ = selected.fileobj.accept()
                with client:
                    control(e, client, selected.data)
                export_at = 0
            now = time.monotonic()
            if now >= notice_at:
                e.flush_notice()
                notice_at = now + 15
            try:
                if e.renewal.tick():
                    export_at = 0
            except Exception as exc:
                failure(e, "Renewal check", exc)
                export_at = 0
            if recovery:
                try:
                    if recovery.run():
                        export_at = e.wallet.report_due = 0
                except Exception as exc:
                    failure(e, "Recovery", exc)
                    export_at = 0
            if time.monotonic() >= sync_at and not offline:
                try:
                    e.sync()
                except Exception as exc:
                    failure(e, "Sync", exc)
                sync_at = time.monotonic() + 30
            if not offline or radio.ready():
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
