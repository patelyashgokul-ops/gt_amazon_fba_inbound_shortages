from pathlib import Path
import os

from odoo import Command, fields
from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools import config

PREFIX = 'gt_amazon_fba_inbound_shortages.'


class FileStoreCase(TransactionCase):
    @classmethod
    def _gc_filestore(cls):
        # Test infrastructure only: Windows refuses unlink of readonly files.
        # Keep the real upstream collector and every test assertion enabled.
        # No source bytes are changed and no production hook is installed.
        if os.name == 'nt':
            folder = Path(config.filestore(cls.registry.db_name)).resolve()
            if folder.is_dir():
                for item in folder.rglob('*'):
                    if item.is_file():
                        item.chmod(0o666)
        return super()._gc_filestore()


class FbaCase(FileStoreCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Customer archives exclude generated evidence, including its directory.
        # Create the test artifact root when running the shipped tests directly.
        (Path(__file__).resolve().parents[1] / '.test').mkdir(exist_ok=True)
        cls.company = cls.env.company
        cls.company.currency_id = cls.env.ref('base.USD')
        cls.other = cls.env['res.company'].create({'name': 'FBA isolation company', 'currency_id': cls.env.ref('base.USD').id})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.other_warehouse = cls.env['stock.warehouse'].create({'name':'FBA Other WH','code':'FBO','company_id':cls.other.id})
        cls.manager = new_test_user(cls.env, login='fba_manager_test', groups=PREFIX+'group_manager', context={'no_reset_password':True}, company_id=cls.company.id, company_ids=[Command.set([cls.company.id, cls.other.id])])
        cls.operator = new_test_user(cls.env, login='fba_operator_test', groups=PREFIX+'group_operator', context={'no_reset_password':True}, company_id=cls.company.id)
        cls.auditor = new_test_user(cls.env, login='fba_auditor_test', groups=PREFIX+'group_auditor', context={'no_reset_password':True}, company_id=cls.company.id)
        cls.menv = cls.env(user=cls.manager, context=dict(cls.env.context, allowed_company_ids=[cls.company.id, cls.other.id], tracking_disable=True))
        cls.account = cls.make_account('Seller 00001')
        cls.unit = cls.env.ref('uom.product_uom_unit')
        cls.product = cls.env['product.product'].create({'name':'FBA Test Unit','type':'consu','uom_id':cls.unit.id,'standard_price':5})
        cls.mapping = cls.make_mapping(cls.product, '000SKU-A', '000FNSKU-A')

    @classmethod
    def make_account(cls, name='Seller B', company=None, warehouse=None):
        company = company or cls.company
        warehouse = warehouse or cls.warehouse
        return cls.menv['gt.fba.account'].create({'name':name,'seller_identifier':name,'marketplace_identifier':'US-001','country_id':cls.env.ref('base.us').id,'company_id':company.id,'currency_id':cls.env.ref('base.USD').id,'dispatch_type_id':warehouse.out_type_id.id,'dispatch_location_id':cls.env.ref('stock.stock_location_customers').id})

    @classmethod
    def make_mapping(cls, product, sku, fnsku=None, account=None):
        account = account or cls.account
        return cls.menv['gt.fba.sku.map'].create({'account_id':account.id,'company_id':account.company_id.id,'product_id':product.id,'merchant_sku':sku,'fnsku':fnsku,'asin':'000ASIN01'})

    def shipment(self, source='external', account=None, **kw):
        account = account or self.account
        vals={'amazon_shipment_id':'FBA-TEST-'+str(self.env['gt.fba.shipment'].search_count([])), 'account_id':account.id,'company_id':account.company_id.id,'warehouse_id':self.warehouse.id,'source_mode':source,'dispatch_date':fields.Date.today(),'source_explanation':'Synthetic 3PL test declared dispatch','external_reference':'EXT-0001','evidence_reference':'PRIVATE-TEST-PACKING-LIST','user_id':self.manager.id}
        vals.update(kw)
        return self.menv['gt.fba.shipment'].create(vals)

    def line(self, shipment, qty=10, mapping=None, **kw):
        vals={'shipment_id':shipment.id,'company_id':shipment.company_id.id,'mapping_id':(mapping or self.mapping).id,'actual_qty':qty}
        vals.update(kw)
        return self.menv['gt.fba.shipment.line'].create(vals)

    def pack(self, line, qty=None, identifier='CTN-001'):
        carton=self.menv['gt.fba.carton'].create({'shipment_id':line.shipment_id.id,'company_id':line.company_id.id,'identifier':identifier,'packed_by_id':self.manager.id})
        content=self.menv['gt.fba.carton.line'].create({'carton_id':carton.id,'company_id':line.company_id.id,'shipment_line_id':line.id,'quantity':qty if qty is not None else line.actual_qty})
        return carton,content

    def approve(self, shipment):
        shipment.write({'external_review_note':'Reviewed declared dispatch and private packing reference','planning_review_note':'Reviewed all planning differences'})
        if shipment.source_mode=='external':shipment.action_review_external()
        shipment.action_review_planning()
        for line in shipment.line_ids:
            if not line.cost_approved:
                line.write({'cost_review_note':'Manager accepts standard product cost as estimated exposure basis.'})
                line.action_approve_cost()

    def ready(self, qty=10):
        shipment=self.shipment();line=self.line(shipment,qty);carton,content=self.pack(line)
        self.approve(shipment);shipment.action_prepare_dispatch()
        return shipment,line,carton,content

    def transfer(self, done=10, demand=100, unit=None, completed=True, picking_type=None, destination=None):
        unit=unit or self.unit
        ptype=picking_type or self.warehouse.out_type_id
        dest=destination or self.env.ref('stock.stock_location_customers')
        picking=self.env['stock.picking'].create({'picking_type_id':ptype.id,'location_id':self.warehouse.lot_stock_id.id,'location_dest_id':dest.id})
        move=self.env['stock.move'].create({'product_id':self.product.id,'product_uom_qty':demand,'uom_id':unit.id,'picking_id':picking.id,'location_id':picking.location_id.id,'location_dest_id':dest.id,'company_id':self.company.id})
        move._action_confirm()
        if completed:
            move.quantity=done
            move.picked=True
            move._action_done(cancel_backorder=True)
        return picking

    def allocate(self, shipment, picking):
        return self.menv['gt.fba.dispatch.source'].create({'shipment_id':shipment.id,'company_id':shipment.company_id.id,'picking_id':picking.id})
