"""Regenerate the GitHub charts from the adjacent aggregate CSVs."""
import csv
import sys
from html import escape
from math import log10
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
INK, SOFT, GRID = "#f2fafc", "#b7ceda", "#325166"
MINT, SKY, GOLD = "#73e5c1", "#85caff", "#ffc775"


def read(name):
    with (ROOT / (name + ".csv")).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


class Chart:
    def __init__(self, height, label, title, description):
        self.svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{height}" '
            f'viewBox="0 0 920 {height}" role="img" aria-labelledby="title desc">',
            f'<title id="title">{escape(title)}</title>',
            f'<desc id="desc">{escape(description)}</desc>',
            f'<rect width="920" height="{height}" fill="#102637" rx="18"/>',
            '<g font-family="Arial, DejaVu Sans, sans-serif">',
            '<path d="M32 35l11-16 7 10 6-7 10 13" fill="none" stroke="#73e5c1" '
            'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>',
        ]
        self.text(80, 34, label, MINT, 16, bold=True)
        self.text(32, 78, title, INK, 30, bold=True)

    def text(self, x, y, value, color=SOFT, size=18, anchor="start", bold=False):
        self.svg.append(f'<text x="{x:g}" y="{y:g}" fill="{color}" font-size="{size}" '
                        f'font-weight="{700 if bold else 400}" text-anchor="{anchor}">'
                        f'{escape(str(value))}</text>')

    def rect(self, x, y, width, height, color, radius=3):
        self.svg.append(f'<rect x="{x:g}" y="{y:g}" width="{width:.2f}" height="{height:.2f}" '
                        f'rx="{radius}" fill="{color}"/>')

    def key(self, x, y, text, color):
        self.rect(x, y-14, 14, 14, color)
        self.text(x+22, y, text)

    def save(self, name):
        path = ROOT / (name + ".svg")
        data = "\n".join(self.svg + ["</g>", "</svg>", ""]).encode("utf-8")
        if sys.argv[1:] == ["--check"]:
            if not path.is_file() or path.read_bytes() != data:
                raise SystemExit(f"{path.name} is missing or stale. Run make charts.")
        else:
            path.write_bytes(data)


def radio_bench():
    """Separate end-to-end Signet timing from the synthetic mailbox exchange."""
    payments = read("signet-check")
    assert [p["direction"] for p in payments] == ["A to B", "B to A"]
    assert all(p["balances_reconciled"] == "True" and p["preset"] == "Medium Fast"
               and p["retries"] == p["reconnects"] == "0" for p in payments)
    tests = {row["case"]: row for row in read("radio-comparison")}
    previous, compact = tests["mail-prior"], tests["mail-compact"]
    assert previous["request_bytes"] == compact["request_bytes"]
    assert all(row["retransmissions"] == "0" for row in tests.values())
    before, after = (int(row["reply_packets"]) for row in (previous, compact))
    savings = f"{1-after/before:.0%}"
    times = [int(row["offer_to_verified_s"]) for row in payments]
    chart = Chart(612, "TWO PHYSICAL RADIOS   /   MEDIUM FAST", "Signet payments over Meshtastic",
                  f"A sent 11 test sats in {times[0]} seconds and received 11 in {times[1]}. "
                  f"In a separate synthetic test, a mailbox reply fell from {before} data "
                  f"packets to {after} with compact encoding.")
    chart.text(888, 34, "21 DEC 2026", SOFT, 16, "end", True)
    chart.text(32, 108, "11 test sats each way   ·   Both balances verified   ·   Zero retries   ·   Pairing excluded")
    left, scale = 155, 8
    chart.text(left, 150, "From offer", SOFT, 17, bold=True)
    chart.text(888, 150, "From submission", SOFT, 17, "end", True)
    target = left + 60*scale
    chart.text(target, 150, "60 s target", GOLD, 17, "middle", True)
    for i, (row, seconds) in enumerate(zip(payments, times)):
        y = 167 + i*53
        color = (MINT, SKY)[i]
        chart.text(32, y+21, row["direction"].replace(" to ", " → "), color, 21, bold=True)
        chart.rect(left, y, 60*scale, 26, GRID)
        chart.rect(left, y, seconds*scale, 26, color)
        chart.text(left+seconds*scale+12, y+20, f"{seconds} s", INK, 19, bold=True)
        chart.text(888, y+21, row["submitted_to_verified_s"]+" s", INK, 20, "end", True)
    chart.svg.append(f'<path d="M{target} 160V255" stroke="{GOLD}" stroke-width="2" stroke-dasharray="5 4"/>')
    chart.rect(32, 276, 856, 1, GRID)
    chart.text(32, 312, "SEPARATE TEST   /   FOUR SYNTHETIC MESSAGES", MINT, 16, bold=True)
    chart.text(32, 353, f"Mailbox reply used {savings} fewer data packets", INK, 28, bold=True)
    chart.text(32, 382, "Both stations had matching history. A verified the same four messages with each encoding.")
    chart.text(left, 422, "One block per reply data packet", SOFT, 17, bold=True)
    chart.text(737, 422, "Payload", SOFT, 17, "end", True)
    chart.text(888, 422, "Round trip", SOFT, 17, "end", True)
    for i, (row, count, label, color) in enumerate(((previous, before, "Previous", SKY),
                                                    (compact, after, "Compact", MINT))):
        y = 440 + i*48
        chart.text(32, y+19, label, color, 19, bold=True)
        for packet in range(count):
            chart.rect(left + 9*packet, y, 7, 23, color, 1)
        chart.text(left+9*count+9, y+19, count, color, 20, bold=True)
        chart.text(737, y+19, f"{int(row['reply_bytes']):,} B", INK, 18, "end", True)
        chart.text(888, y+19, f"{float(row['elapsed_s']):.2f} s", INK, 18, "end", True)
    chart.text(32, 548, "Round trips cover one mailbox read. Packet counts exclude requests and acknowledgements.", SOFT, 16)
    chart.rect(32, 564, 856, 1, GRID)
    old, new = tests["reg-prior"], tests["reg-split"]
    chart.text(32, 594, "Registration with split DEFLATE", INK, 18, bold=True)
    chart.text(888, 594, f"{old['request_bytes']} → {new['request_bytes']} B     ·     "
               f"Request packets   {old['request_packets']} → {new['request_packets']}", MINT, 18, "end", True)
    chart.save("radio-bench")


def comparisons():
    """Each pair shares a start and end event. Scales are local to a pair."""
    chart = Chart(770, "BARKMESH   /   TWO PHYSICAL RADIOS", "Three ways to measure speed",
                  "Within each test, the two bars time the same task. Each test has its own scale.")
    chart.text(32, 114, "Compare the two bars in each section. Each section uses its own timer and scale.", size=19)

    def pair(top, title, timer, samples, note, presets):
        chart.rect(32, top, 856, 1, GRID)
        chart.text(32, top+37, title, INK, 23, bold=True)
        chart.text(32, top+68, timer, size=18)
        scale = 418 / max(seconds for _, seconds, _ in samples)
        for i, (label, seconds, display) in enumerate(samples):
            y = top+88+36*i
            color = PRESET[presets[i]]
            chart.text(32, y+19, label, INK, 19, bold=True)
            chart.rect(322, y, scale*seconds, 23, color)
            chart.text(888, y+19, display, INK, 21, "end", True)
        chart.text(32, top+180, note, size=17)

    peer = read("payments")
    samples = []
    for preset in ("Long Fast", "Medium Fast"):
        runs = [int(r["offer_s"]) for r in peer if r["preset"] == preset]
        seconds = median(runs)
        samples.append((f"{preset}  ·  {len(runs)} runs", seconds, f"{seconds:g} s"))
    pair(140, "1    Signet payment between stations",
         "11 sats · Median time from the offer until both wallets verified the payment.",
         samples, "Both directions combined. Acknowledgement settings and retries also varied.",
         ("Long Fast", "Medium Fast"))

    medium, turbo = [r for r in read("preset-radio") if r["run"] == "3"]
    for field in ("firmware", "payload_bytes", "tx_packets", "tx_bytes", "retries"):
        assert medium[field] == turbo[field]
    assert medium["payload_bytes"] == "34684"
    pair(346, "2    Radio transfer with the same payload",
         "34,684 generated bytes · From request to verified response on an already paired link.",
         [(r["preset"], float(r["elapsed_s"]), r["elapsed_s"]+" s") for r in (medium, turbo)],
         "One trial per preset. Both sent the same number of packets. No wallet was involved.",
         ("Medium Fast", "Short Turbo"))

    watch = [r for r in read("short-turbo-mainnet") if r["receive_start"] == "Wakeup"]
    assert [r["stage"] for r in watch] == ["Mailbox watch", "Shared proof hit"]
    pair(552, "3    Mainnet receipt on Short Turbo",
         "From the radio alert until Station A verified the credit. Time before the alert is excluded.",
         [(label, float(r["receive_to_credit_s"]), receive_label(r))
          for label, r in zip(("First alert", "Later alert · shared proof"), watch)],
         "One receipt each. Proof sizes, retries and the acknowledgement window changed.",
         ("Short Turbo", "Short Turbo"))
    chart.save("compare")


PRESET = {"Long Fast": "#e76624", "Medium Fast": "#338ced", "Short Turbo": "#00a888"}
CARD = "#102637"


def dot(chart, x, y, color, hollow=False):
    fill, stroke = (CARD, color) if hollow else (color, CARD)
    chart.svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{5 if hollow else 6}" fill="{fill}" '
                     f'stroke="{stroke}" stroke-width="{3 if hollow else 2}"/>')


def every_payment():
    """Keep the timing groups distinct, including approximate observations."""
    early = [float(r["approx_seconds"]) for r in read("early-payments") if r["approx_seconds"]]
    peer, renewal, compact = read("payments"), read("renewal-payments"), read("signet-check")
    received, sent = read("mainnet-timing")
    turbo = read("short-turbo-mainnet")
    signet = {r["direction"]: r for r in read("signet-2026-12-22") if r["rail"] == "Ark"}
    assert "receive" in received["activity"] and "send" in sent["activity"]
    offers = lambda rows, preset: [float(r["offer_s"]) for r in rows if r["preset"] == preset]
    credit = lambda start: [float(r["receive_to_credit_s"]) for r in turbo if r["receive_start"] == start]
    LF, MF, ST = PRESET
    sections = [
        ("Between the two stations", "offer until both wallets verify", [
            (LF, "Signet, first runs", early, True),
            (LF, "Signet", offers(peer, LF), False),
            (MF, "Signet", offers(peer, MF), False),
            (MF, "Signet, renewal tests", offers(renewal, MF), False),
            (MF, "Signet, compact replies", [float(r["offer_to_verified_s"]) for r in compact], False)]),
        ("Send to an outside wallet", "confirmation to verified local debit", [
            (MF, "Mainnet, large proof", [float(sent["elapsed_s"])], False),
            (ST, "Mainnet", [float(r["send_to_debit_s"]) for r in turbo], False),
            (ST, "Signet", [float(signet["send"]["seconds"])], False)]),
        ("Receive, starting at an inbox check", "check to verified credit", [
            (MF, "Mainnet, large proof", [float(received["elapsed_s"])], False),
            (ST, "Mainnet", credit("Inbox check"), False)]),
        ("Receive, starting at a radio alert", "alert to verified credit", [
            (ST, "Mainnet", credit("Wakeup"), True),
            (ST, "Signet", [float(signet["receive"]["seconds"])], False)]),
    ]
    total = sum(len(v) for *_, rows in sections for _, _, v, _ in rows)
    height = 214 + sum(50 + 34*len(rows) for *_, rows in sections) + 58
    chart = Chart(height, "TWO PHYSICAL RADIOS   /   DECEMBER 20–22, 2026", "Ark payments by radio preset",
                  f"{total} payments, one dot each, on a logarithmic scale of seconds. Compare rows "
                  "within a section, because each section starts and stops its timer differently.")
    chart.text(32, 110, "One dot per payment. Only compare dots within a group. Each group has its own timer.")
    for x, (name, color) in zip((39, 172, 325), PRESET.items()):
        dot(chart, x, 139, color)
        chart.text(x+15, 145, name, INK, 17)
    dot(chart, 478, 139, SOFT, True)
    chart.text(493, 145, "Estimate", INK, 17)
    left, right = 330, 715
    at = lambda s: left + (right-left)*log10(s/5)/2
    top, bottom = 194, height-72
    for s in (5, 10, 30, 60, 120, 300, 500):
        chart.rect(at(s), top, 1, bottom-top, GRID, 0)
        chart.text(at(s), top-9, f"{s} s" if s == 5 else s, SOFT, 15, "middle")
    chart.text(888, top-9, "Result", SOFT, 15, "end")
    y = top
    for title, timer, rows in sections:
        chart.rect(32, y+7, 856, 32, "#183347", 6)
        chart.text(44, y+29, title, INK, 18, bold=True)
        chart.text(876, y+29, timer, SOFT, 16, "end")
        y += 50
        for preset, label, values, hollow in rows:
            chart.text(44, y+17, f"{preset} · {label}", INK, 16)
            placed = []
            for v in sorted(values):
                assert 5 <= v <= 500
                # Move close times up or down so no payment hides another.
                room = lambda d: min([13] + [((at(v)-x)**2 + (d-e)**2)**.5 for x, e in placed])
                step = max((0, -11, 11), key=room)
                placed.append((at(v), step))
                dot(chart, at(v), y+11+step, PRESET[preset], hollow)
            # Only payments.csv has a published median. Small mixed groups show their values or range.
            if label == "Signet":
                shown = f"{median(values):g} s median" if len(values) > 1 else f"{values[0]:.2f} s"
            elif len(values) > 3:
                shown = f"{min(values):g} to {max(values):g} s"
            else:
                shown = ", ".join(f"{v:g}" for v in sorted(values)) + " s"
            chart.text(888, y+17, ("≈" if hollow else "") + shown, INK, 17, "end", True)
            y += 34
    chart.text(32, height-36, "Dots farther left are faster. The scale is logarithmic. Proof sizes and settings varied.", size=16)
    chart.text(32, height-14, "Receive times leave out the wait before the check or alert. Lightning is timed separately.", size=16)
    chart.save("evolution")


def shared_history():
    """Reply packets before and after. Includes the case that did not improve."""
    turbo = read("short-turbo-2026-12-23")
    cold, = [r for r in turbo if r["case"] == "receive-cold"]
    warm = [r for r in turbo if r["case"].startswith("receive-warm")]
    count, = {int(r["b_data_fragments"]) for r in warm}
    mail = {r["case"]: r for r in read("radio-comparison")}
    proof = read("proof-radio-2026-12-22")
    old, new = mail["mail-prior"], mail["mail-compact"]
    encoder = [("Four-message mailbox", int(old["reply_packets"]), int(new["reply_packets"]),
                float(old["elapsed_s"]), float(new["elapsed_s"]))]
    names = {"reorder": "Same proof, reordered", "large": "Large shared proof",
             "striped": "Scattered one-byte edits", "tail": "7 KiB of new data"}
    for pattern, name in names.items():
        a, b = [r for r in proof if r["pattern"] == pattern]
        assert (a["version"], b["version"]) == ("original", "revised")
        encoder.append((name, int(a["fragments"]), int(b["fragments"]), float(a["seconds"]), float(b["seconds"])))
    sections = [
        ("Without shared data, then with 28,000 bytes already available", [
            ("29.6 KB mailbox reply", int(cold["b_data_fragments"]), count, float(cold["round_trip_ms"])/1000,
             median(float(r["round_trip_ms"]) for r in warm)/1000)]),
        ("Original software compared with the revised encoder", encoder)]
    before, after = SOFT, MINT
    chart = Chart(530, "GENERATED DATA   /   TWO PHYSICAL RADIOS", "Sending less over the radio",
                  "Reply packets before and after, with the elapsed time for each exchange. Shared or repeated data "
                  "shrinks sharply. One test with new data used the same number of packets.")
    chart.text(32, 110, "Packets in one reply. Data both stations already hold does not need to be sent again.")
    dot(chart, 39, 139, before)
    chart.text(54, 145, "Before", INK, 17)
    dot(chart, 137, 139, after)
    chart.text(152, 145, "After", INK, 17)
    left, scale = 290, 2.4
    for n in (0, 50, 100, 150):
        chart.rect(left+n*scale, 180, 1, 278, GRID, 0)
        chart.text(left+n*scale, 171, f"{n} packets" if n == 0 else n, SOFT, 15, "middle")
    chart.text(888, 171, "Elapsed time", SOFT, 15, "end")
    y = 180
    for title, rows in sections:
        chart.rect(32, y+7, 856, 30, "#183347", 6)
        chart.text(44, y+28, title, INK, 17, bold=True)
        y += 48
        for name, a, b, t0, t1 in rows:
            xa, xb = left+a*scale, left+b*scale
            chart.text(44, y+17, name, INK, 17)
            chart.rect(xb, y+9, xa-xb, 4, GRID, 0)
            if a != b:
                dot(chart, xa, y+11, before)
                chart.text(xa+14, y+17, a, SOFT, 16)
            dot(chart, xb, y+11, after)
            chart.text(xb-14 if a != b else xb+14, y+17, b if a != b else f"{b}, no change",
                       INK, 16, "end" if a != b else "start", True)
            chart.text(888, y+17, f"{t0:.1f} → {t1:.1f} s", INK, 17, "end", True)
            y += 33
    chart.text(32, 490, "The first row shows one test without shared data and the median of three with shared data.", size=16)
    chart.text(32, 512, "The four-message test ran on Medium Fast. The others ran on Short Turbo.", size=16)
    chart.save("shared-history")



def receive_label(row):
    return ("≈" if row["receive_precision"] == "approximate" else "") + row["receive_to_credit_s"] + " s"


def lightning_mainnet():
    manual, local, alert, send = read("lightning-mainnet")
    receipts = (manual, local, alert)
    assert all(r["date"] == "2027-01-01" for r in (*receipts, send))
    assert all(r["direction"] == "receive" and r["bark_status"] == "settled"
               and r["amount_sats"] == manual["amount_sats"] for r in receipts)
    assert [r["start"] for r in receipts] == [
        "manual sync started", "local status check started", "Station A began handling the Lightning alert"]
    assert not local["elapsed_s"] and send["direction"] == "send" and send["bark_status"] == "paid"
    amount, fee, total = (int(send[k]) for k in ("amount_sats", "fee_sats", "debit_sats"))
    assert amount + fee == total
    sent = f'{float(send["elapsed_s"]):.2f} s'
    received = manual["amount_sats"]
    chart = Chart(380, "BITCOIN MAINNET   /   JANUARY 1, 2027", "Lightning over Meshtastic",
                  f"Station A paid {amount} sats in {sent} from submission to local confirmation. "
                  f"Bark verified three separate invoices for {received} sats each.")
    chart.rect(32, 100, 856, 1, GRID)
    chart.rect(430, 124, 1, 218, GRID)
    chart.text(32, 138, "SENT   /   ONE PAYMENT", MINT, 17, bold=True)
    chart.text(32, 193, sent, INK, 42, bold=True)
    chart.text(32, 224, "From submission to confirmation on A")
    chart.text(32, 270, f"Total debit   ·   {total} sats", INK, 21, bold=True)
    width = 354
    split = width * amount / total
    chart.rect(32, 289, split, 15, MINT)
    chart.rect(36+split, 289, width-split, 15, GOLD)
    chart.text(32, 334, f"{amount} sats sent", MINT, 18, bold=True)
    chart.text(36+width, 334, f"{fee}-sat fee", GOLD, 18, "end", True)
    chart.text(464, 138, "RECEIVED   /   THREE PAYMENTS", SKY, 17, bold=True)
    chart.text(464, 189, f"{received} sats each", INK, 32, bold=True)
    chart.text(464, 224, "Time to verify each receipt on Station A")
    for y, label, row in zip((263, 299, 335),
                             ("From manual sync", "Local status check", "From gateway alert"), receipts):
        time = f'{float(row["elapsed_s"]):.2f} s' if row["elapsed_s"] else "Untimed"
        chart.text(464, y, label, INK, 20)
        chart.text(888, y, time, SKY if row["elapsed_s"] else SOFT, 20, "end", True)
    chart.save("lightning-mainnet")


def turbo_mainnet():
    incoming, outgoing = read("mainnet-timing")
    assert all(r["network"] == "Mainnet" and r["radio_preset"] == "Medium Fast"
               for r in (incoming, outgoing))
    assert incoming["activity"] == "52-sat external receive"
    assert outgoing["activity"] == "21-sat external send"
    rows = read("short-turbo-mainnet")
    assert [r["receive_start"] for r in rows] == ["Inbox check"]*2 + ["Wakeup"]*2
    stages = {"Initial": "First trials", "Session reuse": "Reused session",
              "Mailbox watch": "Gateway alerts", "Shared proof hit": "Reused proof data"}
    assert [r["stage"] for r in rows] == list(stages)
    chart = Chart(574, "BITCOIN MAINNET   /   ARK   /   DECEMBER 21, 2026",
                  "Station A payments over two radios",
                  "One send and one separate receive on Medium Fast, then four of each on Short Turbo. "
                  "Sends end at local debit. Receives start at the inbox check or the gateway alert.")
    chart.key(32, 125, "Medium Fast", PRESET["Medium Fast"])
    chart.text(256, 125, "Send   ·   21 sats", INK, 20, bold=True)
    chart.text(536, 125, "Receive   ·   52 sats", INK, 20, bold=True)
    chart.text(256, 165, outgoing["elapsed_s"]+" s", INK, 30, bold=True)
    chart.text(536, 165, incoming["elapsed_s"]+" s", INK, 30, bold=True)
    chart.text(256, 193, "Approval to local debit")
    chart.text(536, 193, "Manual inbox check to credit")
    chart.rect(32, 215, 856, 1, GRID)
    chart.key(32, 254, "Short Turbo", PRESET["Short Turbo"])
    chart.text(256, 254, "Send", INK, 20, bold=True)
    chart.text(536, 254, "Receive", INK, 20, bold=True)
    chart.text(256, 282, "Approval to local debit")
    chart.text(536, 282, "Inbox check to credit")
    for i, row in enumerate(rows):
        y = 301 + 41*i + (40 if i >= 2 else 0)
        if i == 2:
            chart.rect(32, y-39, 856, 1, GRID)
            chart.text(536, y-15, "Radio alert to credit")
        chart.text(32, y+17, stages[row["stage"]], INK, 18)
        for x, field, label in ((256, "send_to_debit_s", row["send_to_debit_s"]+" s"),
                                (536, "receive_to_credit_s", receive_label(row))):
            width = 5 * float(row[field])
            chart.rect(x, y, width, 20, PRESET["Short Turbo"])
            chart.text(x+width+10, y+17, label, INK, 19, bold=True)
    chart.rect(32, 509, 856, 1, GRID)
    chart.text(32, 536, "Each row shows two separate payments. The ≈ symbol marks an estimate.", size=17)
    chart.text(32, 559, "Receive times exclude the wait before the inbox check or alert.", size=17)
    chart.save("short-turbo-mainnet")


def turbo_windows():
    rows = read("short-turbo-managed")
    assert [r["ack_window"] for r in rows] == ["16", "12", "8"]
    assert all(r["preset"] == "Short Turbo" and r["frame_bytes"] == "219" and
               r["hop_limit"] == r["reconnects"] == "0" for r in rows)
    chart = Chart(456, "SHORT TURBO   /   SYNTHETIC RADIO CALLS",
                  "How the acknowledgement window affected radio time",
                  "Three windows with the station reconnect handler. One call in each direction per window.")
    chart.key(32, 119, "34,684 B request A → B", MINT)
    chart.key(360, 119, "39,525 B reply B → A", SKY)
    chart.text(885, 119, "Retries A / B", SOFT, 17, "end")
    for i, r in enumerate(rows):
        top = 155+i*76
        chart.text(32, top+30, "Window "+r["ack_window"], INK, 19, bold=True)
        chart.text(884, top+30, r["retries_a"]+" / "+r["retries_b"], INK, 19, "end", True)
        for j, (field, color) in enumerate((("request_34684_s", MINT), ("reply_39525_s", SKY))):
            width = 10*float(r[field])
            y = top+26*j
            chart.rect(181, y, width, 20, color)
            chart.text(192+width, y+17, r[field]+" s", color, 18, bold=True)
    chart.rect(32, 385, 856, 1, GRID)
    chart.text(32, 412, "One trial each way · 219-byte frames · Zero hops · No reconnects", size=17)
    chart.text(32, 438, "Includes the station reconnect handler. Excludes pairing and wallet operations.", size=17)
    chart.save("short-turbo-managed")


def peer_history():
    """Keep historical estimates separate from per-direction trial medians."""
    early = read("early-payments")
    timed = read("payments")
    chart = Chart(548, "SIGNET   /   11 SATS PER TRANSFER", "How payment times changed",
                  "The first Long Fast return took about 270 seconds. The interrupted "
                  "outbound send has no comparable time. Later Medium Fast medians "
                  "were 39 seconds from A to B and 25 seconds from B to A.")
    chart.key(666, 35, "A → B", MINT)
    chart.key(793, 35, "B → A", SKY)
    chart.text(32, 110, "A signs locally and reaches Ark by radio through B.")
    left, scale = 270, 2
    for seconds in range(0, 301, 60):
        x = left + seconds*scale
        if seconds == 60:
            chart.text(x,149,"60 s target",GOLD,16,"middle",True)
            chart.svg.append(f'<path d="M{x} 160V465" stroke="{GOLD}" stroke-dasharray="6 5"/>')
        else:
            chart.text(x, 149, f"{seconds} s", SOFT, 16, "middle")
            chart.rect(x, 160, 1, 305, GRID)
    stages = [
        ("Original gateway", "Long Fast"),
        ("Early compression", "Long Fast"),
        ("Later trials", "Long Fast"),
        ("Later trials", "Medium Fast"),
    ]
    for i, (stage, preset) in enumerate(stages):
        y = 192 + i*79
        estimated = i < 2
        group = [r for r in (early if estimated else timed) if r["preset"] == preset
                 and (not estimated or r["stage"] == stage)]
        chart.text(32, y-4, preset, INK, 21, bold=True)
        subtitle = stage + " · est." if estimated else f"Median · {len(group)//2} each way"
        chart.text(32, y+20, subtitle, GOLD if estimated else SOFT, 17)
        for j, (direction, color) in enumerate((("A to B", MINT), ("B to A", SKY))):
            top = y-21 + j*27
            samples = [r for r in group if r["direction"] == direction]
            if estimated:
                row, = samples
                if not row["approx_seconds"]:
                    chart.rect(left+4,top-2,312,23,"#102637")
                    chart.text(left+9, top+14, "A → B · " + row["measurement"], SOFT, 17)
                    continue
                seconds = int(row["approx_seconds"])
            else:
                seconds = median(int(r["offer_s"]) for r in samples)
            width = seconds*scale
            chart.rect(left, top, width, 16, color)
            label = ("≈" if estimated else "") + f"{seconds:g} s"
            chart.rect(left+width+4, top-2, 80, 21, "#102637")
            chart.text(left+width+9, top+14, label, color, 18, bold=True)
    chart.rect(32, 309, 856, 1, GRID)
    chart.rect(32, 478, 856, 1, GRID)
    best = [min(int(r["offer_s"]) for r in timed if r["direction"] == direction
                and r["preset"] == "Medium Fast") for direction in ("A to B", "B to A")]
    chart.text(32, 506, "Fastest Medium Fast transfers", INK, 18, bold=True)
    chart.text(357, 506, f"A → B · {best[0]} s", MINT, 18, bold=True)
    chart.text(542, 506, f"B → A · {best[1]} s", SKY, 18, bold=True)
    chart.text(32, 532, "≈ marks an estimate. Medians use the first 18 timed trials. Four renewal trials are separate.", SOFT, 17)
    chart.save("peer-history")


def payments():
    rows = read("payments")
    long, medium = ([int(r["offer_s"]) for r in rows if r["preset"] == preset]
                    for preset in ("Long Fast", "Medium Fast"))
    assert len(long) == 4 and len(medium) == 14 and max(medium) < 60
    assert all(int(r["run"]) == n for n, r in enumerate(rows, 1))
    chart = Chart(490, "SIGNET   /   TWO PHYSICAL RADIOS", "Time to verify a payment",
                  "Seconds from offer to verification on both sides, in trial order. "
                  "All 14 Medium Fast transfers finished below the 60-second target.")
    chart.key(666, 35, "A → B", MINT)
    chart.key(793, 35, "B → A", SKY)
    chart.text(32, 108, "11 test sats per transfer  ·  Measured from offer creation  ·  Pairing excluded")
    chart.text(156, 151, "Long Fast", INK, 20, "middle", True)
    chart.text(156, 176, f"{median(long):g} s median", SOFT, 18, "middle")
    chart.text(580, 151, "Medium Fast", INK, 20, "middle", True)
    chart.text(580, 176, f"{median(medium):g} s median", SOFT, 18, "middle")
    chart.rect(258, 132, 1, 293, GRID)
    for seconds in (0, 30, 60, 90, 120):
        y = 393 - 1.5*seconds
        chart.text(55, y+6, seconds, GOLD if seconds == 60 else SOFT, 16, "end")
        if seconds == 60:
            chart.svg.append(f'<path d="M66 {y}H890" stroke="{GOLD}" stroke-dasharray="6 5"/>')
            chart.text(887, y-12, "60 s target", GOLD, 18, "end", True)
        else:
            chart.rect(66, y, 824, 1, GRID)
    for i, row in enumerate(rows):
        x = 90 + i*44 if i < 4 else 288 + (i-4)*44.5
        value = int(row["offer_s"])
        color = {"A to B": MINT, "B to A": SKY}[row["direction"]]
        top = 393 - 1.5*value
        chart.rect(x-13, top, 26, 393-top, color)
        # Keep the number clear of the dashed target line.
        inside = 45 <= value <= 60
        chart.text(x, top+21 if inside else top-7, value,
                   "#102637" if inside else INK, 17, "middle", True)
        chart.text(x, 419, row["run"], SOFT, 16, "middle")
        if int(row["observed_retries"]):
            chart.text(x,446,row["observed_retries"],GOLD,16,"middle",True)
    chart.text(55, 419, "Run", SOFT, 16, "end")
    chart.text(68, 446, "Retries", GOLD, 15, "end")
    chart.text(32,474,"Gold counts include retries on both radios during each transfer. Blank means zero.",SOFT,16)
    chart.save("payments")


def renewal_payments():
    rows = read("renewal-payments")
    assert [(r["pair"], r["direction"]) for r in rows] == [
        (pair, direction) for pair in ("1", "2") for direction in ("A to B", "B to A")]
    assert all(r["preset"] == "Medium Fast" and 0 < int(r["submit_s"]) <= int(r["offer_s"]) <= 75
               for r in rows)
    chart = Chart(432, "SIGNET   /   MEDIUM FAST", "Payments during renewal testing",
                  "Four payments verified over two physical radios. Both returns to Station A "
                  "exceeded the 60-second target. Each pair starts with a send from A.")
    chart.text(32, 110, "Offer to verification at both stations   ·   11 test sats each   ·   Pairing excluded")
    chart.key(666, 35, "A → B", MINT)
    chart.key(793, 35, "B → A", SKY)
    start, scale, base = 216, 8, 170
    for sec in range(0, 76, 15):
        x = start + scale*sec
        color = GOLD if sec == 60 else SOFT
        chart.text(x, 150, "60 s target" if sec == 60 else str(sec), color, 16, "middle", sec == 60)
        if sec != 60:
            chart.rect(x, 159, 1, 188, GRID, 0)
    for i, row in enumerate(rows):
        seq = int(row["pair"])
        secs = int(row["offer_s"])
        y = base + (i % 2)*41 + (seq-1)*101
        color = MINT if i % 2 == 0 else SKY
        if i % 2 == 0:
            chart.text(32, y+39, f"Pair {seq}", SOFT, 18, bold=True)
        chart.text(189, y+19, row["direction"].replace(" to ", " → "), color, 19, "end", True)
        chart.rect(start, y, scale*secs, 25, color, 4)
        chart.rect(start+scale*secs+6, y, 54, 24, "#102637")
        chart.text(start + scale*secs+11, y+19, f"{secs} s", INK, 19, bold=True)
    chart.svg.append('<path d="M696 159V347" stroke="#ffc775" stroke-width="2" stroke-dasharray="4 4"/>')
    chart.rect(32, 251, 856, 1, GRID)
    passes = sum(int(row["offer_s"]) < 60 for row in rows)
    retries = sum(int(row["observed_retries"]) for row in rows)
    chart.text(32, 382, f"{passes} of {len(rows)} transfers under a minute   ·   "
               f"{retries} radio retries observed   ·   Separate from the first 18 trials", SOFT, 17)
    chart.text(32,410,"During the 61 s return, a recovery mailbox update reported an error after about 32 s.",GOLD,16)
    chart.save("renewal-payments")


def mailbox():
    rows = read("mailbox")
    chart = Chart(410, "GATEWAY   /   B → A", "Mailbox replies with shared history",
                  "Four Signet payments. The gateway compared ordinary encoding with a "
                  "smaller reply made from recent registrations. Only the smaller reply traveled.")
    chart.key(555, 35, "Ordinary encoding", SKY)
    chart.key(784, 35, "Sent", MINT)
    raw = [int(row["original_bytes"]) for row in rows]
    chart.text(32, 108, f"Same reply, two encodings  ·  Payload bytes  ·  Uncompressed range {min(raw):,}–{max(raw):,} B")
    for x, caption in ((32, "Run"), (665, "Saved"), (756, "Data packets*")):
        chart.text(x, 147, caption, INK, 18, bold=True)
    chart.rect(32, 158, 856, 1, GRID)
    for i, row in enumerate(rows):
        y = 188 + i*53
        before, sent = int(row["ordinary_bytes"]), int(row["sent_bytes"])
        chart.text(32, y+5, row["run"], INK, 20, bold=True)
        for value, base, color in ((before, y-16, SKY), (sent, y+3, MINT)):
            width = value * 0.083
            chart.rect(98, base, width, 12, color)
            chart.text(109+width, base+12, f"{value:,} B", color, 16, bold=True)
        chart.text(694, y+5, f"{100*(1-sent/before):.1f}%", MINT, 20, "middle", True)
        # 208-byte frames, 16-byte radio header, 9-byte RPC header and 22 bytes of TLS.
        packets = [(n+9+22+191)//192 for n in (before, sent)]
        chart.text(817, y+5, f"{packets[0]} → {packets[1]}", INK, 20, "middle", True)
    chart.text(32, 389, "* Estimated for the reply alone. Excludes acknowledgements, retries and other calls.", SOFT, 17)
    chart.save("mailbox")


def pairing():
    rows = read("pairing")
    chart = Chart(350, "MEDIUM FAST   /   HYBRID TLS", "Time to pair the radios",
                  "Observed setup times for two consecutive sessions. Each radio sent 15 "
                  "packets in the second pairing, with no retries.")
    chart.key(560, 35, "Window of 2", SKY)
    chart.key(730, 35, "Window of 4", MINT)
    chart.text(32, 110, "208-byte frames  ·  Pairing window increased from two packets to four")
    for i, row in enumerate(rows):
        y = 163 + 70*i
        chart.text(32, y+5, "Station " + row["station"], INK, 20, bold=True)
        old, new = float(row["previous_s"]), float(row["latest_s"])
        for value, base, color in ((old, y-21, SKY), (new, y+3, MINT)):
            width = value * 15
            chart.rect(153, base, width, 16, color)
            chart.text(165+width, base+14, f"{value:.1f} s", color, 18, bold=True)
        chart.text(889, y+6, f"{old-new:.1f} s faster", MINT, 20, "end", True)
    count = sum(int(row["latest_tx_packets"]) for row in rows)
    retries = sum(int(row["latest_retries"]) for row in rows)
    chart.rect(32, 272, 856, 1, GRID)
    chart.text(32, 301, f"Second session  ·  {count} transmissions  ·  {retries} retries  ·  Payment time measured separately")
    chart.text(32,329,"Earlier Long Fast pairing on A took 135.5 s at 200 B and 95.3 s at 208 B.",SOFT,17)
    chart.save("pairing")


def mainnet_timing():
    rows = read("mainnet-timing")
    assert [r["run"] for r in rows] == ["1", "2"]
    assert [int(r["elapsed_s"]) for r in rows] == [458, 362]
    chart = Chart(440, "MAINNET   /   TWO PHYSICAL RADIOS", "First timed wallet operations",
                  "A 52-sat inbox check took 458 seconds to wallet credit. A separate 21-sat send took 362 seconds to a successful local wallet debit. Both used Medium Fast radios; the scopes differ and recipient credit is not yet confirmed.")
    chart.text(32, 112, "Medium Fast  ·  208-byte frames  ·  Four-packet window  ·  Pairing excluded")
    left, scale = 266, 1.08
    for i, row in enumerate(rows):
        y, seconds = 166 + i*84, int(row["elapsed_s"])
        color = (MINT, SKY)[i]
        chart.text(32, y+24, "52-sat receive" if i == 0 else "21-sat send", color, 20, bold=True)
        chart.text(32, y+46, "Check to credit" if i == 0 else "Confirm to debit", SOFT, 16)
        chart.rect(left, y, 570, 30, GRID)
        chart.rect(left, y, seconds*scale, 30, color)
        chart.text(left+seconds*scale+12, y+23, f"{seconds} s", INK, 19, bold=True)
        chart.text(836, y+48, row["retries"]+" retries, "+row["reconnects"]+" reconnects", SOFT, 16, "end")
    target = left+60*scale
    chart.svg.append(f'<path d="M{target:.2f} 149V316" stroke="{GOLD}" stroke-width="2" stroke-dasharray="5 4"/>')
    chart.text(target, 142, "60 s", GOLD, 16, "middle", True)
    chart.rect(32, 348, 856, 1, GRID)
    chart.text(32, 381, "Receive timing starts after repair of the earlier size-limit failure.", SOFT, 17)
    chart.text(32, 409, "Send timing ends at A's verified debit; the recipient confirms credit separately.", SOFT, 17)
    chart.save("mainnet-timing")


def mainnet_send():
    rows = read("mainnet-send")
    assert len(rows) == 5
    chart = Chart(525, "MAINNET   /   21-SAT SEND", "Where the radio bytes went",
                  "Five measured Ark calls in one Mainnet send. Bars show minimum one-way data-fragment estimates before and after encoding. Counts exclude acknowledgements, TLS splitting, and retries.")
    chart.text(32, 108, "106 KiB first registration dominates; later changed proof and delivery reuse session history.")
    left, scale = 335, .78
    for i,row in enumerate(rows):
        y = 158+i*62
        raw,wire = int(row["raw_packets"]),int(row["wire_packets"])
        before,after = int(row["raw_bytes"]),int(row["wire_bytes"])
        assert raw == (before+222)//192 and wire == (after+222)//192
        chart.text(32, y+15, row["call"], INK, 17, bold=True)
        chart.rect(left, y, raw*scale, 18, GRID)
        chart.rect(left, y, wire*scale, 18, MINT)
        chart.text(887, y+15, f"{raw} → {wire} fragments*", MINT, 17, "end", True)
        chart.text(left, y+39, f"{before:,} → {after:,} B", SOFT, 15)
    chart.rect(32, 474, 856, 1, GRID)
    chart.text(32, 503, "* Estimated one-way data fragments. The full confirm-to-debit time was 362 seconds.", SOFT, 16)
    chart.save("mainnet-send")


def mainnet_proofs():
    rows = read("mainnet-proofs")
    measured = sum(row["kind"] == "Measured" for row in rows)
    assert len(rows) == 11 and measured == 6 and [r["kind"] for r in rows] == ["Measured"]*6+["Synthetic"]*5
    chart = Chart(850, "208-BYTE FRAMES   /   FOUR-PACKET WINDOW", "Large Ark proof traffic",
                  "Six actual Mainnet radio payloads and five invented proof cases. Packet counts are minimum data-fragment estimates, excluding acknowledgements and retries.")
    chart.text(32, 108, "Measured in the lab", MINT, 18, bold=True)
    chart.text(32, 489, "Synthetic byte-exact round trips with the updated codec", GOLD, 18, bold=True)
    for i,row in enumerate(rows):
        y = 145+i*57+(i>=measured)*35
        before,wire = int(row["raw_bytes"]),int(row["wire_bytes"])
        raw_packets,wire_packets = int(row["raw_packets"]),int(row["wire_packets"])
        assert raw_packets == (before+222)//192 and wire_packets == (wire+222)//192
        pct = 100*(1-wire/before)
        color = MINT if row["kind"]=="Measured" else GOLD
        chart.text(32,y,row["case"],INK,17,bold=True)
        chart.text(332,y,f"{before:,} → {wire:,} B",color,17,bold=True)
        chart.text(598,y,f"{pct:.1f}% smaller",color,17)
        chart.text(889,y,f"{raw_packets} → {wire_packets} {'packet' if wire_packets == 1 else 'packets'}*",SOFT,16,"end")
    chart.text(32,822,"* Estimated data fragments for each one-way payload. Payment timing is tracked separately.",SOFT,15)
    chart.save("mainnet-proofs")


def firmware_radio():
    rows = read("firmware-radio")
    assert len(rows) == 6
    old_tag, alpha_tag = "2.7.26.54e0d8d", "2.8.3.65961e2"
    assert [(r["trial"], r["firmware"]) for r in rows] == [
        (str(i), tag) for i in range(1, 4) for tag in (old_tag, alpha_tag)]
    assert [int(r["payload_bytes"]) for r in rows] == [10000, 10000, 10000, 10000, 34684, 34684]
    chart = Chart(555, "SYNTHETIC   /   TWO PHYSICAL RADIOS", "Meshtastic 2.8.3 Alpha trial",
                  "One matched bench series used two radios, Medium Fast, 208-byte frames, "
                  "four-packet window and hybrid TLS. Bars time verified calls after pairing, "
                  "not payments or wallet operations. Three samples cannot establish a typical speedup.")
    chart.text(32, 110, "Same payloads and BarkMesh transport  ·  Pairing excluded  ·  No wallet traffic")
    chart.key(590, 35, "2.7.26", SKY)
    chart.key(746, 35, "2.8.3", MINT)
    left, scale = 280, 1.9
    for i, label in enumerate(("10 KB   /   run 1", "10 KB   /   run 2", "34.7 KB   /   run 3")):
        old, alpha = rows[2*i:2*i+2]
        y = 153 + i*110
        before, after = float(old["elapsed_s"]), float(alpha["elapsed_s"])
        chart.text(32, y+18, label, INK, 19, bold=True)
        chart.text(32, y+44, f"Retries  {old['retries']} → {alpha['retries']}", SOFT, 16)
        for j, (row, color) in enumerate(((old, SKY), (alpha, MINT))):
            top = y+j*29
            seconds = float(row["elapsed_s"])
            chart.rect(left, top, seconds*scale, 21, color)
            chart.text(left+seconds*scale+9, top+17, f"{seconds:.2f} s", INK, 16, bold=True)
    chart.rect(32, 490, 856, 1, GRID)
    chart.text(32, 520, "The 34.7 KB call: 267.21 → 227.27 s (15% faster in this trial).", MINT, 19, bold=True)
    chart.text(32, 543, "Radio conditions vary; firmware impact needs more runs. No LNA AUTO on these boards.", SOFT, 15)
    chart.save("firmware-radio")


def preset_radio():
    rows = read("preset-radio")
    assert len(rows) == 6
    assert [r["preset"] for r in rows] == ["Medium Fast", "Short Turbo"]*3
    assert [int(r["payload_bytes"]) for r in rows] == [10000]*4+[34684]*2
    assert all(r["firmware"] == "2.8.3.65961e2" for r in rows)
    chart = Chart(555, "SYNTHETIC   /   TWO PHYSICAL RADIOS", "Short Turbo baseline",
                  "One bench series on Meshtastic 2.8.3 Alpha with 208-byte frames, "
                  "four-packet ACK windows and hybrid TLS. Bars are verified calls after "
                  "pairing, not payments. Short Turbo has less range than Medium Fast.")
    chart.text(32, 110, "Same payloads and BarkMesh transport  ·  Pairing excluded  ·  No wallet traffic")
    chart.key(568, 35, "Medium Fast", PRESET["Medium Fast"])
    chart.key(758, 35, "Short Turbo", PRESET["Short Turbo"])
    left, scale = 280, 1.9
    for i, label in enumerate(("10 KB   /   run 1", "10 KB   /   run 2", "34.7 KB   /   run 3")):
        medium, turbo = rows[2*i:2*i+2]
        y = 153+i*110
        chart.text(32, y+18, label, INK, 19, bold=True)
        chart.text(32, y+44, "Zero retries on both presets", SOFT, 16)
        for j, (row, color) in enumerate(((medium, PRESET["Medium Fast"]), (turbo, PRESET["Short Turbo"]))):
            top = y+j*29
            seconds = float(row["elapsed_s"])
            chart.rect(left, top, seconds*scale, 21, color)
            chart.text(left+seconds*scale+9, top+17, f"{seconds:.2f} s", INK, 16, bold=True)
    chart.rect(32, 490, 856, 1, GRID)
    chart.text(32, 520, "The 34.7 KB call: 227.27 → 44.64 s (5.1× faster in this trial).", MINT, 19, bold=True)
    chart.text(32, 543, "Packet counts were unchanged; the speedup came from the radio preset.", SOFT, 15)
    chart.save("preset-radio")


def phase1_radio():
    rows = read("phase1-radio")
    trials = ("baseline", "w8", "w12", "w16-repeat", "w12-219")
    assert all(row["status"] == "verified" and row["firmware"] == "2.8.3.65961e2"
               and row["preset"] == "Short Turbo" for row in rows)
    assert [(row["trial"], row["direction"]) for row in rows if row["trial"] in trials] == [
        (trial, direction) for trial in trials for direction in ("A to B", "B to A")]
    chart = Chart(700, "SHORT TURBO   /   TWO RADIOS", "Phase 1 synthetic radio tests",
                  "One close-range pair of exact-byte verified calls per setting on Meshtastic "
                  "2.8.3 Alpha. Full 16-byte handshake headers and pinned hybrid TLS are retained. "
                  "Bars exclude pairing and wallet operations; individual trials vary.")
    chart.text(32, 110, "34.7 KB A → B request   ·   39.5 KB B → A reply   ·   Pairing excluded")
    chart.key(604, 35, "A → B", MINT)
    chart.key(759, 35, "B → A", SKY)
    selected = {trial: [row for row in rows if row["trial"] == trial] for trial in trials}
    labels = ("208 B · window 4", "216 B · window 8", "216 B · window 12",
              "216 B · window 16", "219 B · window 12")
    for i, (trial, label) in enumerate(zip(trials, labels)):
        y = 143+i*98
        a, b = selected[trial]
        chart.text(32, y+19, label, INK, 19, bold=True)
        chart.text(32, y+42, f"{a['pair_retries']} pair retries" +
                   (" · slim header" if trial != "baseline" else " · full header"), SOFT, 15)
        for j, (row, color) in enumerate(((a, MINT), (b, SKY))):
            top = y+j*29
            seconds = float(row["elapsed_s"])
            chart.rect(310, top, seconds*9, 21, color)
            chart.text(310+seconds*9+9, top+17, f"{seconds:.2f} s", INK, 16, bold=True)
    chart.rect(32, 642, 856, 1, GRID)
    chart.text(32, 669, "Window 12 finished both directions with zero retries in this sweep.", MINT, 18, bold=True)
    chart.text(32, 690, "A 219-byte repeat had 1 retry; zero hop gave no clear speed gain.", SOFT, 15)
    chart.save("phase1-radio")


def december22():
    rows = read("signet-2026-12-22")
    assert [(r["rail"], r["direction"]) for r in rows] == [
        (rail, d) for rail in ("Ark", "Lightning") for d in ("receive", "send")]
    assert all(r["sats"] == "500" for r in rows)
    chart = Chart(594, "DEC 22   /   SIGNET   /   SHORT TURBO",
                  "How long did 500 sats take?",
                  "Two incoming payments timed from the faucet request, including the time after "
                  "the radio alert. Two separate outgoing payments timed at Station A.")
    chart.text(32, 114, "One payment each way using Ark and Lightning. Each bar shows one payment.", size=19)
    chart.rect(32, 139, 856, 1, GRID)
    chart.text(32, 178, "Receiving   ·   Faucet request to money in A’s wallet", INK, 23, bold=True)
    chart.key(32, 214, "Waiting for B’s radio alert", GRID)
    chart.key(365, 214, "A checks the payment after the alert", MINT)
    chart.text(888, 214, "Total", SOFT, 18, "end")
    scale = 11.5  # Use the same seconds scale for both incoming and outgoing payments.
    for i, r in enumerate(rows[::2]):
        total, after = float(r["request_to_credit_approx_s"]), float(r["seconds"])
        assert 0 < after <= total
        y = 237 + 52*i
        start = 182 + (total-after)*scale
        chart.text(32, y+26, r["rail"], INK, 22, bold=True)
        chart.rect(182, y, start-182, 36, GRID)
        chart.rect(start, y, after*scale, 36, MINT)
        label = f"{after:.2f} s" if r["precision"] == "milliseconds" else f"≈{after:g} s"
        chart.text(start+after*scale/2, y+24, label, CARD, 16, "middle", True)
        chart.text(888, y+26, f"≈{total:g} s", INK, 23, "end", True)
    chart.text(32, 365, "The total includes the time after the alert, shown in green. The ≈ symbol means about.", size=18)
    chart.rect(32, 391, 856, 1, GRID)
    chart.text(32, 429, "Sending   ·   Time until Station A records the payment", INK, 23, bold=True)
    for i, r in enumerate(rows[1::2]):
        y, seconds = 452+44*i, float(r["seconds"])
        assert r["start"] == "confirmed submission"
        chart.text(32, y+22, r["rail"], INK, 22, bold=True)
        chart.rect(182, y, seconds*scale, 28, SKY)
        label = f"{seconds:.2f} s" if r["precision"] == "milliseconds" else f"≈{seconds:g} s"
        chart.text(888, y+22, label, INK, 23, "end", True)
    chart.text(32, 555, "We stopped the clock when A recorded the Ark debit or marked the Lightning invoice paid.", size=17)
    chart.text(32, 580, "We did not time when the recipient saw either payment.", size=17)
    chart.save("signet-2026-12-22")


def short_turbo():
    name = "short-turbo-2026-12-23"
    cases = [r for r in read(name) if r["case"].startswith("receive-")]
    assert [r["case"] for r in cases] == ["receive-cold", "receive-warm1", "receive-warm2", "receive-warm3"]
    assert {int(r["raw_reply_bytes"]) for r in cases} == {29564}
    assert {int(r["request_bytes"]) for r in cases} == {142}
    chart = Chart(505, "DEC 23   /   SHORT TURBO   /   RADIO TEST ONLY",
                  "How much data did Station B need to send?",
                  "Four generated replies with the same original size. No payments. "
                  "Each timed round trip ends when Station A reconstructs the entire reply.")
    chart.text(32, 117, "A rebuilt a 29,564-byte test message each time. No money changed hands.", size=19)
    chart.rect(32, 144, 856, 1, GRID)
    chart.text(32, 181, "Already on both stations", size=18)
    for x, label in ((438, "Reply sent"), (691, "Packets"), (887, "Round trip")):
        chart.text(x, 181, label, SOFT, 18, "end")
    for i, r in enumerate(cases):
        y = 200 + 54*i
        if i == 1:
            chart.rect(32, y-10, 856, 1, GRID)
        chart.text(32, y+23, f"Run {i+1}", SOFT, 18)
        chart.text(133, y+23, "None" if not i else "28,000 B", INK, 20, bold=True)
        count = int(r["b_data_fragments"])
        chart.text(438, y+23, f'{int(r["reply_bytes"]):,} B', INK, 21, "end")
        chart.rect(474, y+3, 145*count/int(cases[0]["b_data_fragments"]), 23, GOLD if not i else MINT)
        chart.text(691, y+23, count, INK, 21, "end", True)
        chart.text(887, y+23, f'{float(r["round_trip_ms"])/1000:.2f} s', INK, 23, "end", True)
    chart.rect(32, 422, 856, 1, GRID)
    chart.text(32, 456, "With shared data, B sent only the differences and instructions to rebuild the reply.", size=18)
    chart.text(32, 484, "Time includes A’s request and the work to rebuild the reply. Only reply packets are counted.", size=17)
    chart.save(name)


def chain_scan():
    name = "chain-scan-2026-12-22"
    rows = read(name)
    assert len(rows) == 3 and all(int(r["retries"]) == int(r["reconnects"]) == 0 for r in rows)
    sizes = [int(r["block_request_bytes"])+int(r["block_reply_bytes"]) for r in rows]
    assert sizes[1] == sizes[2] < sizes[0]
    chart = Chart(425, "SIGNET   /   TWO RADIOS", "Checking recent blocks over the mesh",
                  "Application bytes for one block list lookup, with full wallet scan times in a separate column.")
    chart.text(888,34,"22 DEC 2026",SOFT,16,"end",True)
    chart.text(32,117,"Station B checked Esplora over Tor on all three scans.",SOFT,18)
    chart.text(174,166,"Recent blocks · request + reply",SKY,17,bold=True)
    chart.text(884,166,"Full scan time",SOFT,17,"end",True)
    for i,(row,size) in enumerate(zip(rows,sizes)):
        y = 211 + i*48
        width = 401*size/sizes[0]
        chart.text(32,y,row["scan"],INK,18,bold=True)
        chart.rect(174,y-17,width,20,SKY if not i else MINT)
        chart.text(186+width,y,f"{size:,} B",INK,18,bold=True)
        chart.text(884,y,row["seconds"]+" s",INK,19,"end",True)
    chart.rect(32,331,856,1,GRID)
    chart.text(32,365,f"{1-sizes[1]/sizes[0]:.1%} fewer application bytes on each unchanged lookup.",MINT,20,bold=True)
    chart.text(32,398,"Full scans included other reads. No retries or reconnects were recorded.",SOFT,17)
    chart.save(name)


def slim_ack():
    name = "slim-ack-2026-12-22"
    rows = read(name)
    assert all(r["retries_to_date"] == "0" for r in rows)
    groups = [[r for r in rows if r["mode"] == mode] for mode in ("separate", "bundle")]
    assert len(groups[0]) == len(groups[1]) == 80
    packets = [sum(4-int(r["bundled_acks"]) for r in group) for group in groups]
    chart = Chart(352, "SHORT TURBO   /   TWO RADIOS", "A short reply can carry the acknowledgement",
                  "Median synthetic round trips for a mailbox notice or chat message and a test receipt.")
    chart.key(32, 118, "Separate ACK", SKY)
    chart.key(262, 118, "Bundling enabled", MINT)
    chart.text(888, 118, "22 DEC 2026", SOFT, 16, "end", True)
    for i, (kind, label) in enumerate((("watch","Mailbox notice"), ("chat","Chat message"))):
        chart.text(32, 179+i*72, label, INK, 19, bold=True)
        for j, group in enumerate(groups):
            ms = median(float(r["turn_ms"]) for r in group if r["kind"] == kind)
            y = 146+i*72+j*28
            chart.rect(224, y, ms*1.65, 19, (SKY, MINT)[j])
            chart.text(236+ms*1.65, y+16, f"{ms:.0f} ms", INK, 18, bold=True)
    chart.text(32, 302, f"{packets[0]} → {packets[1]} packets across 80 exchanges per mode. Zero retries.", MINT, 19, bold=True)
    chart.text(32, 332, "Median round trips with synthetic messages. Wallet processing and Tor were excluded.", SOFT, 17)
    chart.save(name)


def chained_ack():
    name = "chain-ack-2026-12-23"
    data = [row for row in read(name) if row["link"] == "radio" and row["trial"] == "guarded"]
    assert len(data) == 48 and all(row["match"] == "1" for row in data)
    chart = Chart(438, "SHORT TURBO   /   TWO RADIOS   /   192 SYNTHETIC CALLS",
                  "Four calls on one warm connection",
                  "Median time to the fourth reply and transmissions per batch, by reply delay.")
    chart.key(32, 121, "Previous", SKY)
    chart.key(185, 121, "Chained ACKs", MINT)
    chart.text(882, 121, "Median packets", INK, 17, "end", True)
    scale = 430 / max(median(float(r["four_calls_ms"]) for r in data
                             if r["reply"] == mode and r["chaining"] == flag)
                      for mode in ("fast", "mixed", "slow") for flag in "01")
    for i, (mode, label) in enumerate((("fast", "Immediate"), ("mixed", "Mixed"), ("slow", "Delayed"))):
        chart.text(32, 178 + 75*i, label, INK, 19, bold=True)
        for j, color in enumerate((SKY, MINT)):
            group = [r for r in data if r["reply"] == mode and r["chaining"] == str(j)]
            assert {int(r["batch"]) for r in group} == set(range(1, 9))
            ms = median(float(r["four_calls_ms"]) for r in group)
            packets = median(int(r["tx"]) for r in group)
            y = 147 + 75*i + 28*j
            chart.rect(180, y, ms*scale, 19, color)
            chart.text(192 + ms*scale, y+16, f"{ms/1000:.2f} s", INK, 18, bold=True)
            chart.text(842, y+16, f"{packets:g}", color, 19, "end", True)
    chart.text(32, 386, "Eight paired batches per row. Mixed adds 35 ms to alternate replies.", SOFT, 17)
    chart.text(32, 413, "Delayed adds 35 ms to every reply. These times exclude Ark, Tor and wallet checks.", SOFT, 17)
    chart.save(name)


def mailbox_gaps():
    name = "mailbox-gaps-2026-12-23"
    rows = read(name)
    chart = Chart(370, "SHORT TURBO   /   SYNTHETIC MAILBOX REPLIES",
                  "How many data fragments crossed the radio?",
                  "Reply data only. Two generated examples with scattered matches in cached proofs.")
    chart.key(32, 120, "Example 1", SKY)
    chart.key(215, 120, "Example 2", MINT)
    for i, (encoder, label) in enumerate((("base", "Previous"), ("spacing", "Closer spacing"),
                                           ("gaps", "Plus gap search"))):
        chart.text(32, 177+70*i, label, INK, 18, bold=True)
        for j, color in enumerate((SKY, MINT)):
            values = {int(row["reply_fragments"]) for row in rows
                      if row["encoder"] == encoder and row["example"] == str(j+1)}
            count, = values
            y = 147+70*i+27*j
            chart.rect(222, y, count*9.6, 19, color)
            chart.text(235+count*9.6, y+16, count, INK, 18, bold=True)
    chart.text(32, 354, "Counts exclude requests, acknowledgements and retries. See the table for all transmissions.", SOFT, 16)
    chart.save(name)


def transport():
    name = "transport-2026-12-23"
    data = {r["mode"]: r for r in read(name) if r["phase"] == "holdout" and r["group"] == "all"}
    assert len(data) == 22 and {r["cases"] for r in data.values()} == {"55157760"}
    chart = Chart(375, "SIMULATED   /   55,157,760 CASES PER POLICY",
                  "Faster retries left more transfers unfinished",
                  "Share of held-out cases completed within 60 seconds, later or never.")
    chart.key(32, 120, "Within 60 s", MINT)
    chart.key(242, 120, "Later", SKY)
    chart.key(396, 120, "Unfinished", GOLD)
    chart.text(886, 120, "Total completed", INK, 17, "end", True)
    for i, (mode, label) in enumerate((("current", "Current 16/12"), ("w15", "Fixed 15/15"),
                                      ("step", "Adaptive steps"), ("w16-probe", "16/16 early probes"))):
        y = 149+i*44
        row = data[mode]
        ok, fast = float(row["success_pct"]), float(row["within_60s_pct"])
        assert 0 < fast < ok < 100
        chart.text(32, y+18, label, INK, 17, bold=True)
        chart.rect(232, y, fast*5.2, 24, MINT)
        chart.rect(232+fast*5.2, y, (ok-fast)*5.2, 24, SKY)
        chart.rect(232+ok*5.2, y, (100-ok)*5.2, 24, GOLD)
        chart.text(244, y+18, f"{fast:.2f}%", "#102637", 16, bold=True)
        chart.text(886, y+19, f"{ok:.3f}%", INK, 19, "end", True)
    chart.text(32, 350, "Stress cases include outages, queue pressure, jitter and loss. Timing ends at the last ACK.", SOFT, 17)
    chart.save(name)


def native_match():
    name = "native-match-2026-12-23"
    rows = {r["variant"]: r for r in read(name)}
    chart = Chart(390, "OFFLINE  /  MAILBOX ENCODING  /  DECEMBER 23, 2026",
                  "CPU time per synthetic reply",
                  "The portable C and AVX2 matchers both reduced CPU time by about 64% "
                  "with identical encoded bytes. Each zlib-ng variant added 16 fragments in total.")
    chart.text(32, 115, "Range matcher + codec", SOFT, 16)
    chart.text(296, 115, "Mean CPU time", SOFT, 16)
    chart.text(886, 115, "Total fragments", SOFT, 16, "end")
    labels = [("base", "Python + zlib"), ("portable", "Portable C + zlib"),
              ("auto", "C with AVX2 + zlib"), ("ng", "Python + zlib-ng"),
              ("auto_ng", "C with AVX2 + zlib-ng")]
    scale = 325 / max(float(r["mean_cpu_ms"]) for r in rows.values())
    for i, (mode, label) in enumerate(labels):
        row = rows[mode]
        cpu = float(row["mean_cpu_ms"])
        color = GOLD if int(row["more_fragments"]) else SKY if mode == "base" else MINT
        y = 132 + 42 * i
        chart.text(32, y+19, label, INK)
        chart.rect(296, y, cpu * scale, 24, color)
        chart.text(308+cpu*scale, y+19, f"{cpu:.2f} ms", INK, 17, bold=True)
        chart.text(886, y+19, f'{int(row["data_fragments"]):,}', color, 18, "end", True)
    count = int(rows["base"]["replies"])
    chart.text(32, 366, f"{count:,} replies per variant. Fragment counts are estimates. No radio or wallet was used.", SOFT, 17)
    chart.save(name)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--check"]):
        raise SystemExit("Usage: python3 docs/results/charts.py [--check]")
    radio_bench()
    comparisons()
    every_payment()
    shared_history()
    peer_history()
    lightning_mainnet()
    turbo_mainnet()
    turbo_windows()
    payments()
    renewal_payments()
    mailbox()
    pairing()
    mainnet_timing()
    mainnet_send()
    mainnet_proofs()
    firmware_radio()
    preset_radio()
    phase1_radio()
    december22()
    chain_scan()
    slim_ack()
    chained_ack()
    mailbox_gaps()
    native_match()
    short_turbo()
    transport()
