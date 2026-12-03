"""Remove module-owned dynamic configuration during explicit uninstall."""


def uninstall_hook(env):
    # Per-company recovery sequences are created through supported ORM hooks,
    # rather than XML data, so normal external-ID cleanup does not own them.
    env['ir.sequence'].search([('code', '=', 'gt.fba.recovery')]).unlink()
