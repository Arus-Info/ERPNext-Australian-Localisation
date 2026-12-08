import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from erpnext_australian_localisation.overrides.company import get_default_settlement_accounts
from erpnext_australian_localisation.setup.custom_fields import CUSTOM_FIELDS


def execute():
	create_custom_fields({"Journal Entry": CUSTOM_FIELDS["Journal Entry"]}, update=1)
	frappe.clear_cache(doctype="Journal Entry")

	# Fill in the BAS settlement accounts where the company uses the numbered Australian chart of accounts
	for setup in frappe.get_all(
		"AU Simpler BAS Report Setup",
		fields=["name", "company", "ato_payment_clearing_account", "rounding_off_account"],
	):
		defaults = get_default_settlement_accounts(setup.company)
		values = {
			fieldname: account
			for fieldname, account in defaults.items()
			if account and not setup.get(fieldname)
		}
		if values:
			frappe.db.set_value("AU Simpler BAS Report Setup", setup.name, values)
