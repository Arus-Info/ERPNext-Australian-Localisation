"""Post unreported opening GST through native invoices, never through evidence."""

from decimal import Decimal

import frappe
from frappe import _

from .money import decimal


def add_opening_taxes(invoice, review):
	"""Split the gross opening balance without recording current-year income/cost."""
	label = "1A" if invoice.doctype == "Sales Invoice" else "1B"
	lines = [row for row in review.get("lines", []) if row.get("bas_label") == label]
	total = Decimal(0)
	for row in lines:
		value = decimal(row.get("amount") or 0)
		if not value.is_finite():
			frappe.throw(_("Opening GST amounts must be finite numbers."))
		if not value:
			continue
		if decimal(row.get("previously_attributed_amount") or 0):
			frappe.throw(
				_(
					"Previously reported opening GST needs the native opening invoice and a reconciled opening trial balance. This combined import posts unreported GST only."
				)
			)
		account = row.get("account")
		validate_tax_account(account, invoice.company)
		if frappe.db.exists(
			"GL Entry",
			{
				"company": invoice.company,
				"account": account,
				"is_cancelled": 0,
				"is_opening": "Yes",
				"voucher_type": "Journal Entry",
			},
		):
			from .ledger_review import opening_review

			openings, issues = opening_review(invoice.company, invoice.posting_date)
			matched = next((r for r in openings if r["account"] == account), None)
			if not matched or abs(matched["difference"]) > Decimal("0.01"):
				frappe.throw(
					_(
						"Opening GST journals already exist for {0}. Reconcile them before importing more GST; use the native opening importer if this tax is already included."
					).format(account)
				)
		invoice.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": account,
				"description": _("Unreported opening GST"),
				"tax_amount": float(value),
				"cost_center": invoice.cost_center,
				"category": "Total",
				"add_deduct_tax": "Add",
			},
		)
		total += value
	item = invoice.items[0]
	gross = decimal(item.rate) * decimal(item.qty)
	if total < 0 or total > gross:
		frappe.throw(_("Opening GST must be between zero and the imported outstanding amount."))
	item.rate = float((gross - total) / decimal(item.qty))
	return gross


def validate_tax_account(name, company):
	if not name:
		frappe.throw(_("Choose a GST ledger account on every non-zero 1A or 1B opening line."))
	account = frappe.get_doc("Account", name)
	account.check_permission("read")
	if (
		account.company != company
		or account.is_group
		or account.disabled
		or account.account_type != "Tax"
		or account.report_type != "Balance Sheet"
		or (account.account_currency or frappe.get_cached_value("Company", company, "default_currency"))
		!= "AUD"
	):
		frappe.throw(_("Opening GST requires an enabled AUD balance-sheet Tax account in this company."))


def verify_opening_posting(invoice, gross):
	if abs(decimal(invoice.base_grand_total) - gross) > Decimal("0.01"):
		frappe.throw(_("GST changed the imported invoice balance. No invoices were imported."))
	for row in invoice.taxes:
		value = frappe.db.sql(
			"""
			select coalesce(sum(credit-debit), 0) from `tabGL Entry`
			where company=%s and voucher_type=%s and voucher_no=%s
			and account=%s and is_cancelled=0
		""",
			(invoice.company, invoice.doctype, invoice.name, row.account_head),
		)[0][0]
		expected = sum(
			decimal(r.base_tax_amount_after_discount_amount)
			for r in invoice.taxes
			if r.account_head == row.account_head
		)
		if invoice.doctype == "Purchase Invoice":
			expected = -expected
		if abs(decimal(value) - expected) > Decimal("0.01"):
			frappe.throw(_("The opening GST ledger does not match the invoice. No invoices were imported."))
