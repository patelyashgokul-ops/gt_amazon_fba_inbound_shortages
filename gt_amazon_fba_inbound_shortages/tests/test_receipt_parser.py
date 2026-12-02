import base64

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from ..models import receipt_parser as p


@tagged('post_install', '-at_install', 'fba_phase2')
class TestReceiptParser(TransactionCase):
    def config(self, **kw):
        return dict(report_type='cumulative_snapshot', semantics='cumulative', delimiter=',',
                    encoding='auto', header_row=1, mapping=dict(p.DEFAULT_MAPPING),
                    coverage='full', date_format='', timezone='', **kw)

    def parse(self, content=None, config=None):
        content = content if content is not None else b'Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\nFBA-TEST,000SKU,0,2026-11-01T12:00:00Z\n'
        return p.parse(content, config or self.config(), 'FBA-TEST')

    def test_T01_valid_csv(self):
        rows, excluded, total = self.parse()
        self.assertEqual((rows[0]['sku'], total, excluded), ('000SKU', 1, {}))

    def test_T02_tsv(self):
        config=self.config();config['delimiter']='\t'
        self.assertEqual(self.parse(b'Shipment ID\tMerchant SKU\tReceived Quantity\tReport Timestamp\nFBA-TEST\t000SKU\t10\t2026-11-01T12:00:00Z\n', config)[0][0]['received'],10)

    def test_T03_utf8_bom(self):
        content=b'\xef\xbb\xbfShipment ID,Merchant SKU,Received Quantity,Report Timestamp\nFBA-TEST,000SKU,1,2026-11-01T12:00:00Z'
        self.assertEqual(self.parse(content)[0][0]['sku'],'000SKU')

    def test_T04_utf16_bom(self):
        text='Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\nFBA-TEST,000SKU,1,2026-11-01T12:00:00Z'
        for encoding in ('utf-16','utf-16-be'):
            content=text.encode(encoding)
            if encoding=='utf-16-be':content=b'\xfe\xff'+content
            self.assertEqual(self.parse(content)[0][0]['received'],1)

    def test_T05_quotes_line_endings(self):
        for ending in ('\n','\r\n'):
            raw=('Shipment ID,Merchant SKU,Received Quantity,Report Timestamp'+ending+'FBA-TEST,"SKU,with ""quotes""",1,2026-11-01T12:00:00Z'+ending).encode()
            self.assertEqual(self.parse(raw)[0][0]['sku'],'SKU,with "quotes"')

    def test_T06_empty(self):
        for raw in (b'',b'\n',b'Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\n'):
            with self.assertRaises(ValueError):self.parse(raw)

    def test_T07_malformed(self):
        for raw in (b'"unterminated',b'a,b"quote',b'"a"junk,b',b'a,b\n1,2,3',b'a\x00b'):
            with self.assertRaises(ValueError):self.parse(raw)

    def test_T08_encoding(self):
        for raw in (b'\x80bad',b'\xff\xfe\x00\x00bad'):
            with self.assertRaises(ValueError):self.parse(raw)
        config=self.config();config['encoding']='utf-16'
        with self.assertRaises(ValueError):self.parse(b'not marked utf16',config)

    def test_T09_size(self):
        with self.assertRaises(ValueError):p.upload_bytes(b'A'*(((p.MAX_BYTES+2)//3)*4+4))
        with self.assertRaises(ValueError):p.upload_bytes(base64.b64encode(b'a'*(p.MAX_BYTES+1)))
        with self.assertRaises(ValueError):self.parse(b'a'*(p.MAX_BYTES+1))
        # UTF-16 input can grow on conversion to UTF-8; validate decoded size too.
        raw=('\u0800'*(p.MAX_BYTES//3+1)).encode('utf-16')
        with self.assertRaisesRegex(ValueError,'Decoded text'):self.parse(raw)

    def test_T10_limits(self):
        with self.assertRaises(ValueError):self.parse((','.join('c'+str(i) for i in range(101))+'\n').encode())
        raw=b'Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\n'+b'OTHER,S,1,2026-11-01T12:00:00Z\n'*100001
        with self.assertRaisesRegex(ValueError,'row or column'):self.parse(raw)
        with self.assertRaises(ValueError):self.parse(b'Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\nFBA-TEST,'+b'a'*4097+b',1,2026-11-01T12:00:00Z')

    def test_T11_missing_header(self):
        with self.assertRaisesRegex(ValueError,'required header'):self.parse(b'Shipment ID,Merchant SKU\nFBA-TEST,SKU')

    def test_T12_duplicate_header(self):
        with self.assertRaisesRegex(ValueError,'Duplicate headers'):self.parse(b'Shipment ID,Merchant SKU,Received Quantity,Received Quantity\nFBA-TEST,SKU,1,1')

    def bad_quantity(self, value):
        raw=('Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\nFBA-TEST,SKU,'+value+',2026-11-01T12:00:00Z').encode()
        self.assertTrue(self.parse(raw)[0][0]['errors'])

    def test_T13_negative(self):self.bad_quantity('-1')
    def test_T14_fractional(self):self.bad_quantity('1.5')
    def test_T15_numeric(self):
        for value in ('NaN','Infinity','1e3','1000000001','999999999999999999999999','1.000','+1'):
            self.bad_quantity(value)

    def test_T16_dates(self):
        for value in ('01/02/2026','2026-11-01','2026-99-99T00:00:00Z','2026-11-01T00:00:00'):
            with self.assertRaises(ValueError):p.timestamp(value,self.config())
        config=self.config();config.update(date_format='%Y-%m-%d %H:%M:%S',timezone='America/New_York')
        with self.assertRaises(ValueError):p.timestamp('2026-11-01 01:30:00',config)

    def test_T17_zero(self):self.assertEqual(self.parse()[0][0]['received'],0)

    def test_profile_configuration(self):
        for change in ({'mapping':{'shipment':'ID','sku':'ID','received':'qty'}}, {'header_row':0},
                       {'semantics':'event'},{'timezone':'Invalid/Timezone'}, {'mapping':{'asin':'ASIN','shipment':'ID','received':'qty'}}):
            config=self.config();config.update(change)
            with self.assertRaises(ValueError):p.validate_config(config)
