import json

import frappe

from erpnext_australian_localisation.setup.create_properties import create_properties_for_abn_guid
from erpnext_australian_localisation.setup.delete_properties import delete_custom_field

ABN_FIELDS = [
	"section_break_abn",
	"column_break_abn",
	"is_verify_abn",
	"entity_name",
	"abn_status",
	"abn_effective_from",
	"address_postcode",
	"address_state",
	"business_name",
]


def execute():
	# Drop the old ABN section and column breaks.
	delete_custom_field(
		{("Supplier", "Customer"): [{"fieldname": "section_break_abn"}, {"fieldname": "column_break_abn"}]}
	)

	# Take only the ABN fields out of the field_order property setters, so insert_after places them
	# under Tax ID. The rest of the order is kept, so user changes from Customize Form stay.
	for ps in frappe.get_all(
		"Property Setter",
		filters={"doc_type": ("in", ["Supplier", "Customer"]), "property": "field_order"},
		fields=["name", "value"],
	):
		field_order = [field for field in json.loads(ps.value) if field not in ABN_FIELDS]
		frappe.db.set_value("Property Setter", ps.name, "value", json.dumps(field_order))

	create_properties_for_abn_guid()

	for doctype in ("Supplier", "Customer"):
		frappe.clear_cache(doctype=doctype)
