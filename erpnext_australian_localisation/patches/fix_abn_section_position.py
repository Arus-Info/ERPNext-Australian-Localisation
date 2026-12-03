import frappe

from erpnext_australian_localisation.setup.create_properties import create_properties_for_abn_guid
from erpnext_australian_localisation.setup.delete_properties import delete_custom_field


def execute():
	# The ABN fields now sit under Tax ID, so drop the old ABN section and column breaks.
	delete_custom_field(
		{("Supplier", "Customer"): [{"fieldname": "section_break_abn"}, {"fieldname": "column_break_abn"}]}
	)


	frappe.db.delete(
		"Property Setter",
		{"doc_type": ("in", ["Supplier", "Customer"]), "property": "field_order"},
	)

	create_properties_for_abn_guid()

	for doctype in ("Supplier", "Customer"):
		frappe.clear_cache(doctype=doctype)
