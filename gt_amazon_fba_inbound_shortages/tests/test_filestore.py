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
    def run_cleanup(self, *, referenced=False, interrupted=False, duplicate=False, orphan=False):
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
                if orphan:
                    pending_marker.unlink()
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

    def test_unmarked_orphan_referenced_bytes_recovered(self):
        self.run_cleanup(interrupted=True, referenced=True, orphan=True)

    def test_unmarked_orphan_unreferenced_cleanup(self):
        self.run_cleanup(interrupted=True, orphan=True)

    def test_readonly_abandoned_upload_cleanup(self):
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,1,{})
            folder=Path(env['ir.attachment']._full_path('upload'));folder.mkdir(exist_ok=True)
            path=folder/('SYNTHETIC-storage-'+uuid4().hex)
            path.write_bytes(b'SYNTHETIC abandoned upload');os.utime(path,(time.time()-7200,)*2);path.chmod(stat.S_IREAD)
            env['ir.attachment']._gc_file_store_unsafe(3600)
            self.assertFalse(path.exists())

    def test_grace_period_and_referenced_permissions_preserved(self):
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,1,{})
            raw=('SYNTHETIC grace '+uuid4().hex).encode()
            a=env['ir.attachment'].create({'name':'SYNTHETIC grace.txt','raw':BinaryBytes(raw)});cr.commit()
            path=Path(a._full_path(a.store_fname));marker=Path(a._full_path('checklist'))/a.store_fname
            path.chmod(stat.S_IREAD);marker.touch()
            env['ir.attachment']._gc_file_store_unsafe(3600)
            self.assertTrue(marker.exists());self.assertEqual(path.read_bytes(),raw)
            self.assertFalse(path.stat().st_mode & stat.S_IWRITE)
            a.unlink();cr.commit();env['ir.attachment']._gc_file_store_unsafe(0)
            self.assertFalse(path.exists())

    def test_conflicting_interrupted_bytes_are_never_overwritten(self):
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,1,{})
            raw=('SYNTHETIC interrupted '+uuid4().hex).encode()
            a=env['ir.attachment'].create({'name':'SYNTHETIC conflict.txt','raw':BinaryBytes(raw)});cr.commit()
            original=Path(a._full_path(a.store_fname));marker=Path(a._full_path('checklist'))/a.store_fname
            pending=original.with_name(original.name+'.__gc');pending_marker=marker.with_name(marker.name+'.__gc')
            os.replace(original,pending);os.replace(marker,pending_marker)
            wrong=b'SYNTHETIC conflicting original retained for investigation';original.write_bytes(wrong);original.chmod(stat.S_IREAD)
            try:
                with self.assertRaisesRegex(OSError,'Conflicting interrupted attachment cleanup'):
                    env['ir.attachment']._gc_file_store_unsafe(0)
                self.assertEqual(original.read_bytes(),wrong);self.assertEqual(pending.read_bytes(),raw)
                self.assertTrue(pending_marker.exists())
            finally:
                original.chmod(stat.S_IWRITE|stat.S_IREAD);original.write_bytes(raw)
                env['ir.attachment']._gc_file_store_unsafe(0)
                a.unlink();cr.commit();env['ir.attachment']._gc_file_store_unsafe(0)
