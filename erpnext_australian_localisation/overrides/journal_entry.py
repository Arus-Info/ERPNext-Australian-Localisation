import frappe
from frappe import _


def validate(doc, event):
	# Tell the user, on saving a draft, that a BAS Settlement entry is left out of BAS reports.
	# The settlement entry created by an AU BAS Report needs no such message.
	if doc.get("bas_settlement") and doc.docstatus == 0 and not doc.flags.from_bas_report:
		frappe.msgprint(
			_(
				"BAS Settlement is ticked: the GL Entries of this Journal Entry will not be included in the GST (BAS) reports."
			),
			title=_("Excluded from BAS"),
			indicator="orange",
		)
