"""The launch-gated pwn gateway mock round-trips PoW + credential + a delivery mode in-process."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import remote_pwn_mock  # noqa: E402


class RemotePwnMockTests(unittest.TestCase):
    def test_self_test_round_trips(self) -> None:
        # Drives banner -> PoW -> token -> y -> size-prefixed delivery -> flag, over a loopback socket.
        self.assertEqual(0, remote_pwn_mock.self_test())

    def test_pow_difficulty_is_configurable(self) -> None:
        # The .ps1 client lowers difficulty for offline tests via POW_ZEROS; the mock must honour it.
        import importlib
        import os

        old = os.environ.get("POW_ZEROS")
        try:
            os.environ["POW_ZEROS"] = "2"
            importlib.reload(remote_pwn_mock)
            self.assertEqual(2, remote_pwn_mock.ZEROS)
        finally:
            if old is None:
                os.environ.pop("POW_ZEROS", None)
            else:
                os.environ["POW_ZEROS"] = old
            importlib.reload(remote_pwn_mock)


if __name__ == "__main__":
    unittest.main()
