"""Windows adaptation around Odoo's unchanged, transactional file collector.

Only filesystem attributes and stranded GC markers are repaired. Referenced-file
selection, grace periods, concurrent-write checks and deletion remain Odoo's.
"""
import hashlib
import os
from pathlib import Path
import re
import stat
import time

from odoo import models


class AttachmentFilestore(models.Model):
    _inherit = 'ir.attachment'

    def _gc_file_store_unsafe(self, grace_period):
        if os.name != 'nt':
            return super()._gc_file_store_unsafe(grace_period)
        root = Path(self._filestore()).resolve()
        checklist = root / 'checklist'
        restore = {}

        def contained(path):
            return path.resolve().is_relative_to(root) and not path.is_symlink()

        def writable(path):
            if not contained(path):
                raise OSError('Attachment cleanup path escapes its filestore')
            try:
                mode = path.stat().st_mode
                if not mode & stat.S_IWRITE:
                    restore[path] = mode
                    path.chmod(mode | stat.S_IWRITE)
            except FileNotFoundError:
                pass

        def checksum(path):
            with path.open('rb') as stream:
                return hashlib.file_digest(stream, 'sha1').hexdigest()

        try:
            # Older failed Windows unlink attempts can leave a data file after
            # the core has already removed its checklist marker. Recover it to
            # the regular reference-checked collector, never delete it blindly.
            for pending in root.glob('*/*.__gc'):
                name=pending.name.removesuffix('.__gc')
                if not re.fullmatch(r'[0-9a-f]{40}',name) or pending.parent.name != name[:2] or not contained(pending):
                    continue
                marker=checklist/name[:2]/name
                if marker.exists() or marker.with_name(name+'.__gc').exists():
                    continue
                original=pending.with_name(name)
                if checksum(pending) != name or original.exists() and checksum(original) != name:
                    raise OSError('Conflicting interrupted attachment cleanup; bytes retained')
                writable(pending);writable(original)
                if original.exists():
                    pending.unlink()
                else:
                    os.replace(pending,original)
                    if pending in restore:
                        restore[original]=restore.pop(pending)
                marker.parent.mkdir(parents=True,exist_ok=True)
                marker.touch()
            if checklist.is_dir():
                for marker in checklist.glob('*/*'):
                    if not contained(marker) or not marker.is_file():
                        continue
                    name = marker.name.removesuffix('.__gc')
                    if not re.fullmatch(r'[0-9a-f]{40}', name) or marker.parent.name != name[:2]:
                        continue
                    original = root / name[:2] / name
                    pending = original.with_name(name + '.__gc')
                    writable(original)
                    writable(pending)
                    writable(marker)
                    if marker.name.endswith('.__gc'):
                        # Restore an interrupted move before the upstream collector
                        # sees a suffixed name it cannot pass to _full_path().
                        if pending.exists():
                            if original.exists():
                                if checksum(original) != name or checksum(pending) != name:
                                    raise OSError('Conflicting interrupted attachment cleanup; bytes retained')
                                pending.unlink()
                            else:
                                os.replace(pending, original)
                                if pending in restore:
                                    restore[original] = restore.pop(pending)
                        target = marker.with_name(name)
                        try:
                            if target.exists():
                                marker.unlink()
                            else:
                                os.replace(marker, target)
                        except FileNotFoundError:
                            pass  # Another collector already recovered this marker.
            upload = root / 'upload'
            if upload.is_dir():
                for path in upload.rglob('*'):
                    if contained(path) and path.is_file() and path.stat().st_mtime < time.time() - grace_period:
                        writable(path)
            return super()._gc_file_store_unsafe(grace_period)
        finally:
            # Surviving referenced originals keep their read-only protection.
            for path, mode in restore.items():
                try:
                    path.chmod(mode)
                except FileNotFoundError:
                    pass
