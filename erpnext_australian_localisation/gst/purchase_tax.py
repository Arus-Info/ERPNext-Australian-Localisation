"""Keep supplier GST intact while costing non-creditable expense purchases."""

import frappe
from erpnext.accounts.utils import get_account_currency
from frappe import _
from frappe.utils import flt


class NonCreditablePurchaseTax:
	def __init__(self, invoice):
		self.invoice = invoice

	def apply(self, gl_entries):
		self.validate_return()
		items = {
			item.name: item
			for item in self.invoice.items
			if item.get("private_use")
			or item.get("input_taxed")
			or item.get("au_tax_code") in ("AUPPVTUSE", "AUPINPTAX")
		}
		if not items:
			return
		if self.invoice.currency != self.invoice.company_currency:
			frappe.throw(
				_(
					"Non-creditable GST on a foreign-currency purchase needs a reviewed currency allocation before submission."
				)
			)
		if self.invoice.docstatus == 1 and self.invoice.get("_action") != "submit":
			frappe.throw(
				_(
					"Reposting a non-creditable GST purchase requires a reviewed ledger correction. Existing postings have not been replaced."
				)
			)
		gst_account = frappe.db.get_value("AU Simpler BAS Report Setup", self.invoice.company, "account_1b")
		for tax in self.invoice.taxes:
			details = [p for p in self.invoice.item_wise_tax_details if p.tax_row == tax.name]
			if not tax.base_tax_amount_after_discount_amount and not any(p.amount for p in details):
				continue
			if frappe.get_cached_value("Account", tax.account_head, "account_type") != "Tax":
				continue
			if tax.account_head != gst_account or tax.category != "Total":
				frappe.throw(
					_(
						"Review non-creditable purchase tax using the configured input GST account and Total category."
					)
				)
			signed_total = tax.base_tax_amount_after_discount_amount * (
				-1 if tax.add_deduct_tax == "Deduct" else 1
			)
			if not details or abs(sum(p.amount for p in details) - signed_total) > 0.01:
				frappe.throw(_("Non-creditable GST requires complete native item-wise tax amounts."))
			for part in details:
				if part.item_row in items and part.amount:
					item = items[part.item_row]
					self.validate_cost_item(item)
					gl_entries.append(self.entry(item, item.expense_account, "debit", part.amount))
					gl_entries.append(self.entry(tax, tax.account_head, "credit", part.amount))

	def validate_return(self):
		if not self.invoice.get("return_against"):
			return
		original = frappe.get_doc("Purchase Invoice", self.invoice.return_against)
		if not any(self.treatment(row) for row in [*original.items, *self.invoice.items]):
			return
		original_items = {row.name: row for row in original.items}
		for row in self.invoice.items:
			previous = original_items.get(row.get("purchase_invoice_item"))
			if previous is None or self.treatment(row) != self.treatment(previous):
				frappe.throw(
					_(
						"A return must preserve the original item's GST eligibility. Review a changed treatment as a separate adjustment."
					)
				)
		items = {
			r.name
			for r in original.items
			if r.get("private_use")
			or r.get("input_taxed")
			or r.get("au_tax_code") in ("AUPPVTUSE", "AUPINPTAX")
		}
		expected_by_account = {}
		for tax in original.taxes:
			if frappe.get_cached_value("Account", tax.account_head, "account_type") != "Tax":
				continue
			parts = [
				p for p in original.item_wise_tax_details if p.tax_row == tax.name and p.item_row in items
			]
			value = tax.base_tax_amount_after_discount_amount * (
				-1 if tax.add_deduct_tax == "Deduct" else 1
			) - sum(p.amount for p in parts)
			expected_by_account[tax.account_head] = expected_by_account.get(tax.account_head, 0) + value
		for account, expected in expected_by_account.items():
			postings = frappe.get_all(
				"GL Entry",
				filters={
					"voucher_type": original.doctype,
					"voucher_no": original.name,
					"account": account,
					"is_cancelled": 0,
				},
				fields=["debit", "credit"],
			)
			actual = sum(row.debit - row.credit for row in postings)
			if abs(flt(actual - expected, 2)) > 0.01:
				frappe.throw(
					_(
						"The original invoice's non-creditable GST ledger needs review before this return can reverse it."
					)
				)

	@staticmethod
	def treatment(row):
		if row.get("input_taxed"):
			return "AUPINPTAX"
		if row.get("private_use"):
			return "AUPPVTUSE"
		if row.get("au_tax_code") in ("AUPPVTUSE", "AUPINPTAX"):
			return row.au_tax_code

	def validate_cost_item(self, item):
		if (
			item.get("is_fixed_asset")
			or item.get("enable_deferred_expense")
			or item.get("purchase_receipt")
			or frappe.get_cached_value("Item", item.item_code, "is_stock_item")
		):
			frappe.throw(
				_(
					"Row {0}: non-creditable GST on stock, assets, deferred expenses or receipt-linked purchases needs a reviewed valuation treatment before submission."
				).format(item.idx)
			)
		account_type = frappe.get_cached_value("Account", item.expense_account, "account_type")
		if account_type in ("Tax", "Bank", "Cash", "Receivable", "Payable"):
			frappe.throw(
				_(
					"Row {0}: select the expense or owner-drawings account for the non-creditable cost."
				).format(item.idx)
			)

	def entry(self, row, account, side, base_amount):
		doc = self.invoice
		currency = get_account_currency(account)
		if currency != doc.company_currency:
			frappe.throw(_("Non-creditable GST cost accounts must use the company currency."))
		return doc.get_gl_dict(
			{
				"account": account,
				"against": doc.supplier,
				side: base_amount,
				side + "_in_account_currency": base_amount,
				side + "_in_transaction_currency": base_amount,
				"cost_center": row.cost_center,
				"project": row.get("project") or doc.get("project"),
			},
			currency,
			item=row,
		)
