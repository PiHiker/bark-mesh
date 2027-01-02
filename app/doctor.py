"""Read-only checks for an operator's Compose profile. Never open a serial port or wallet."""
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys

import routes


def run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          check=True, timeout=15).stdout


def version_ok(version):
    match = re.fullmatch(rb"v?(\d+)\.(\d+)\.(\d+)(?:[-+~].*)?", version.strip())
    return bool(match and tuple(map(int, match.groups())) >= (2, 24, 4))


def pair_ok(stations):
    for key, size in (("OWN", 8), ("PIN", 64)):
        values = [s["environment"].get(key, "") for s in stations]
        if (len(set(values)) != 2 or any(not re.fullmatch(f"[a-f0-9]{{{size}}}", v)
                                       or int(v, 16) == 0 or (key == "OWN" and int(v,16) >= 0xfffffffe)
                                       for v in values)):
            return False
    a, b = (s["environment"] for s in stations)
    return a["OWN"] == b["PEER"] and b["OWN"] == a["PEER"]


def radio_profile_ok(stations):
    # Use the same parsers as station startup, without opening the radios.
    import proofcpu
    from radio import frame_bytes, hop_limit
    from meshlink import ack_window, piggyback_enabled, slim_header_enabled
    sizes = set()
    for station in stations:
        env = station["environment"]
        routes.relay_only_enabled(env)
        routes.chain_burst_enabled(env)
        if env.get("BM_AUTO_RENEW_SIGNET", "0") not in ("0", "1"):
            raise ValueError("BM_AUTO_RENEW_SIGNET must be 0 or 1")
        proofcpu.validate(env.get("BM_CPU", "auto"))
        large = env.get("BM_LARGE_RPC","0")
        if large not in ("0","1"):
            raise ValueError("BM_LARGE_RPC must be 0 or 1")
        cache = env.get("BM_PROOF_CACHE", "0")
        if cache not in ("0","1"):
            raise ValueError("BM_PROOF_CACHE must be 0 or 1")
        watch = env.get("BM_MAILBOX_WATCH","0")
        if watch not in ("0","1","persistent") or (watch != "0" and env.get("BM_EGRESS","tor") != "tor"):
            raise ValueError("Mailbox watches require Tor and BM_MAILBOX_WATCH=0, 1 or persistent")
        prefetch = env.get("BM_MAILBOX_PREFETCH","0")
        if prefetch not in ("0","1") or (prefetch == "1" and watch == "0"):
            raise ValueError("BM_MAILBOX_PREFETCH must be 0 or 1 and requires a mailbox watch")
        lightning = env.get("BM_LIGHTNING","0")
        if lightning not in ("0","1") or (lightning == "1" and env.get("BM_EGRESS","tor") != "tor"):
            raise ValueError("Lightning requires Tor and BM_LIGHTNING=0 or 1")
        pack = env.get("BM_LIGHTNING_PACK", "0")
        if pack not in ("0", "1") or (pack=="1" and (lightning!="1" or env.get("LINK_MODE")!="hybrid")):
            raise ValueError("BM_LIGHTNING_PACK requires Lightning in Tor Gateway mode")
        auto = env.get("BM_LIGHTNING_AUTO","0")
        modes = {"signet":"1", "mainnet":"receive"}
        if auto!="0" and (lightning!="1" or env.get("LINK_MODE")!="hybrid"
                or auto!=modes.get(env.get("BM_NETWORK","signet"))):
            raise ValueError("BM_LIGHTNING_AUTO needs Lightning over Tor in Gateway mode (Signet 1, Mainnet receive)")
        grace = env.get("BM_LIGHTNING_GRACE","0")
        if grace not in ("0","1") or (grace=="1" and (
                env.get("SIDE")!="a" or auto!="receive" or watch=="0")):
            raise ValueError("BM_LIGHTNING_GRACE requires a mailbox watch and Mainnet receive on A")
        btc = env.get("BM_ONCHAIN","0")
        if btc not in ("0","1") or (btc=="1" and (env.get("BM_NETWORK","signet")!="signet"
                or env.get("BM_EGRESS","tor")!="tor")):
            raise ValueError("BM_ONCHAIN requires Signet and Tor")
        sizes.add((btc,frame_bytes(env.get("BM_FRAME_BYTES", "200")),large,cache,watch,lightning,auto,pack))
        hop_limit(env.get("BM_HOP_LIMIT", "1"))
        ack_window(env.get("BM_ACK_WINDOW", "1"))
        piggyback_enabled(env.get("BM_PIGGYBACK", "0"))
        slim_header_enabled(env.get("BM_SLIM_HEADER", "0"))
    return len(sizes) == 1


def devices_ok(stations):
    paths = [Path(next(d["source"] for d in s["devices"] if d["target"] == "/dev/radio"))
             for s in stations]
    return all(p.is_char_device() for p in paths) and not paths[0].samefile(paths[1])


def certs_ok(root, days=0):
    for side, other in (("a","b"), ("b","a")):
        cert, pin = root/side/"cert.pem", root/other/"peer.pem"
        if (cert.is_symlink() or pin.is_symlink() or not cert.is_file() or not pin.is_file()
                or cert.read_bytes() != pin.read_bytes()):
            return False
        run("openssl","verify","-trusted",str(pin),"-verify_hostname",side+".barkmesh.invalid",str(cert))
        run("openssl","x509","-noout","-checkend",str(days*86400),"-in",str(cert))
    return True


def socks_ready(address, separate=False):
    # Stop before requesting an upstream destination.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(address)
            method = b"\x02" if separate else b"\x00"
            client.sendall(b"\x05\x01" + method)
            if client.recv(1) != b"\x05" or client.recv(1) != method:
                return False
            if not separate:
                return True
            client.sendall(routes.isolation_request("ark"))
            return client.recv(1) == b"\x01" and client.recv(1) == b"\x00"
    except OSError:
        return False


def check(label, operation, *, warning=False):
    try:
        passed = operation()
    except PermissionError:
        print("FAIL", label, "Permission denied. Run doctor as an operator with access to the setup files.")
        return False
    except (ValueError, KeyError, TypeError, StopIteration, OSError, subprocess.SubprocessError):
        passed = False
    print("PASS" if passed else "WARN" if warning else "FAIL", label)
    return passed


def certificates(root):
    if not shutil.which("openssl"):
        print("FAIL openssl not found. Install OpenSSL to check public certificates.")
        return False
    if not check("Public certificate dates and matching peer certificates", lambda: certs_ok(root)):
        return False
    if not check("At least 30 days of certificate validity", lambda: certs_ok(root, 30), warning=True):
        print("Plan a transport certificate rotation soon.")
    return True


def routes_match(config):
    """An isolated broker alone cannot split the gateway's shared Ark channel."""
    def settings(name):
        env = config.get(name, {}).get("environment", {})
        return env.get("BM_NETWORK"), env.get("BM_EGRESS", "tor"), env.get("BM_TOR_ISOLATE", "0")

    expected = settings("broker")
    names = ["station-a", "station-b", "route-b", "dashboard"]
    if config["station-a"]["environment"].get("LINK_MODE") != "hybrid":
        names.append("route-a")
    return all(settings(name) == expected for name in names)


def proxy_check(env):
    mode = env.get("BM_EGRESS", "tor")
    flag = env.get("BM_TOR_ISOLATE","0")
    if flag not in ("0","1") or (flag == "1" and mode != "tor"):
        print("FAIL Invalid Tor isolation settings")
        return False
    if mode == "direct":
        print("WARN Direct Internet selected. Tor is disabled.")
        return True
    try:
        if mode != "tor":
            raise ValueError()
        servers = routes.proxies(env.get("TOR_SOCKS") or "")
    except ValueError:
        print("FAIL Invalid Tor proxy configuration")
        return False
    available = sum(socks_ready(address,flag=="1") for address in servers)
    status = "FAIL" if not available else "WARN" if available < len(servers) else "PASS"
    label = "SOCKS5 proxies accepting isolation labels" if flag == "1" else "SOCKS5 proxies reachable"
    print(status, label, available, "of", len(servers),
          "· Tor exits and circuit isolation are unverified")
    return available > 0


def main():
    if not check("Compose v2.24.4 or later", lambda: version_ok(run("docker","compose","version","--short"))):
        return False
    try:
        config = json.loads(run("docker","compose","config","--format","json"))["services"]
        stations = [config["station-"+side] for side in "ab"]
        env = config["broker"]["environment"]
        chain = env["BM_NETWORK"]
        if chain not in ("signet","mainnet"):
            raise ValueError()
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError):
        print("FAIL Compose configuration")
        return False
    print("Network", chain)
    ok = check("Distinct station IDs and peer fingerprints", lambda: pair_ok(stations))
    ok &= check("Matching BM_FRAME_BYTES, BM_LARGE_RPC and BM_PROOF_CACHE with valid ACK, relay-only and Signet renewal settings",
                lambda: radio_profile_ok(stations))
    ok &= check("Matching network, egress and Tor isolation on all active routes", lambda: routes_match(config))
    ok &= check("Two serial devices present", lambda: devices_ok(stations))
    root = Path("data" if chain=="signet" else "data/mainnet")/"transport"
    ok &= certificates(root)
    ok &= proxy_check(env)
    return ok


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
