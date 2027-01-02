"""Fixed TLS destinations. Only the broker can reach the operator's Tor SOCKS servers."""
import asyncio
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import sys

# The original hostname stays in the TLS client for SNI and certificate checks.
DESTINATIONS = {
    "signet": {"ark": "ark.signet.2nd.dev", "chain": "esplora.signet.2nd.dev",
               "faucet": "arkfaucet.com"},
    "mainnet": {"ark": "ark.second.tech", "chain": "mempool.second.tech"},
}
LOOP = {"ark": "127.0.0.2", "chain": "127.0.0.3", "faucet": "127.0.0.4"}
SOCKETS = Path("/routes")
MAILBOX_PORT = 7443
# Random stream labels scoped to this broker lifetime. No wallet or radio identifiers.
ISOLATION = {service: secrets.token_hex(16).encode() for service in (*LOOP, "inbox")}


def relay_only_enabled(env):
    flag = env.get("BM_RELAY_ONLY", "0")
    if flag not in ("0", "1"):
        raise ValueError("BM_RELAY_ONLY must be 0 or 1")
    if flag == "1" and (env.get("LINK_MODE") != "hybrid" or env.get("SIDE") != "b"):
        raise ValueError("Relay-only requires Station B in Gateway mode")
    return flag == "1"


def chain_burst_enabled(env):
    flag = env.get("BM_CHAIN_BURST", "0")
    if flag not in ("0", "1"):
        raise ValueError("BM_CHAIN_BURST must be 0 or 1")
    if flag == "1" and (env.get("BM_EGRESS", "tor") != "tor" or
                        env.get("SIDE") != "b" or env.get("LINK_MODE") != "hybrid"):
        raise ValueError("BM_CHAIN_BURST requires Station B in Tor Gateway mode")
    return flag == "1"


def isolate():
    flag = os.getenv("BM_TOR_ISOLATE", "0")
    if flag not in ("0", "1") or (flag == "1" and egress() != "tor"):
        raise ValueError("BM_TOR_ISOLATE=1 requires Tor")
    return flag == "1"


def listeners_for_network():
    for service in DESTINATIONS[network()]:
        yield service, service, 443
    if isolate():
        yield "inbox", "ark", MAILBOX_PORT


def isolation_request(service):
    # Tor SOCKS extension format 0. Request isolation, never proxy credentials.
    label = ISOLATION[service]
    return b"\x01\x09<torS0X>0" + bytes([len(label)]) + label



def network():
    name = os.getenv("BM_NETWORK", "signet")
    if name not in DESTINATIONS:
        raise ValueError("Choose signet or mainnet")
    return name


def egress():
    mode = os.getenv("BM_EGRESS", "tor")
    if mode not in ("tor", "direct"):
        raise ValueError("Choose tor or direct")
    return mode


def wire_prefix():
    return "BM2" if network() == "mainnet" else "BM1"


def address_prefix():
    return "ark1" if network() == "mainnet" else "tark1"


def hostname(service):
    if service not in DESTINATIONS[network()]:
        raise ValueError("Service unavailable on this network")
    return DESTINATIONS[network()][service]


def require_loopback():
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Wallet and relay require an isolated loopback namespace")


def checked_host(service):
    require_loopback()
    host = hostname(service)
    entries = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if {row[4][0] for row in entries} != {LOOP[service]}:
        raise RuntimeError("Missing isolated Tor route")
    return host


def proxies(text):
    result = []
    for item in text.split(","):
        addr, sep, port = item.strip().partition(":")
        ip = ipaddress.IPv4Address(addr)
        if (not sep or not port.isdecimal() or not 1 <= int(port) <= 65535 or
                not any(ip in ipaddress.ip_network(n)
                        for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
            raise ValueError("Expected a private IPv4 Tor proxy and port")
        result.append((addr, int(port)))
    return result


def proxy_hostname(service):
    return hostname("ark" if service == "inbox" and isolate() else service)


async def socks(reader, writer, service):
    """SOCKS5 CONNECT with domain type. Only the Tor proxy resolves public names."""
    separate = isolate()
    domain = proxy_hostname(service).encode("ascii")
    method = b"\x02" if separate else b"\x00"
    writer.write(b"\x05\x01" + method)
    await writer.drain()
    if await reader.readexactly(2) != b"\x05" + method:
        raise OSError("Tor proxy rejected handshake")
    if separate:
        writer.write(isolation_request(service))
        await writer.drain()
        if await reader.readexactly(2) != b"\x01\x00":
            raise OSError("Tor proxy rejected isolation request")
    writer.write(b"\x05\x01\x00\x03" + bytes([len(domain)]) + domain + b"\x01\xbb")
    await writer.drain()
    reply = await reader.readexactly(4)
    if reply[:3] != b"\x05\x00\x00":
        raise OSError("Tor proxy rejected destination")
    n = {1: 4, 4: 16}.get(reply[3])
    if reply[3] == 3:
        n = (await reader.readexactly(1))[0]
    if not n:
        raise OSError("Invalid Tor response")
    await reader.readexactly(n + 2)


async def through_tor(service, servers):
    proxy_hostname(service)
    for addr, port in servers:
        writer = None
        try:
            async with asyncio.timeout(8):
                reader, writer = await asyncio.open_connection(
                    addr, port, family=socket.AF_INET, flags=socket.AI_NUMERICHOST)
                await socks(reader, writer, service)
            return reader, writer
        except (OSError, asyncio.IncompleteReadError):
            if writer is not None:
                writer.close()
    raise ConnectionError("All configured Tor routes unavailable")


async def pump(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()


async def bridge(reader, writer, connect):
    upstream = None
    try:
        # Never reconnect or replay after accepting data on a tunnel.
        src, upstream = await connect()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(pump(reader, upstream))
            tasks.create_task(pump(src, writer))
    except* (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        streams = (writer,) if upstream is None else (writer, upstream)
        for stream in streams:
            stream.close()
        for stream in streams:
            try:
                async with asyncio.timeout(1):
                    await stream.wait_closed()
            except OSError:
                # The other end may have reset, or stopped reading buffered data.
                stream.transport.abort()


def path(service):
    route = "isolated" if isolate() else egress()
    return SOCKETS / (network() + "-" + route + "-" + service + ".sock")


async def serve(broker):
    listeners = []
    os.umask(0o077)
    if broker:
        servers = proxies(os.environ.get("TOR_SOCKS", "")) if egress() == "tor" else None
    else:
        require_loopback()
    for service, target, port in listeners_for_network():
        if broker:
            async def connect(name=service):
                if servers is None:
                    return await asyncio.open_connection(hostname(name), 443)
                return await through_tor(name, servers)
            listener = await asyncio.start_unix_server(
                lambda r, w, fn=connect: bridge(r, w, fn), path=path(service))
        else:
            checked_host(target)
            async def connect(name=service):
                return await asyncio.open_unix_connection(path(name))
            listener = await asyncio.start_server(
                lambda r, w, fn=connect: bridge(r, w, fn), LOOP[target], port)
        listeners.append(listener)
    await asyncio.gather(*(listener.serve_forever() for listener in listeners))


def local_listeners():
    """Read IPv4 listeners in this network namespace without opening a connection."""
    bound = set()
    with open("/proc/net/tcp") as table:
        next(table)
        for row in table:
            fields = row.split()
            if fields[3] == "0A":  # TCP_LISTEN
                address, port = fields[1].split(":")
                ip = socket.inet_ntoa(int(address, 16).to_bytes(4, sys.byteorder))
                bound.add((ip, int(port, 16)))
    return bound


def check(broker):
    if broker:
        for service, target, port in listeners_for_network():
            if not path(service).is_socket():
                raise RuntimeError("Tor socket unavailable")
    else:
        for service, target, port in listeners_for_network():
            checked_host(target)
        bound = local_listeners()
        for service, target, port in listeners_for_network():
            if (LOOP[target], port) not in bound:
                raise RuntimeError("Local Tor listener unavailable")


if __name__ == "__main__":
    if sys.argv[1:] not in (["broker"], ["loopback"], ["check-broker"], ["check-loopback"]):
        sys.exit("Select broker, loopback or a check")
    try:
        if sys.argv[1].startswith("check-"):
            check(sys.argv[1] == "check-broker")
        else:
            asyncio.run(serve(sys.argv[1] == "broker"))
    except (OSError, ValueError, RuntimeError):
        sys.exit("Tor route unavailable. Check the private proxy settings and isolation.")


def lightning_enabled():
    return os.getenv("BM_LIGHTNING", "0") == "1" and egress() == "tor"


def onchain_enabled():
    return (os.getenv("BM_ONCHAIN","0")=="1" and network()=="signet" and egress()=="tor")
