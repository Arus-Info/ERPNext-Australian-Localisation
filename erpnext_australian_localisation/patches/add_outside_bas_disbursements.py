"""Install the explicit charge classification without adding transaction fields."""

import frappe

from erpnext_australian_localisation.gst.disbursements import OUTSIDE_BAS_CODE


def execute():
	if not frappe.db.exists("AU Tax Code", OUTSIDE_BAS_CODE):
		frappe.get_doc(
			{
				"doctype": "AU Tax Code",
				"tax_code": OUTSIDE_BAS_CODE,
				"tax_description": "Outside BAS scope - agency disbursements",
			}
		).insert(ignore_permissions=True)
	field = "Sales Taxes and Charges-au_tax_code"
	if frappe.db.exists("Custom Field", field):
		doc = frappe.get_doc("Custom Field", field)
		doc.read_only = 0
		doc.description = (
			"Use AUNOSCOPE only for confirmed agency disbursements on Actual "
			"clearing-account charges. Other codes follow the tax template."
		)
		doc.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Sales Taxes and Charges")
