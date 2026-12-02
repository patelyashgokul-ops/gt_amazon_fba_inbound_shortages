{
    'name': 'Amazon FBA Inbound Shortages',
    'summary': 'FBA shortage investigations, verified evidence, immutable claim approvals and manual case tracking',
    'author': 'Golok Technology',
    'version': '20.0.5.0.0',
    'category': 'Inventory/Inventory',
    'license': 'OPL-1',
    'price': 149.00,
    'currency': 'USD',
    'support': 'patelyash.gokul@gmail.com',
    'live_test_url': 'mailto:patelyash.gokul@gmail.com?subject=Amazon%20FBA%20Inbound%20Shortages%20-%20Schedule%20Demo&body=Please%20Schedule%20Demo%20for%20gt_amazon_fba_inbound_shortages.',
    'depends': ['stock', 'mail'],
    'data': ['security/groups.xml', 'security/ir.access.csv',
             'security/rules.xml', 'data/sequence.xml', 'views/fba_views.xml',
             'security/receipt_rules.xml', 'views/receipt_views.xml', 'security/reconciliation_rules.xml', 'views/reconciliation_views.xml',
             'security/claim/ir.access.csv', 'security/claim_rules.xml', 'data/claim_data.xml',
             'views/claim_views.xml', 'report/claim_report.xml', 'security/recovery/ir.access.csv', 'security/recovery_rules.xml', 'views/recovery_views.xml', 'security/recovery_extra.xml', 'views/recovery_resolution_views.xml', 'views/recovery_reporting_views.xml'],
    'assets': {'web.assets_backend': ['gt_amazon_fba_inbound_shortages/static/src/dashboard.js', 'gt_amazon_fba_inbound_shortages/static/src/dashboard.xml', 'gt_amazon_fba_inbound_shortages/static/src/dashboard.scss']},
    'demo': ['data/demo.xml'],
    'application': True,
    'installable': True,
}


