"""Optional per-station snapshots of successful Ark output registrations."""
import hashlib
import os
from pathlib import Path
import stat
import tempfile

from vtxocache import output_list

ROOT = Path("/state")
SLOTS = 4


class ProofStore:
    def __init__(self, network, side, pair, limit):
        if network not in ("signet", "mainnet") or side not in ("a", "b") or len(pair) != 32:
            raise ValueError("Invalid proof cache scope")
        self.path = ROOT / f"proofs-v1-{network}-{side}.bin"
        self.scope = hashlib.sha256(self.path.name.encode()+pair).digest()
        self.limit = limit

    def load(self):
        """Read a bounded snapshot. Treat any corruption as a cold start."""
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                        or info.st_mode & 0o077 or info.st_nlink != 1
                        or info.st_size > 32 + SLOTS*(36+self.limit)):
                    return {}
                if stream.read(32) != self.scope:
                    return {}
                result = {}
                while header := stream.read(36):
                    size = int.from_bytes(header[:4], "big")
                    key = header[4:]
                    if len(header) != 36 or not 0 < size <= self.limit or len(result) >= SLOTS:
                        return {}
                    data = stream.read(size)
                    if (len(data) != size or key in result or hashlib.sha256(data).digest() != key
                            or not output_list(data)):
                        return {}
                    result[key] = data
                return result
        except OSError:
            return {}

    def save(self, entries):
        """Replace atomically. Disk problems must never change a payment result."""
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=".proofs-", delete=False) as out:
                tmp = out.name
                out.write(self.scope)
                for payload in list(entries)[-SLOTS:]:
                    if 0 < len(payload) <= self.limit and output_list(payload):
                        out.write(len(payload).to_bytes(4, "big"))
                        out.write(hashlib.sha256(payload).digest())
                        out.write(payload)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, self.path)
        except OSError:
            print("Proof cache write unavailable")
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
