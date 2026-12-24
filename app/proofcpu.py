"""Optional local range encoder. Never load a library by name or from configuration."""
from pathlib import Path
import struct


def validate(mode):
    if mode not in ("off", "auto"):
        raise ValueError("BM_CPU must be off or auto")


class Matcher:
    name = "portable"

    def __init__(self, path):
        import ctypes as c
        lib = c.CDLL(str(path.resolve()))
        self._encode = lib.encode_ranges
        self._encode.argtypes = [c.c_char_p, c.c_uint, c.c_char_p, c.c_uint, c.c_uint,
                                 c.c_uint, c.c_void_p, c.c_uint]
        self._encode.restype = c.c_int
        self._locate = lib.locate_words
        self._locate.argtypes = [c.c_char_p, c.c_uint, c.c_char_p, c.c_uint, c.POINTER(c.c_int)]
        self._locate.restype = c.c_int
        self._int = c.c_int
        self._buffer = c.create_string_buffer
        # Duplicate anchors must choose the final occurrence, including embedded zeros.
        word = bytes(range(32))
        expected = struct.pack("!II", 0xffffffff, 1) + b"!" + struct.pack("!II", 32, 32)
        if self.encode(b"!" + word, word * 2, 32, 32) != expected:
            raise ValueError("Proof matcher self-test failed")

        if self.locate(word * 2, {word: None}) != {word: 32}:
            raise ValueError("Proof search self-test failed")

    def locate(self, source, targets):
        if type(source) is not bytes or len(source) > 262144 or not 0 < len(targets) <= 16384:
            return None
        try:
            keys = b"".join(targets)
            if len(keys) != 32 * len(targets):
                return None
            offsets = (self._int * len(targets))()
            if self._locate(source, len(source), keys, len(targets), offsets):
                return None
            # Check every referenced word before using it as a match anchor.
            found = {}
            for word, pos in zip(targets, offsets):
                if pos != -1:
                    if pos < 0 or source[pos:pos+32] != word:
                        return None
                    found[word] = pos
            return found
        except MemoryError:
            return None

    def encode(self, data, source, width, step):
        if type(data) is not bytes or type(source) is not bytes or max(len(data), len(source)) > 524288:
            return None
        try:
            buf = self._buffer(len(data) + 8)
        except MemoryError:
            return None
        n = self._encode(data, len(data), source, len(source), width, step,
                         buf, len(buf))
        return buf[:n] if 0 <= n <= len(buf) else None


def select(mode):
    validate(mode)
    if mode == "auto":
        try:
            return Matcher(Path(__file__).resolve().with_name("_ranges.so"))
        except (ImportError, OSError, AttributeError, MemoryError, ValueError):
            pass
    return None
