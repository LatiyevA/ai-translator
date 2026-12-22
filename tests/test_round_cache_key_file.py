"""The cache key file: a failed write leaves no empty file, and an empty file left by a crash is made again."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import errno
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import seal


class CacheKeyFileTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        seal._load.cache_clear()
        self.addCleanup(seal._load.cache_clear)

    def test_a_full_disk_leaves_no_key_file_behind(self):
        path = self.folder / "settings" / "cache-key"
        real_fsync = os.fsync

        def full(descriptor):
            raise OSError(errno.ENOSPC, "No space left on device")

        with patch.object(os, "fsync", full), self.assertRaises(OSError):
            seal._load(path)
        self.assertFalse(path.exists())
        self.assertEqual(list(path.parent.iterdir()), [])
        with patch.object(os, "fsync", real_fsync):
            self.assertEqual(len(seal._load(path)), seal.KEY_BYTES)

    def test_an_old_empty_key_file_is_made_again(self):
        path = self.folder / "cache-key"
        path.write_bytes(b"")
        old = time.time() - 2 * seal.STALE_PARTIAL_KEY
        os.utime(path, (old, old))
        key = seal._load(path)
        self.assertEqual(len(key), seal.KEY_BYTES)
        self.assertEqual(path.read_bytes(), key)

    def test_a_longer_key_file_is_still_damaged(self):
        path = self.folder / "cache-key"
        path.write_bytes(b"x" * (seal.KEY_BYTES + 1))
        with self.assertRaisesRegex(OSError, "повреждён"):
            seal._load(path)

    def test_an_existing_key_is_kept(self):
        path = self.folder / "cache-key"
        path.write_bytes(b"k" * seal.KEY_BYTES)
        self.assertEqual(seal._load(path), b"k" * seal.KEY_BYTES)


class KeyPathTests(TestCase):
    def test_a_home_path_is_expanded_and_a_relative_one_refused(self):
        from unittest.mock import patch

        from ai_translator.seal import KEY_FILE_ENV, key_path

        with patch.dict("os.environ", {KEY_FILE_ENV: "~/ai-key"}):
            self.assertEqual(key_path(), Path("~/ai-key").expanduser())
        with patch.dict("os.environ", {KEY_FILE_ENV: "keys/ai-key"}), self.assertRaisesRegex(ValueError, "полный путь"):
            key_path()
