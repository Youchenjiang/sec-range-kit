"""The session cookie helper checks both the Flask and the Starlette key derivation."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import session_key  # noqa: E402


class SessionKeyTests(unittest.TestCase):
    def test_reference_cookies(self) -> None:
        self.assertTrue(session_key.self_test())

    def test_challenge_words_find_both_formats(self) -> None:
        for name, cookie in session_key.VECTORS.items():
            with self.subTest(format=name):
                keys = session_key.candidates(["correct horse"], None)
                self.assertEqual((b"correct horse", name), session_key.crack(cookie, keys)[:2])

    def test_other_tokens_are_refused(self) -> None:
        for token in ("abc", "a.b.c", ""):
            with self.subTest(token=token), self.assertRaises(ValueError):
                session_key.split_cookie(token)


if __name__ == "__main__":
    unittest.main()
