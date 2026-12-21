"""Regenerate the GitHub charts from the adjacent aggregate CSVs."""
import csv
import sys
from html import escape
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


def evolution():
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
    chart.save("evolution")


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


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--check"]):
        raise SystemExit("Usage: python3 docs/results/charts.py [--check]")
    evolution()
    payments()
    renewal_payments()
    mailbox()
    pairing()
