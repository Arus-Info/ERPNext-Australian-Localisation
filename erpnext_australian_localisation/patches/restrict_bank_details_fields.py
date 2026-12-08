import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from erpnext_australian_localisation.setup.create_properties import create_bank_details_permissions
from erpnext_australian_localisation.setup.custom_fields import (
	CUSTOM_FIELDS_FOR_BANK_FILE,
	EMPLOYEE_BANK_DETAILS,
)


def execute():
	create_custom_fields(CUSTOM_FIELDS_FOR_BANK_FILE, update=1)
	create_bank_details_permissions("Supplier")

	if "hrms" in frappe.get_installed_apps():
		create_custom_fields(EMPLOYEE_BANK_DETAILS, update=1)
		create_bank_details_permissions("Employee")
