"""The CPU preference is local and cannot relax proof size checks."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import arkrelay
import doctor
import proofcpu


class Selection(unittest.TestCase):
    def test_local_preference_only(self):
        with patch.object(proofcpu, "Matcher") as load:
            self.assertIsNone(proofcpu.select("off"))
            with self.assertRaises(ValueError):
                proofcpu.select("avx2")
            load.assert_not_called()
            self.assertIs(proofcpu.select("auto"), load.return_value)
            self.assertEqual(load.call_args.args[0], Path(proofcpu.__file__).resolve().with_name("_ranges.so"))
        self.assertTrue(doctor.radio_profile_ok([{"environment": {}}, {"environment": {"BM_CPU": "auto"}}]))
        with self.assertRaisesRegex(ValueError, "BM_CPU"):
            doctor.radio_profile_ok([{"environment": {"BM_CPU": "yes"}}])

    def test_unavailable_or_incorrect_library(self):
        for error in (ImportError, OSError, AttributeError, MemoryError):
            with patch("proofcpu.Matcher", side_effect=error):
                self.assertIsNone(proofcpu.select("auto"))
        with patch("ctypes.CDLL") as load:
            load.return_value.encode_ranges.return_value = 0
            self.assertIsNone(proofcpu.select("auto"))

    def test_bad_native_result_is_recomputed_before_send(self):
        data, source = b"a"*64, b"a"*64 + b"b"*64
        expected = arkrelay.RANGE.pack(0, 64)
        for bad in (b"", b"!", arkrelay.RANGE.pack(64, 64), arkrelay.RANGE.pack(0, 65),
                    arkrelay.RANGE.pack(0, 32)*2):
            with patch.object(arkrelay, "MATCHER") as backend:
                backend.encode.return_value = bad
                self.assertEqual(arkrelay.range_patch(data, source), expected)
                backend.encode.assert_called_once()

    def test_bounds_before_native_dispatch(self):
        with patch.object(arkrelay, "MATCHER") as backend:
            for options in (dict(stride=16), dict(stride=32, dense=True),
                            dict(stride=32, half_step=True)):
                with self.assertRaises(ValueError):
                    arkrelay.range_patch(b"x"*65537, b"a", **options)
            backend.encode.assert_not_called()


@unittest.skipUnless(shutil.which("gcc"), "native encoder needs GCC")
class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name) / "match.so"
        source = Path(__file__).resolve().parents[1] / "gateway/native/match.c"
        subprocess.run(["gcc", "-std=c11", "-O3", "-shared", "-fPIC", "-Wall", "-Wextra",
                        "-Werror", str(source), "-o", str(path)], check=True)
        cls.auto = proofcpu.Matcher(path)

    def test_exact_bytes_without_fallback(self):
        self.assertEqual(self.auto.name, "portable")
        source = bytes(range(256))*3
        data = b"!" + source[17:84] + b"!" + source[128:240] + b"!"
        for options in ({}, dict(stride=32), dict(stride=32, half_step=True), dict(stride=32, dense=True)):
            with patch.object(arkrelay, "MATCHER", None):
                expected = arkrelay.range_patch(data, source, **options)
            with patch.object(arkrelay, "MATCHER", self.auto), patch.object(
                    arkrelay, "match_ranges", side_effect=AssertionError("unexpected fallback")):
                self.assertEqual(arkrelay.range_patch(data, source, **options), expected)

    def test_reverse_scan_and_invalid_result(self):
        from random import Random
        random = Random(4906)
        for size in (0, 31, 32, 33, 16384, 262144):
            src = random.randbytes(size) + b""
            keys = dict.fromkeys(src[i:i+32] for i in range(0, size-31, 5000))
            keys[bytes(32)] = None
            expected = {k: src.rfind(k) for k in keys if k in src}
            self.assertEqual(self.auto.locate(src, keys), expected)
        self.assertEqual(self.auto.locate(bytes(100), {bytes(32): None}), {bytes(32): 68})
        self.assertIsNone(self.auto.locate(bytes(262145), {bytes(32): None}))
        collisions = dict.fromkeys(bytes(20)+i.to_bytes(8,"big")+bytes(4) for i in range(60))
        self.assertIsNone(self.auto.locate(b"", collisions))
        with patch.object(self.auto, "_locate", return_value=0):
            self.assertIsNone(self.auto.locate(b"b"*32, {bytes(32): None}))

    def test_fallback_on_collision_or_memory_pressure(self):
        source = b"".join(bytes(20) + i.to_bytes(8, "big") + bytes(4) for i in range(60))
        with patch.object(arkrelay, "MATCHER", None):
            expected = arkrelay.range_patch(source, source, stride=32)
        self.assertIsNone(self.auto.encode(source, source, 32, 32))
        self.assertIsNone(self.auto.encode(b"", bytes(524289), 64, 64))
        with patch.object(self.auto, "_buffer", side_effect=MemoryError):
            self.assertIsNone(self.auto.encode(b"", b"", 32, 32))
        with patch.object(arkrelay, "MATCHER", self.auto):
            self.assertEqual(arkrelay.range_patch(source, source, stride=32), expected)
