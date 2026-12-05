"""Add reviewed native-row classification fields without modifying postings."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from erpnext_australian_localisation.setup.custom_fields import CUSTOM_FIELDS


def execute():
	create_custom_fields({name: CUSTOM_FIELDS[name] for name in ("Account", "Journal Entry Account")})
	if (
		frappe.db.get_value("AU Tax Code", "AUNOSCOPE", "tax_description")
		== "Outside BAS scope - agency disbursements"
	):
		frappe.db.set_value("AU Tax Code", "AUNOSCOPE", "tax_description", "Outside BAS scope")
