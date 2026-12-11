import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot import crypto  # noqa: E402


class CryptoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        crypto.configure(self.tmp.name)

    def test_roundtrip_and_no_plaintext(self):
        sealed = crypto.seal('{"api_key":"sk-secret"}')
        self.assertTrue(sealed.startswith(crypto.PREFIX))
        self.assertNotIn("sk-secret", sealed)
        self.assertEqual(crypto.open_sealed(sealed), '{"api_key":"sk-secret"}')

    def test_tamper_returns_empty(self):
        sealed = crypto.seal("hello")
        broken = sealed[:-4] + "AAAA"
        self.assertEqual(crypto.open_sealed(broken), "")

    def test_plain_text_passthrough(self):
        self.assertEqual(crypto.open_sealed("plain"), "plain")


if __name__ == "__main__":
    unittest.main()
