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
    from radio import frame_bytes
    from meshlink import ack_window, piggyback_enabled
    sizes = set()
    for station in stations:
        env = station["environment"]
        if env.get("BM_AUTO_RENEW_SIGNET", "0") not in ("0", "1"):
            raise ValueError("BM_AUTO_RENEW_SIGNET must be 0 or 1")
        sizes.add(frame_bytes(env.get("BM_FRAME_BYTES", "200")))
        ack_window(env.get("BM_ACK_WINDOW", "1"))
        piggyback_enabled(env.get("BM_PIGGYBACK", "0"))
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


def socks_ready(address):
    # Negotiate the proxy method only. Do not request an upstream destination.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(address)
            client.sendall(b"\x05\x01\x00")
            return client.recv(1) == b"\x05" and client.recv(1) == b"\x00"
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


def proxy_check(env):
    if env.get("BM_EGRESS") == "direct":
        print("WARN Direct Internet selected. Tor is disabled.")
        return True
    try:
        if env.get("BM_EGRESS") != "tor":
            raise ValueError()
        servers = routes.proxies(env.get("TOR_SOCKS") or "")
    except ValueError:
        print("FAIL Invalid Tor proxy configuration")
        return False
    available = sum(socks_ready(address) for address in servers)
    status = "FAIL" if not available else "WARN" if available < len(servers) else "PASS"
    print(status, "SOCKS5 proxies reachable", available, "of", len(servers),
          "· Tor exits are unverified")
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
    ok &= check("Matching BM_FRAME_BYTES (200 or 208) and valid ACK and Signet renewal settings",
                lambda: radio_profile_ok(stations))
    ok &= check("Two serial devices present", lambda: devices_ok(stations))
    root = Path("data" if chain=="signet" else "data/mainnet")/"transport"
    ok &= certificates(root)
    ok &= proxy_check(env)
    return ok


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
