import os
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.exceptions import InvalidTag

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import vault


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        key, where = vault.load_key(self.home, use_keychain=False)
        self.assertEqual(where, "file")
        self.assertEqual(oct(os.stat(self.home / "chats.key").st_mode & 0o777), "0o600")
        self.v = vault.Vault(self.home / "chats", key)

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_and_list(self):
        msgs = [{"role": "user", "content": "how do I keep my prompts private"}, {"role": "assistant", "content": "run it locally"}]
        meta = self.v.save(msgs)
        self.assertEqual(self.v.get(meta["id"])["messages"], msgs)
        self.assertEqual(self.v.list()[0]["title"], "how do I keep my prompts private")

    def test_files_are_encrypted_and_private(self):
        meta = self.v.save([{"role": "user", "content": "my secret plan"}])
        p = self.home / "chats" / f"{meta['id']}.chat"
        self.assertNotIn(b"secret plan", p.read_bytes())
        self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")

    def test_tampering_and_swapping_are_detected(self):
        a = self.v.save([{"role": "user", "content": "a"}])["id"]
        b = self.v.save([{"role": "user", "content": "b"}])["id"]
        pa, pb = (self.home / "chats" / f"{x}.chat" for x in (a, b))
        pb.write_bytes(pa.read_bytes())  # chat id is bound as associated data
        with self.assertRaises(InvalidTag):
            self.v.get(b)
        blob = bytearray(pa.read_bytes())
        blob[-1] ^= 1
        pa.write_bytes(bytes(blob))
        with self.assertRaises(InvalidTag):
            self.v.get(a)
        self.assertEqual(self.v.list(), [])

    def test_ids_cannot_escape_the_folder(self):
        for bad in ("../x", "abc", "0123456789abcdeg", "/etc/passwd"):
            with self.assertRaises(ValueError):
                self.v.get(bad)

    def test_wrong_key_reads_nothing(self):
        cid = self.v.save([{"role": "user", "content": "x"}])["id"]
        other = vault.Vault(self.home / "chats", os.urandom(32))
        with self.assertRaises(InvalidTag):
            other.get(cid)


if __name__ == "__main__":
    unittest.main()
