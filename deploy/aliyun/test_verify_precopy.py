import hashlib
import json
import pathlib
import tempfile
import unittest
from verify_precopy import verify


class VerifyPrecopyTests(unittest.TestCase):
    def test_digest_detects_same_size_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / 'file').write_bytes(b'abc')
            ledger = root / 'ledger'
            ledger.write_text(json.dumps({'path': 'file', 'bytes': 3,
                              'sha256': hashlib.sha256(b'abc').hexdigest()}))
            self.assertTrue(verify(root, ledger)['ok'])
            (root / 'file').write_bytes(b'abd')
            self.assertFalse(verify(root, ledger)['ok'])

    def test_rejects_paths_outside_root_and_empty_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            ledger = root / 'ledger'
            for name in ('../secret', '/secret', 'C:/secret', 'a\\b', 'a//b'):
                ledger.write_text(json.dumps({'path': name, 'bytes': 0,
                                  'sha256': hashlib.sha256(b'').hexdigest()}))
                with self.assertRaises(ValueError):
                    verify(root, ledger)
            ledger.write_text('')
            with self.assertRaises(ValueError):
                verify(root, ledger)

    def test_latest_successful_retry_replaces_old_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / 'file').write_bytes(b'new')
            ledger = root / 'ledger'
            ledger.write_text('\n'.join(json.dumps({'path': 'file', 'bytes': 3,
                              'sha256': hashlib.sha256(data).hexdigest()})
                              for data in (b'old', b'new')))
            result = verify(root, ledger)
            self.assertTrue(result['ok'])
            self.assertEqual(result['files'], 1)


if __name__ == '__main__':
    unittest.main()
