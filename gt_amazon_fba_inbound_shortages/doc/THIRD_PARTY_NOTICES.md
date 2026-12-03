# License and asset provenance

Addon source, documentation and original publisher artwork: Copyright 2026
Golok Technology, distributed under the Odoo Proprietary License v1.0 in LICENSE.
Odoo is a separate dependency; its source is not redistributed in this archive.

The inspected Odoo Community `stock` and `mail` dependencies declare LGPL-3.
The official Odoo Apps license-compatibility table permits LGPL-3 dependencies
for an OPL-1 module: https://apps.odoo.com/apps/faq . See also
https://www.odoo.com/documentation/20.0/legal/licenses.html . The local core
license is LGPLv3. This addon extends/imports supported Odoo APIs; it does not
bundle Odoo core or proprietary third-party addon source.

Python imports use the standard library or dependencies already required by
Odoo (including python-dateutil and Pillow); none of these libraries is vendored
in this package. Browser code uses Odoo web/OWL services and native CSS; no CDN,
remote fonts or chart libraries are included. System fonts remain installed
on the customer's operating system and are not distributed.

Screenshots are authentic captures of Odoo using synthetic QA data. Source
evidence and policy fixtures are explicitly synthetic and carry no authentic
supplier, carrier or Amazon claim. Original application artwork uses no Amazon
logo. Amazon and Odoo names identify the respective products/platform only;
there is no endorsement or certification claim.
