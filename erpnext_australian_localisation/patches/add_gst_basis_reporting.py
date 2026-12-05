"""Add reporting labels without guessing elections or rewriting BAS history."""

import frappe


def execute():
	for label, description in (
		("7A", "Deferred GST on imports"),
		("G7", "Adjustments to sales"),
		("G18", "Adjustments to purchases"),
	):
		if not frappe.db.exists("AU BAS Label", label):
			frappe.get_doc(
				{
					"doctype": "AU BAS Label",
					"bas_label": label,
					"bas_label_description": description,
				}
			).insert(ignore_permissions=True)
