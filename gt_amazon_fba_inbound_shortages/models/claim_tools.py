"""Bounded, deterministic claim document and date utilities. No Amazon defaults."""
import csv
import hashlib
import io
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta


DISCLAIMER = ('This document is an internally prepared shipment reconciliation and supporting evidence summary. '
              'It is not an Amazon-issued document or a guarantee of reimbursement.')
CATEGORIES = [(k, v) for k, v in (
    ('purchase', 'Purchase Invoice'), ('ownership', 'Ownership Proof'), ('supplier', 'Supplier Invoice'),
    ('packing', 'Packing List'), ('carton', 'Carton Contents'), ('tracking', 'Carrier Tracking'),
    ('delivery', 'Proof of Delivery'), ('lading', 'Bill of Lading'), ('dispatch', 'Dispatch Stock Transfer'),
    ('confirmation', 'Amazon Shipment Confirmation'), ('receipt', 'Amazon Receipt Report'),
    ('reconciliation', 'Shipment Reconciliation'), ('correspondence', 'Amazon Case Correspondence'),
    ('additional', 'Additional Supporting Document'))]


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def safe_name(name):
    if not name or any(c in name for c in ('/', '\\', '\x00')) or name in ('.', '..') or ':' in name:
        raise ValueError('Use a filename without paths, drive names or traversal elements.')
    value = re.sub(r'[^A-Za-z0-9._ -]', '_', name).strip(' .')[:120]
    if not value:
        raise ValueError('A usable filename is required.')
    return value


def document_type(raw, filename, maximum=20 * 1024 * 1024):
    safe_name(filename)
    if not raw or len(raw) > maximum:
        raise ValueError('Evidence must contain between 1 byte and %s bytes.' % maximum)
    ext = filename.rsplit('.', 1)[-1].lower()
    if ext == 'pdf' and raw.startswith(b'%PDF-') and b'%%EOF' in raw[-2048:]:
        # Active PDF actions are inappropriate for this evidence repository.
        if any(token in raw for token in (b'/JavaScript', b'/JS', b'/Launch', b'/EmbeddedFile')):
            raise ValueError('Active or embedded PDF content is not supported.')
        return 'application/pdf'
    if ext == 'png' and raw.startswith(b'\x89PNG\r\n\x1a\n'):
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        return 'image/png'
    if ext in ('jpg', 'jpeg') and raw.startswith(b'\xff\xd8\xff'):
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        return 'image/jpeg'
    if ext in ('csv', 'tsv', 'txt'):
        value = raw.decode('utf-8-sig')
        if any(ord(c) < 32 and c not in '\r\n\t' for c in value):
            raise ValueError('Binary content is not a text document.')
        if re.search(r'<\s*[/!]?[a-z]|javascript:|<\?|#!', value, re.I):
            raise ValueError('HTML, XML and script content are not supported evidence.')
        return {'csv': 'text/csv', 'tsv': 'text/tab-separated-values', 'txt': 'text/plain'}[ext]
    raise ValueError('Unsupported evidence type or invalid file signature.')


def csv_bytes(rows):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    for row in rows:
        writer.writerow([("'" + str(v)) if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')) else v for v in row])
    return stream.getvalue().encode('utf-8-sig')


def window(anchor, earliest, latest, unit='days', inclusive_start=True, inclusive_end=True):
    if not anchor or earliest < 0 or latest < earliest:
        raise ValueError('A verified anchor and valid nonnegative policy offsets are required.')
    delta = lambda n: relativedelta(months=n) if unit == 'months' else timedelta(days=n)
    return (anchor + delta(earliest) + timedelta(days=0 if inclusive_start else 1),
            anchor + delta(latest) - timedelta(days=0 if inclusive_end else 1))


def local_date(timezone, instant=None):
    return (instant or datetime.now(ZoneInfo('UTC'))).astimezone(ZoneInfo(timezone)).date()
