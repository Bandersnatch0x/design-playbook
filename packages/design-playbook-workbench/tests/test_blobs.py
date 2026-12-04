#!/usr/bin/env python3
"""Content-addressed storage: the corruption and maintenance refuse faces.

A blob is addressed by its own digest, so every mismatch is corruption and
is refused rather than repaired. The maintenance scan also skips anything
that is not a content directory or is a write-time temp file.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from design_playbook_workbench.blobs import MAX_BLOB_BYTES, BlobStore
from design_playbook_workbench.errors import CORRUPT_CONTENT, WorkbenchError


class BlobStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = BlobStore(Path(self._tmp.name) / "blobs")

    def test_a_mismatched_expected_hash_is_corruption(self) -> None:
        with self.assertRaises(WorkbenchError) as caught:
            self.store.put(b"payload", expected_hash="sha256:" + "0" * 64)
        self.assertEqual(caught.exception.code, CORRUPT_CONTENT)
        self.assertFalse(self.store.exists("sha256:" + "0" * 64))

    def test_data_beyond_the_blob_limit_is_refused(self) -> None:
        with self.assertRaises(WorkbenchError):
            self.store.put(b"x" * (MAX_BLOB_BYTES + 1))

    def test_rewriting_over_corrupted_bytes_is_refused(self) -> None:
        record = self.store.put(b"payload")
        self.store.path_for(record.content_hash).write_bytes(b"corrupted")
        with self.assertRaises(WorkbenchError) as caught:
            self.store.put(b"payload")
        self.assertEqual(caught.exception.code, CORRUPT_CONTENT)

    def test_the_scan_skips_stray_files_and_write_time_temp_files(self) -> None:
        record = self.store.put(b"payload")
        root = self.store.root
        (root / "stray.txt").write_bytes(b"not a content directory")
        content_dir = self.store.path_for(record.content_hash).parent
        (content_dir / ".blob-inflight").write_bytes(b"temp")
        self.assertEqual(list(self.store.iter_hashes()), [record.content_hash])


if __name__ == "__main__":
    unittest.main()