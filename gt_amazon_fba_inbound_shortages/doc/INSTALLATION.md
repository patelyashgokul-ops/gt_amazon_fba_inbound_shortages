# Installation and updates

Supported target: Odoo 20 Community only. Dependencies: `stock` and `mail`,
including their standard Community dependencies. No Enterprise addon or Amazon
API credentials are required. Use the Python/PostgreSQL versions supported by
your Odoo 20 deployment; the exact QA environment is recorded separately.

1. Back up both the database and filestore. Test in a duplicate environment first.
2. Extract the archive once. Put `gt_amazon_fba_inbound_shortages/` in a configured
   custom addons directory. Keep its name unchanged.
3. Install Odoo's runtime requirements and configure PostgreSQL normally.
4. Restart Odoo, update the Apps list and install **Amazon FBA Inbound Shortages**.
   Install without demo data in production.
5. Assign an FBA Manager and configure the company, warehouse, final outgoing
   operation, seller account and exact SKU mappings before creating shipments.
6. Configure a working Odoo-supported wkhtmltopdf binary for claim PDFs. Confirm
   that the Odoo server can reach its own report URL and load its report assets.
7. Verify a synthetic shipment, normalized receipt import, PDF and ZIP download
   before entering operational data. Configure dated currency rates when needed.

For updates: back up, replace the addon directory with the purchased version,
restart and update the module with the Apps update action or Odoo's `-u
gt_amazon_fba_inbound_shortages -d YOUR_TEST_DATABASE --stop-after-init` command.
Perform the same update in production only after verifying the test duplicate.
Do not delete frozen records or edit database tables to bypass upgrade errors.

Use standard file-backed attachments on the verified Windows deployment.
The addon extends Odoo's collector to handle Windows read-only file deletion
and interrupted cleanup. Referenced original bytes, their read-only protection,
normal grace periods and Odoo's reference/concurrent-write checks are preserved.
The extension runs while this addon is installed; no core patch or test-only
permission cleanup is needed. Include the addon when validating server updates.
Database attachment storage is not a validated workaround: newly compiled Odoo
asset attachments can redirect to their own URLs in this revision. Do not change
an existing evidence backend without a qualified migration; immutable source
document protection rejects ordinary source attachment rewrites, including
standard force-storage migration. Ask support to qualify the deployment first.

Include all private evidence and its chosen backend in backups, control server
access and configure HTTPS at your reverse proxy.
Evidence defaults to 20 MB per file, 200 package documents and 100 MB total
package size; a manager can reduce seller-account limits.

Uninstall is destructive to this addon's custom records; it is not an archival
procedure. Back up first and retain required PDF/ZIP exports separately under
your document-retention policy. Standard stock records are outside this
addon's analytical ledger. Used synthetic demo products are detached from module
ownership on uninstall so their standard stock history is retained. Odoo may
retain other referenced standard demo company/warehouse records. Reinstall does
not restore removed custom history.

Standard Odoo regression tests are included for dedicated test databases only.
They require an actual supported headless browser for HttpCase tests and a
working PDF renderer. Do not run destructive release tests on production.

Support: patelyash.gokul@gmail.com.
