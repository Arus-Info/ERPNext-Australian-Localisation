from erpnext_australian_localisation.setup.create_properties import create_properties_for_abn_guid
from erpnext_australian_localisation.setup.delete_properties import delete_custom_field


def execute():
	# The ABN fields now sit under Tax ID, so drop the old ABN section and column breaks.
	delete_custom_field(
		{("Supplier", "Customer"): [{"fieldname": "section_break_abn"}, {"fieldname": "column_break_abn"}]}
	)

	# Saving the updated ABN_PROPERTIES replaces the existing field_order property setter.
	create_properties_for_abn_guid()
