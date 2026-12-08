import frappe
from frappe.utils.password import set_encrypted_password


def execute():
	"""abn_lookup_guid is now a Password field: encrypt the GUID that was saved as plain text."""
	doctype = "AU Localisation Settings"
	guid = frappe.db.get_single_value(doctype, "abn_lookup_guid")

	# nothing saved, or already encrypted (a Password field stores only asterisks)
	if not guid or set(guid) == {"*"}:
		return

	set_encrypted_password(doctype, doctype, guid, "abn_lookup_guid")
	frappe.db.set_single_value(doctype, "abn_lookup_guid", "*" * len(guid))
	frappe.clear_document_cache(doctype, doctype)
	frappe.cache.delete_keys("bootinfo")
	