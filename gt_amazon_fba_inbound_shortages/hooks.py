"""Remove module-owned dynamic configuration during explicit uninstall."""


def uninstall_hook(env):
    # Per-company recovery sequences are created through supported ORM hooks,
    # rather than XML data, so normal external-ID cleanup does not own them.
    env['ir.sequence'].search([('code', '=', 'gt.fba.recovery')]).unlink()
    # A customer can use a supplied demo product on a real stock transfer.
    # Odoo's module-data cleanup otherwise owns that product and may remove
    # its movements on repeated uninstall/reinstall cycles. Detach only the
    # demo external ID when stock history uses the product; keep both facts.
    references = env['ir.model.data'].search([
        ('module', '=', 'gt_amazon_fba_inbound_shortages'),
        ('model', '=', 'product.product'),
    ])
    for reference in references:
        if env['stock.move'].search_count([('product_id', '=', reference.res_id)], limit=1):
            reference.unlink()
