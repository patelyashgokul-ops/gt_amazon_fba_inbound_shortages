"""Bounded, deterministic parsing of Golok normalized cumulative observations.

No Odoo dependency: this module can also validate fixture files offline.
"""
import base64
import binascii
import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone

import pytz

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100000
MAX_COLUMNS = 100
MAX_FIELD = 4096
MAX_QUANTITY = 1000000000
FIELDS = ('shipment', 'sku', 'fnsku', 'asin', 'received', 'expected', 'asof', 'status', 'fc', 'source_id')
DEFAULT_MAPPING = {'shipment': 'Shipment ID', 'sku': 'Merchant SKU', 'fnsku': 'FNSKU',
                   'received': 'Received Quantity', 'asof': 'Report Timestamp'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def upload_bytes(value):
    if not value or len(value) > ((MAX_BYTES + 2) // 3) * 4:
        raise ValueError('Upload is empty or exceeds the 10 MB encoded upload limit.')
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('Invalid binary upload encoding.') from exc
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError('Decoded upload is empty or exceeds 10 MB.')
    return raw


def validate_config(c):
    if c.get('report_type') != 'cumulative_snapshot' or c.get('semantics') != 'cumulative':
        raise ValueError('Only cumulative shipment-SKU receipt snapshots are supported; event and inventory ledger reports are unsupported.')
    if c.get('delimiter') not in (',', '\t', ';', '|'):
        raise ValueError('Choose comma, tab, semicolon or pipe delimiter.')
    if c.get('encoding') not in ('auto', 'utf-8', 'utf-16'):
        raise ValueError('Unsupported encoding.')
    if not isinstance(c.get('header_row'), int) or not 1 <= c['header_row'] <= 20:
        raise ValueError('Header row must be between 1 and 20.')
    if c.get('coverage') not in ('full', 'partial'):
        raise ValueError('Select full or partial snapshot coverage.')
    mapping = c.get('mapping')
    if not isinstance(mapping, dict) or set(mapping) - set(FIELDS):
        raise ValueError('Column mapping must use the documented canonical field keys.')
    if any(not isinstance(v, str) or not v.strip() or len(v) > MAX_FIELD for v in mapping.values()):
        raise ValueError('Column mapping headers must be bounded nonempty strings.')
    if len(set(mapping.values())) != len(mapping):
        raise ValueError('Ambiguous column mapping: each source column may populate only one canonical field.')
    if not {'shipment', 'received'} <= mapping.keys() or not ({'sku', 'fnsku'} & mapping.keys()):
        raise ValueError('Map shipment, received quantity and Merchant SKU or FNSKU.')
    if c.get('timezone') and c['timezone'] not in pytz.all_timezones_set:
        raise ValueError('Unknown source timezone.')
    if c.get('date_format') and len(c['date_format']) > 100:
        raise ValueError('Date format exceeds 100 characters.')


def timestamp(value, config):
    try:
        if config.get('date_format'):
            result = datetime.strptime(value, config['date_format'])
        else:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})', value):
                raise ValueError('Use an ISO 8601 timestamp with explicit timezone, e.g. 2026-11-01T12:00:00Z.')
            result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None:
            if not config.get('timezone'):
                raise ValueError('Naive source dates require an explicit profile timezone.')
            result = pytz.timezone(config['timezone']).localize(result, is_dst=None)
        return result.astimezone(timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, OverflowError, pytz.InvalidTimeError) as exc:
        raise ValueError('Invalid or ambiguous report timestamp: %s' % str(exc)[:180]) from exc


def quantity(value):
    if not re.fullmatch(r'[0-9]{1,10}', value) or int(value) > MAX_QUANTITY:
        raise ValueError('Quantity must be an integer from 0 through 1,000,000,000 without separators.')
    return int(value)


def _check_quotes(text, delimiter):
    # csv.strict rejects unterminated quotes but accepts quotes inside bare fields.
    state = 'start'
    for char in text:
        if state == 'quoted':
            if char == '"':
                state = 'closed'
        elif state == 'closed':
            if char == '"':
                state = 'quoted'
            elif char == delimiter or char in '\r\n':
                state = 'start'
            else:
                raise ValueError('Malformed quoting after a quoted field.')
        elif char == '"':
            if state != 'start':
                raise ValueError('Malformed quote in an unquoted field.')
            state = 'quoted'
        elif char == delimiter or char in '\r\n':
            state = 'start'
        else:
            state = 'bare'
    if state == 'quoted':
        raise ValueError('Unterminated quoted field.')


def parse(raw, config, selected_shipment, manual_asof=None):
    validate_config(config)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError('Empty file or file size exceeds 10 MB.')
    encoding = config['encoding']
    if raw.startswith((b'\xff\xfe\x00\x00', b'\x00\x00\xfe\xff')):
        raise ValueError('UTF-32 is unsupported.')
    if encoding == 'auto':
        encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    elif encoding == 'utf-8':
        encoding = 'utf-8-sig'
    if encoding == 'utf-16' and not raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        raise ValueError('UTF-16 requires a byte order mark for reliable identification.')
    try:
        text = raw.decode(encoding, errors='strict')
    except UnicodeError as exc:
        raise ValueError('Invalid or unsupported text encoding.') from exc
    if any(ord(c) < 32 and c not in '\t\r\n' for c in text):
        raise ValueError('Unsupported binary or control characters.')
    if len(text.encode('utf-8')) > MAX_BYTES:
        raise ValueError('Decoded text exceeds 10 MB.')
    _check_quotes(text, config['delimiter'])
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=config['delimiter'], strict=True)
    mapping = config['mapping']
    selected, excluded, total = [], {}, 0
    try:
        for _ in range(config['header_row']):
            headers = next(reader)
        headers = [h.strip() for h in headers]
        if len(headers) > MAX_COLUMNS or any(len(h) > MAX_FIELD for h in headers):
            raise ValueError('Header exceeds column or field limits.')
        if len(set(headers)) != len(headers):
            raise ValueError('Duplicate headers are unsupported.')
        needed = {'shipment', 'received'}
        if any(mapping[k] not in headers for k in needed):
            raise ValueError('Missing required header.')
        if not any(mapping.get(key) in headers for key in ('sku', 'fnsku')):
            raise ValueError('Missing required header for Merchant SKU or FNSKU.')
        if not manual_asof and ('asof' not in mapping or mapping['asof'] not in headers):
            raise ValueError('Provide a report timestamp column or a manual verified as-of timestamp.')
        positions = {key: headers.index(header) for key, header in mapping.items() if header in headers}
        for cells in reader:
            total += 1
            if total > MAX_ROWS or len(cells) > MAX_COLUMNS:
                raise ValueError('Source row or column limit exceeded.')
            if len(cells) != len(headers) or any(len(cell) > MAX_FIELD for cell in cells):
                raise ValueError('Row width or individual field length is invalid at source row %s.' % reader.line_num)
            row = {k: cells[pos].strip() for k, pos in positions.items()}
            sid = row.get('shipment', '')
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', sid):
                raise ValueError('Invalid shipment identifier at source row %s.' % reader.line_num)
            if sid != selected_shipment:
                excluded[sid] = excluded.get(sid, 0) + 1
                continue
            errors = []
            if not row.get('sku') and not row.get('fnsku'):
                errors.append('SKU_IDENTITY: Merchant SKU or FNSKU is required; ASIN alone is insufficient.')
            for key in ('received', 'expected'):
                if key == 'expected' and not row.get(key):
                    row[key] = None
                    continue
                try:
                    row[key] = quantity(row.get(key, ''))
                except ValueError as exc:
                    errors.append('QUANTITY: %s' % exc)
                    row[key] = None
            try:
                source_time = row.get('asof')
                row['asof'] = timestamp(source_time, config) if source_time else manual_asof
                if not row['asof']:
                    raise ValueError('Missing report as-of timestamp.')
                if source_time and manual_asof and row['asof'] != manual_asof:
                    raise ValueError('Source and manual as-of timestamps disagree.')
                row['date_provenance'] = 'source' if source_time else 'manual'
            except ValueError as exc:
                errors.append('TIMESTAMP: %s' % exc)
            row.update(number=reader.line_num, raw=dict(zip(headers, cells)), errors=errors)
            selected.append(row)
    except (StopIteration, csv.Error) as exc:
        raise ValueError('Empty headers or malformed CSV/TSV.') from exc
    if not selected:
        raise ValueError('No rows for the explicitly selected target shipment.')
    return selected, excluded, total
