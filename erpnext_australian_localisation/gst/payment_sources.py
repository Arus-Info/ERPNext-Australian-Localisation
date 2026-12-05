"""Read actual settlements; a receivable allocation alone does not prove payment."""

from collections import defaultdict
from decimal import Decimal

import frappe
from frappe.utils import getdate

from erpnext_australian_localisation.gst.invoice_sources import amount
from erpnext_australian_localisation.gst.models import Diagnostic, Settlement


class PaymentSources:
	def __init__(self, company, end_date, invoice_loader, classifications):
		self.company = company
		self.end_date = getdate(end_date)
		self.invoice_loader = invoice_loader
		self.classifications = classifications
		self.settlements = defaultdict(list)
		self.diagnostics = []
		self.documents = {}
		self.linked_payments = set()
		self.reviewed_consideration = set()
		self.direct_sources = {}
		self.journal_sources = None

	def load(self):
		for doctype, handler in (("Payment Entry", self.payment), ("Journal Entry", self.journal)):
			for row in frappe.get_all(
				doctype,
				filters={
					"company": self.company,
					"docstatus": 1,
					"posting_date": ["<=", self.end_date],
				},
				fields=["name"],
				limit_page_length=0,
			):
				doc = frappe.get_doc(doctype, row.name)
				self.documents[(doctype, doc.name)] = doc
				handler(doc)

	def payment(self, doc):
		if doc.payment_type == "Internal Transfer":
			return
		bank = doc.paid_to if doc.payment_type == "Receive" else doc.paid_from
		if not self.cash_account(bank):
			self.issue(doc, "noncash_payment_account", "Payment does not identify a bank or cash account.")
			return
		allocations = self.reviewed_payment_allocations(doc)
		unresolved = bool(amount(doc.get("unallocated_amount")))
		for row in doc.get("references", []):
			if not amount(row.allocated_amount):
				continue
			invoice = self.invoice_loader(row.reference_doctype, row.reference_name)
			if invoice is None:
				unresolved = True
				continue
			self.linked_payments.add((doc.doctype, doc.name))
			value = allocations.get(row.name, amount(row.allocated_amount))
			self.add(invoice, doc, value, row.name)
		if unresolved and (doc.doctype, doc.name) not in self.classifications:
			self.issue(
				doc,
				"unclassified_advance",
				"An unallocated payment or advance needs reviewed GST classification; it is not assumed tax-free.",
			)
		if doc.get("taxes") and (doc.doctype, doc.name) not in self.classifications:
			self.issue(
				doc, "advance_tax_review", "Advance tax rows need reviewed Australian BAS classification."
			)

	def reviewed_payment_allocations(self, doc):
		if not any(
			amount(row.get("amount")) and not row.get("is_exchange_gain_loss")
			for row in doc.get("deductions", [])
		):
			return {}
		key = (doc.doctype, doc.name)
		evidence = self.classifications.get(key)
		if not evidence or amount(evidence.get("source_gross_amount")) <= 0:
			self.issue(
				doc,
				"payment_deductions",
				"Submit source classification with reviewed gross consideration to separate write-offs or withheld fees from payment allocations.",
			)
			return {}
		refs = [row for row in doc.get("references", []) if amount(row.allocated_amount)]
		if (
			amount(doc.get("unallocated_amount"))
			or not refs
			or any(
				amount(row.allocated_amount) <= 0
				or row.reference_doctype not in ("Sales Invoice", "Purchase Invoice")
				for row in refs
			)
		):
			self.issue(
				doc,
				"deduction_allocation_review",
				"Reviewed proportional consideration requires positive invoice allocations with no unallocated balance or mixed credits.",
			)
			return {}
		rate = amount(
			doc.get("source_exchange_rate" if doc.payment_type == "Receive" else "target_exchange_rate")
		)
		if rate <= 0:
			self.issue(
				doc,
				"deduction_exchange_rate",
				"The payment's party exchange rate is required to allocate reviewed AUD consideration.",
			)
			return {}
		consideration = amount(evidence.source_gross_amount) / rate
		total = sum((amount(row.allocated_amount) for row in refs), Decimal(0))
		if consideration > total:
			self.issue(
				doc,
				"deduction_consideration_exceeds_allocation",
				"Reviewed consideration exceeds the native invoice allocations.",
			)
			return {}
		result = {}
		remaining = consideration
		for index, row in enumerate(refs):
			value = (
				remaining if index == len(refs) - 1 else consideration * amount(row.allocated_amount) / total
			)
			result[row.name] = value
			remaining -= value
		self.reviewed_consideration.add(key)
		return result

	def journal(self, doc):
		if doc.get("is_opening") == "Yes":
			return
		from .journal_sources import ACCOUNTING_ONLY_VOUCHERS

		bank_rows = [
			row
			for row in doc.get("accounts", [])
			if self.cash_account(row.account) and (amount(row.get("debit")) or amount(row.get("credit")))
		]
		if not bank_rows and doc.get("voucher_type") in ACCOUNTING_ONLY_VOUCHERS:
			return
		key = (doc.doctype, doc.name)
		if key not in self.classifications and any(row.get("au_tax_code") for row in doc.get("accounts", [])):
			from .journal_sources import JournalSources

			if self.journal_sources is None:
				self.journal_sources = JournalSources()
			before = len(self.journal_sources.diagnostics)
			if source := self.journal_sources.source(doc):
				self.direct_sources[key] = source
			self.diagnostics.extend(self.journal_sources.diagnostics[before:])
			return
		if not bank_rows:
			# Native credit-note allocation journals contain no cash movement.
			if self.noncash_allocations(doc):
				return
			if (doc.doctype, doc.name) not in self.classifications and any(
				self.tax_relevant_account(row.account) for row in doc.get("accounts", [])
			):
				self.issue(
					doc,
					"journal_tax_classification",
					"This journal has no bank or cash movement. Review its GST attribution; posting an accounting adjustment does not itself establish a GST event.",
				)
			return
		other_rows = [row for row in doc.accounts if row not in bank_rows]
		allocations = []
		for row in other_rows:
			if not amount(row.get("debit")) and not amount(row.get("credit")):
				continue
			invoice = self.invoice_loader(row.get("reference_type"), row.get("reference_name"))
			if invoice is None:
				if (doc.doctype, doc.name) not in self.classifications and self.tax_relevant_account(
					row.account
				):
					self.issue(
						doc,
						"journal_tax_classification",
						"A journal with direct sales, purchases or tax needs reviewed BAS classification.",
					)
				allocations.append(None)
				continue
			value = amount(row.get("credit_in_account_currency")) - amount(
				row.get("debit_in_account_currency")
			)
			if invoice.doctype == "Purchase Invoice":
				value = -value
			allocations.append((invoice, value, row.name))
		if any(value is None for value in allocations) and any(value is not None for value in allocations):
			self.issue(
				doc,
				"mixed_journal_allocation",
				"A journal mixes invoice settlements with other amounts; review its cash allocation.",
			)
			return
		for allocation in allocations:
			if allocation:
				invoice, value, reference = allocation
				self.add(invoice, doc, value, reference)
				self.linked_payments.add((doc.doctype, doc.name))

	def noncash_allocations(self, doc):
		rows = []
		for row in doc.get("accounts", []):
			invoice = self.invoice_loader(row.get("reference_type"), row.get("reference_name"))
			if invoice:
				rows.append((row, invoice))
		if len(rows) < 2:
			return
		invoice_rows = {id(row) for row, _ in rows}
		allocation_only = all(
			id(row) in invoice_rows or not (amount(row.get("debit")) or amount(row.get("credit")))
			for row in doc.get("accounts", [])
		)
		invoices = {(invoice.doctype, invoice.name): invoice for _, invoice in rows}
		originals = {key for key, invoice in invoices.items() if not invoice.get("is_return")}
		returns = [invoice for invoice in invoices.values() if invoice.get("is_return")]
		if (
			len(originals) == 1
			and returns
			and all((invoice.doctype, invoice.get("return_against")) in originals for invoice in returns)
		):
			return allocation_only
		key = (doc.doctype, doc.name)
		if key not in self.classifications:
			self.issue(
				doc,
				"noncash_offset_review",
				"Cross-invoice credits or contra allocations need reviewed consideration and GST attribution.",
			)
			return allocation_only
		for row, invoice in rows:
			value = amount(row.get("credit_in_account_currency")) - amount(
				row.get("debit_in_account_currency")
			)
			if invoice.doctype == "Purchase Invoice":
				value = -value
			self.add(invoice, doc, value, row.name, self.classifications[key].effective_date)
		self.linked_payments.add(key)
		return allocation_only

	def embedded(self, doc):
		if getdate(doc.posting_date) > self.end_date:
			return
		if doc.doctype == "Sales Invoice" and doc.get("is_pos"):
			value = sum(amount(row.get("base_amount")) for row in doc.get("payments", []))
			value -= amount(doc.get("base_change_amount"))
		elif doc.doctype == "Purchase Invoice" and doc.get("is_paid"):
			value = amount(doc.get("base_paid_amount"))
		else:
			return
		if doc.get("party_account_currency") != "AUD":
			value /= amount(doc.get("conversion_rate")) or 1
		if value:
			self.add(doc, doc, value, "embedded-payment")

	def add(self, invoice, payment, value, reference, attribution_date=None):
		if invoice.get("is_return"):
			value = -abs(value)
		self.settlements[(invoice.doctype, invoice.name)].append(
			Settlement(
				getdate(attribution_date or payment.posting_date),
				value,
				payment.doctype,
				payment.name,
				reference,
			)
		)

	def issue(self, doc, code, message):
		self.diagnostics.append(Diagnostic(code, message, doc.doctype, doc.name))

	@staticmethod
	def cash_account(account):
		return frappe.get_cached_value("Account", account, "account_type") in ("Bank", "Cash")

	@staticmethod
	def tax_relevant_account(account):
		values = frappe.get_cached_value("Account", account, ["root_type", "account_type"], as_dict=True)
		return (
			values.root_type in ("Income", "Expense")
			or values.account_type == "Tax"
			or (values.root_type in ("Asset", "Liability") and values.account_type not in ("Bank", "Cash"))
		)
