import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from erpnext_australian_localisation.setup.custom_fields import (
	ABN_GUID_FIELDS,
	BAI2_FIELDS,
	CUSTOM_FIELDS,
	CUSTOM_FIELDS_FOR_BANK_FILE,
	EMPLOYEE_BANK_DETAILS,
	HRMS_CUSTOM_FIELDS,
)
from erpnext_australian_localisation.setup.property_setters import PROPERTIES


def create_property_setter(properties):
	for property_setter in properties:
		frappe.make_property_setter(
			property_setter,
			validate_fields_for_doctype=False,
			is_system_generated=property_setter.get("is_system_generated", True),
		)


def initial_setup():
	create_custom_fields(CUSTOM_FIELDS, update=1)
	create_properties_for_bank_file()
	create_property_setter(PROPERTIES)
	create_properties_for_bai2_file()
	create_properties_for_abn_guid()
	installed_apps = frappe.get_installed_apps()
	if "hrms" in installed_apps:
		create_hrms_custom_fields()


def create_hrms_custom_fields():
	create_custom_fields(HRMS_CUSTOM_FIELDS, update=1)
	create_custom_fields(EMPLOYEE_BANK_DETAILS, update=1)
	create_bank_details_permissions("Employee")


def create_properties_for_bank_file():
	create_custom_fields(CUSTOM_FIELDS_FOR_BANK_FILE, update=1)
	create_bank_details_permissions("Supplier")


# roles that may read and write BSB and account numbers (permlevel 1 fields)
BANK_DETAILS_ROLES = {
	"Supplier": ["Accounts Manager", "Accounts User", "Purchase Master Manager"],
	"Employee": ["Accounts Manager", "Accounts User", "HR Manager"],
}


def create_bank_details_permissions(doctype):
	"""
	Give the roles that run payment batches access to the bank detail fields (permlevel 1).
	add_permission first copies the doctype's standard permissions into Custom DocPerm,
	so existing level 0 access is kept.
	"""
	from frappe.permissions import add_permission, update_permission_property

	for role in BANK_DETAILS_ROLES[doctype]:
		if not frappe.db.exists("Role", role):
			continue
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 1}):
			add_permission(doctype, role, permlevel=1)
		update_permission_property(doctype, role, 1, "write", 1)


def create_properties_for_bai2_file():
	create_custom_fields(BAI2_FIELDS, update=1)


def create_properties_for_abn_guid():
	create_custom_fields(ABN_GUID_FIELDS, update=1)
