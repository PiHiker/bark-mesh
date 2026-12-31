"""Disposable Docker Compose restart drill. Only simulated services and loopback traffic."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time


async def broker():
    import routes

    async def proxy(reader, writer):
        try:
            # Accept only isolated streams, and return the service name to the fixture.
            if await reader.readexactly(3) != b"\x05\x01\x02":
                raise ValueError("Expected isolated proxy negotiation")
            writer.write(b"\x05\x02")
            auth = await reader.readexactly(44)
            service = next(s for s in routes.ISOLATION if routes.isolation_request(s) == auth)
            writer.write(b"\x01\x00")
            host = routes.proxy_hostname(service).encode()
            request = b"\x05\x01\x00\x03" + bytes([len(host)]) + host + b"\x01\xbb"
            if await reader.readexactly(len(request)) != request:
                raise ValueError("Unexpected proxy target")
            writer.write(b"\x05\x00\x00\x01" + bytes(6))
            if await reader.readexactly(1) == b"?":
                writer.write(service.encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    # No external interfaces. Replace the configured proxies with local fixtures.
    async with await asyncio.start_server(proxy, "127.0.0.1", 9002):
        routes.proxies = lambda _: [("127.0.0.1", 9001), ("127.0.0.1", 9002)]
        await routes.serve(True)


def probe():
    import routes
    for service, target, port in routes.listeners_for_network():
        with socket.create_connection((routes.LOOP[target], port), timeout=2) as client:
            client.sendall(b"?")
            if client.makefile("rb").readline(64) != service.encode() + b"\n":
                sys.exit("Wrong relay route")


def fixture(role):
    if role == "broker":
        asyncio.run(broker())
    elif role == "probe":
        probe()
    elif role == "listener":
        with socket.create_server(("127.0.0.1", 3535)):
            time.sleep(300)
    else:
        path = Path("/report/link.json")
        while True:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(at=time.time(), status="hybrid", role=role,
                                           tx_packets=0, rx_packets=0, retries=0)))
            tmp.replace(path)
            time.sleep(1)


def drill(image, work, relay_only):
    root = Path(__file__).resolve().parents[1]
    project = "bm-drill-" + secrets.token_hex(6)
    services = {}
    env = dict(BM_TOR_ISOLATE="1", BM_EGRESS="tor", BM_NETWORK="signet", LINK_MODE="hybrid")
    nodes = [("station-a", "offline", "none"), ("bark-a", "listener", "service:station-a"),
             ("broker", "broker", "none"), ("route-b", "loopback", "none"),
             ("station-b", "gateway", "service:route-b")]
    if not relay_only:
        nodes.append(("bark-b", "listener", "service:route-b"))
    for name, role, mode in nodes:
        volumes = [f"{root}/app/routes.py:/app/routes.py:ro", f"{Path(__file__).resolve()}:/app/drill.py:ro"]
        if name in ("broker", "route-b"):
            volumes.append(f"{work}/routes:/routes" + (":ro" if name == "route-b" else ""))
        services[name] = dict(image=image, pull_policy="never", network_mode=mode,
            user="10001:10001", cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
            read_only=True, volumes=volumes, working_dir="/app", stop_grace_period="1s",
            environment={**env, "SIDE": name[-1], "BM_RELAY_ONLY": str(int(relay_only and name == "station-b"))},
            entrypoint=["python3", "-B"], command=["routes.py" if role=="loopback" else "drill.py", role])
        if name.startswith("station-"):
            services[name]["tmpfs"] = ["/report:uid=10001,gid=10001,mode=0700"]
    services["route-b"].update(sysctls={"net.ipv4.ip_unprivileged_port_start": "443"},
        extra_hosts={"ark.signet.2nd.dev":"127.0.0.2", "esplora.signet.2nd.dev":"127.0.0.3",
                     "arkfaucet.com":"127.0.0.4"})
    (work / "routes").mkdir()
    # Only the broker mounts this path writable. Its sockets are mode 0700. The private
    # parent prevents other host users from traversing this temporary path.
    (work / "routes").chmod(0o733)
    config = work / "compose.json"
    config.write_text(json.dumps({"services": services}))
    child = {**os.environ, "COMPOSE_FILE": str(config), "COMPOSE_PROJECT_NAME": project,
             "COMPOSE_DISABLE_ENV_FILE": "1"}

    def run(*args, check=True):
        result = subprocess.run(args, cwd=work, env=child, capture_output=True, text=True, timeout=60)
        if check and result.returncode:
            raise RuntimeError(result.stderr[-600:])
        return result

    def compose(*args):
        run("docker", "compose", *args)

    def verify(failure=None):
        for _ in range(10):
            r = run("sh", str(root/"gateway/check.sh"), check=False)
            if failure:
                if r.returncode and failure in r.stderr:
                    return
                if not r.returncode:
                    raise AssertionError("Missed stale " + failure)
            elif not r.returncode:
                compose("exec", "-T", "station-b", "python3", "-B", "drill.py", "probe")
                return
            time.sleep(.25)
        raise RuntimeError(r.stderr[-500:])

    def namespace(name):
        script = "import os;print(os.readlink('/proc/self/ns/net'))"
        return run("docker", "compose", "exec", "-T", name, "python3", "-c", script).stdout.strip()

    try:
        print("Relay only" if relay_only else "Two wallets", flush=True)
        compose("up", "-d", "--no-build")
        verify()
        print("Baseline verified through backup proxy", flush=True)
        compose("restart", "--no-deps", "broker")
        verify()
        print("Broker restart verified", flush=True)
        for owner, dependent, failure in (("route-b", "station-b", "B cannot see"),
                                          ("station-a", "bark-a", "A cannot see")):
            compose("restart", "--no-deps", owner)
            stale = namespace(owner) != namespace(dependent)
            if stale:
                verify(failure)
                compose("up", "-d", "--no-deps", "--force-recreate", dependent)
            if owner == "route-b" and not relay_only and namespace(owner) != namespace("bark-b"):
                verify("B cannot see the Barkd listener")
                compose("up", "-d", "--no-deps", "--force-recreate", "bark-b")
            verify()
            print(owner, "stale dependent detected and recovered" if stale else "stayed connected", flush=True)
    finally:
        compose("down", "--timeout", "1")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--image":
        for relay_only in (True, False):
            with tempfile.TemporaryDirectory() as directory:
                drill(sys.argv[2], Path(directory), relay_only)
    elif len(sys.argv) == 2 and Path(__file__).resolve() == Path("/app/drill.py"):
        fixture(sys.argv[1])
    else:
        sys.exit("Supply --image with a local BarkMesh Python image")
