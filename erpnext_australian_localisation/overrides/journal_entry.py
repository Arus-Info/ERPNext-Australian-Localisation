"""Apply account defaults and validate native bank journals before posting."""

import frappe
from frappe import _

from erpnext_australian_localisation.gst.journal_sources import JournalSources
from erpnext_australian_localisation.gst.payment_sources import PaymentSources
from erpnext_australian_localisation.overrides.company import is_enabled


def validate(doc, event=None):
	if doc.docstatus != 0 or not is_enabled(doc.company) or doc.get("is_opening") == "Yes":
		return
	if not any(row.account and PaymentSources.cash_account(row.account) for row in doc.get("accounts", [])):
		return
	for row in doc.get("accounts", []):
		if not row.account or row.get("au_tax_code") or row.get("reference_type"):
			continue
		account = frappe.get_cached_value(
			"Account", row.account, ["account_type", "au_tax_code"], as_dict=True
		)
		if account.account_type not in ("Bank", "Cash", "Tax"):
			row.au_tax_code = account.au_tax_code


def before_submit(doc, event=None):
	if not is_enabled(doc.company) or doc.get("is_opening") == "Yes":
		return
	if frappe.flags.au_gst_review_journal == doc.name and "Accounts Manager" in frappe.get_roles():
		return
	rows = doc.get("accounts", [])
	if not any(PaymentSources.cash_account(r.account) for r in rows):
		return
	if all(PaymentSources.cash_account(r.account) for r in rows):
		return
	if any(r.get("reference_type") in ("Sales Invoice", "Purchase Invoice") for r in rows):
		return
	if not any(r.get("au_tax_code") or PaymentSources.tax_relevant_account(r.account) for r in rows):
		return
	reader = JournalSources(check_rates=True)
	reader.source(doc)
	if reader.diagnostics:
		frappe.throw(
			"<br>".join(frappe.utils.escape_html(issue.message) for issue in reader.diagnostics)
			+ "<br><br>"
			+ _(
				"You can save this as a draft. An Accounts Manager can use Submit for GST review for an exceptional posting."
			),
			title=_("Review GST before submitting"),
		)
