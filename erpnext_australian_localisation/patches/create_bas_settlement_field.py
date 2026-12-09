import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from erpnext_australian_localisation.setup.custom_fields import CUSTOM_FIELDS


def execute():
	create_custom_fields({"Journal Entry": CUSTOM_FIELDS["Journal Entry"]}, update=1)
	frappe.clear_cache(doctype="Journal Entry")

	# Fill in the BAS settlement accounts where the company uses the numbered Australian chart of accounts
	for setup in frappe.get_all(
		"AU Simpler BAS Report Setup",
		fields=["name", "company", "ato_payment_clearing_account", "rounding_off_account"],
	):
		defaults = {
			"ato_payment_clearing_account": frappe.db.get_value(
				"Account",
				{"account_name": "GST Payments to ATO", "account_number": "22030", "company": setup.company},
				"name",
			),
			"rounding_off_account": frappe.db.get_value(
				"Account",
				{"account_name": "Rounding off", "account_number": "67055", "company": setup.company},
				"name",
			),
		}
		values = {
			fieldname: account
			for fieldname, account in defaults.items()
			if account and not setup.get(fieldname)
		}
		if values:
			frappe.db.set_value("AU Simpler BAS Report Setup", setup.name, values)
