"""Real default-backend Windows cleanup, without test permission workarounds."""
import hashlib
import os
from pathlib import Path
import stat
import time
from uuid import uuid4

from odoo import api
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools.binary import BinaryBytes


@tagged('post_install', '-at_install', 'fba_storage')
class TestProductionFilestore(TransactionCase):
    def run_cleanup(self, *, referenced=False, interrupted=False, duplicate=False):
        with self.registry._db.cursor() as cr:
            env = api.Environment(cr, 1, {})
            raw = ('SYNTHETIC Windows storage qualification ' + uuid4().hex).encode()
            attachment = env['ir.attachment'].create({'name':'SYNTHETIC storage QA.txt', 'raw':BinaryBytes(raw)})
            cr.commit()
            original = Path(attachment._full_path(attachment.store_fname))
            marker = Path(attachment._full_path('checklist')) / attachment.store_fname
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch(); os.utime(marker, (time.time()-7200,)*2)
            original.chmod(stat.S_IREAD)
            pending = original.with_name(original.name + '.__gc')
            pending_marker = marker.with_name(marker.name + '.__gc')
            if not referenced:
                attachment.unlink(); cr.commit()
            if interrupted:
                os.replace(original, pending); os.replace(marker, pending_marker)
                if duplicate:
                    original.write_bytes(raw); original.chmod(stat.S_IREAD)
            env['ir.attachment']._gc_file_store_unsafe(0)
            cr.commit()
            self.assertFalse(pending.exists())
            self.assertFalse(marker.exists() or pending_marker.exists())
            self.assertEqual(original.exists(), referenced)
            if referenced:
                self.assertEqual(original.read_bytes(), raw)
                self.assertEqual(hashlib.sha1(original.read_bytes()).hexdigest(), original.name)
                self.assertFalse(original.stat().st_mode & stat.S_IWRITE)
                attachment.unlink(); cr.commit()
                env['ir.attachment']._gc_file_store_unsafe(0)
                self.assertFalse(original.exists())

    def test_windows_readonly_unreferenced_cleanup(self):
        self.run_cleanup()

    def test_windows_referenced_bytes_and_readonly_preserved(self):
        self.run_cleanup(referenced=True)

    def test_interrupted_unreferenced_cleanup(self):
        self.run_cleanup(interrupted=True)

    def test_interrupted_referenced_original_recovered(self):
        self.run_cleanup(interrupted=True, referenced=True)

    def test_interrupted_duplicate_keeps_live_original(self):
        self.run_cleanup(interrupted=True, referenced=True, duplicate=True)
