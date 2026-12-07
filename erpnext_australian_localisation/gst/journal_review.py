"""An explicit accountant review route for exceptional native journals."""

import frappe
from frappe import _

from erpnext_australian_localisation.gst.journal_sources import JournalSources
from erpnext_australian_localisation.overrides.company import require_enabled


@frappe.whitelist(methods=["POST"])
def submit_for_gst_review(name, reason, modified):
	frappe.only_for("Accounts Manager")
	journal = frappe.get_doc("Journal Entry", name, for_update=True)
	journal.check_permission("write")
	journal.check_permission("submit")
	if frappe.utils.get_datetime(journal.modified) != frappe.utils.get_datetime(modified):
		frappe.throw(
			_("The draft has changed. Reload and review it before submitting."), frappe.TimestampMismatchError
		)
	require_enabled(journal.company)
	if journal.docstatus != 0 or journal.is_opening == "Yes":
		frappe.throw(_("Select a saved, non-opening draft journal."))
	reason = frappe.utils.strip_html(str(reason or "")).strip()
	if not reason:
		frappe.throw(_("Explain why this journal needs GST review."))
	reader = JournalSources()
	reader.source(journal)
	if not reader.diagnostics:
		frappe.throw(
			_(
				"This journal has no unresolved reporting classification. Use normal Submit and correct any GST amount or account errors."
			)
		)
	previous = frappe.flags.au_gst_review_journal
	try:
		# A request-local flag cannot be supplied through document JSON.
		frappe.flags.au_gst_review_journal = journal.name
		journal.submit()
		journal.add_comment(
			"Comment",
			_("Posted for GST review. BAS remains subject to classification checks. Reason: {0}").format(
				frappe.utils.escape_html(reason)
			),
		)
	finally:
		frappe.flags.au_gst_review_journal = previous
	return journal.name
