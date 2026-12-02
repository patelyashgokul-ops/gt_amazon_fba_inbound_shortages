from odoo import api, models, _
from odoo.exceptions import AccessError


class Attachment(models.Model):
    _inherit = 'ir.attachment'

    @api.model
    def _fba_parent(self, model, record_id):
        if model and model.startswith('gt.fba.') and model in self.env and record_id:
            return self.env[model].browse(record_id).exists()
        return None

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            parent = self._fba_parent(vals.get('res_model'), vals.get('res_id'))
            if parent:
                parent.check_access('write')
                if vals.get('public') or vals.get('access_token'):
                    raise AccessError(_('FBA supporting attachments must remain private.'))
        return super().create(vals_list)

    def write(self, vals):
        for r in self:
            old = self._fba_parent(r.res_model, r.res_id)
            new = self._fba_parent(vals.get('res_model', r.res_model), vals.get('res_id', r.res_id))
            if old or new:
                if old:
                    old.check_access('write')
                if new:
                    new.check_access('write')
                if vals.get('public', r.public) or vals.get('access_token', r.access_token):
                    raise AccessError(_('FBA attachments cannot be published or shared by token.'))
                if old and ('res_model' in vals or 'res_id' in vals) and (vals.get('res_model', r.res_model), vals.get('res_id', r.res_id)) != (r.res_model, r.res_id):
                    raise AccessError(_('FBA attachment reassignment is prohibited.'))
        return super().write(vals)
