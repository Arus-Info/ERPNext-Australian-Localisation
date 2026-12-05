"""Australian tax classification on native journal rows, without another ledger."""

from collections import defaultdict
from decimal import Decimal

import frappe
from frappe.utils import getdate

from .disbursements import OUTSIDE_BAS_CODE
from .invoice_sources import InvoiceSources, amount
from .models import Diagnostic, Settlement, Source
from .money import money

ACCOUNTING_ONLY_VOUCHERS = frozenset(
	("Depreciation Entry", "Exchange Rate Revaluation", "Deferred Revenue", "Deferred Expense")
)


class JournalSources:
	def __init__(self, check_rates=False):
		self.profiles = InvoiceSources()
		self.diagnostics = self.profiles.diagnostics
		self.accounts = {}
		self.check_rates = check_rates

	def source(self, doc):
		before = len(self.diagnostics)
		rows = [
			r
			for r in doc.get("accounts", [])
			if amount(r.get("debit")) or amount(r.get("credit")) or r.get("au_tax_code")
		]
		banks = [r for r in rows if self.account(r.account).account_type in ("Bank", "Cash")]
		business = [r for r in rows if r not in banks]
		if any(r.get("reference_type") in ("Sales Invoice", "Purchase Invoice") for r in business):
			self.issue(
				doc,
				"journal_invoice_mix",
				"Use the invoice payment workflow for invoice settlements; do not classify them again as journal sales or purchases.",
			)
			return
		if not banks and any(
			r.get("au_tax_code") != OUTSIDE_BAS_CODE
			and not (not r.get("au_tax_code") and self.account(r.account).root_type == "Equity")
			for r in business
		):
			self.issue(
				doc,
				"journal_attribution_review",
				"This journal has no bank or cash movement. Use an invoice for an unpaid sale or purchase, or review its GST attribution before reporting.",
			)
			return
		components = []
		groups = defaultdict(list)
		for row in business:
			code = row.get("au_tax_code")
			account = self.account(row.account)
			if code == OUTSIDE_BAS_CODE:
				continue
			if not code and account.root_type == "Equity":
				continue
			allocation = self.allocation(code)
			if not allocation:
				self.issue(
					doc,
					"journal_tax_classification",
					f"Row {row.idx}: select the AU tax treatment for {row.account}, including Outside BAS scope when appropriate.",
				)
				continue
			management = "Tax Account" if account.account_type == "Tax" else "Subjected"
			value = amount(row.get("debit")) - amount(row.get("credit"))
			if allocation == "Collected Sales":
				value = -value
			components.extend(
				self.profiles.component_rows(doc, row, code, management, allocation, row.account, value)
			)
			groups[code].append((row, management, value, allocation))
		for code, parts in groups.items():
			self.check_tax(doc, code, parts)
		if len(self.diagnostics) != before or not components:
			return
		cash = sum((amount(r.get("debit")) - amount(r.get("credit")) for r in banks), Decimal(0))
		gross = abs(cash)
		if not gross:
			self.issue(
				doc,
				"journal_net_cash",
				"This journal mixes movements with no net cash payment. Review GST attribution instead of treating it as a paid purchase or sale.",
			)
			return
		if any((amount(r.get("debit")) - amount(r.get("credit"))) * cash > 0 for r in business):
			self.issue(
				doc,
				"journal_partial_settlement",
				"This journal combines cash with other funding, unpaid balances or offsets. Use an invoice and payment for a partial settlement, or review the allocation before reporting GST.",
			)
			return
		when = getdate(doc.posting_date)
		return Source(
			doc.doctype,
			doc.name,
			when,
			gross,
			tuple(components),
			settlements=(Settlement(when, gross, doc.doctype, doc.name, "direct-bank-entry"),),
		)

	def allocation(self, code):
		allocations = {
			allocation
			for management, allocation, configured_code in self.profiles.labels
			if management == "Subjected" and configured_code == code
		}
		return next(iter(allocations)) if len(allocations) == 1 else None

	def check_tax(self, doc, code, parts):
		allocation = parts[0][3]
		base = [part for part in parts if part[1] == "Subjected"]
		taxes = [part for part in parts if part[1] == "Tax Account"]
		tax_label = "1A" if allocation == "Collected Sales" else "1B"
		taxable = tax_label in self.profiles.labels.get(("Tax Account", allocation, code), [])
		if not taxable:
			if taxes:
				self.issue(
					doc,
					"journal_unexpected_gst",
					f"{code} must not post a GST credit or liability. Record non-creditable GST as part of the cost.",
				)
			return
		# At the Australian 10% rate, tiny inclusive purchases may round to zero GST.
		zero_rounded_tax = base and all(money(part[2] / 11) == 0 for part in base)
		if not base or (not taxes and not zero_rounded_tax):
			self.issue(
				doc,
				"journal_missing_gst",
				f"{code} requires both the net amount and a GST posting. Use Calculate GST before submitting.",
			)
			return
		if not self.check_rates:
			return
		account_name = frappe.db.get_value(
			"AU Simpler BAS Report Setup", doc.company, "account_" + tax_label.lower()
		)
		if not account_name or any(part[0].account != account_name for part in taxes):
			self.issue(
				doc, "journal_gst_account", f"Use the company's configured GST account for {tax_label}."
			)
			return
		rate = amount(self.account(account_name).get("tax_rate"))
		if rate <= 0:
			self.issue(
				doc,
				"journal_gst_rate",
				"Set the native tax account's GST rate before calculating journal GST.",
			)
			return
		bounds = [tax_bounds(part[2], rate) for part in base]
		minimum = sum((low for low, _ in bounds), Decimal(0))
		maximum = sum((high for _, high in bounds), Decimal(0))
		actual = sum((part[2] for part in taxes), Decimal(0))
		if not minimum <= actual <= maximum:
			self.issue(
				doc,
				"journal_gst_amount",
				f"GST posted for {code} does not agree with its net amount and the configured rate. Recalculate or use reviewed adjustment evidence.",
			)

	def account(self, name):
		if name not in self.accounts:
			self.accounts[name] = frappe.get_cached_value(
				"Account", name, ["root_type", "account_type", "tax_rate"], as_dict=True
			)
		return self.accounts[name]

	def issue(self, doc, code, message):
		self.diagnostics.append(Diagnostic(code, message, doc.doctype, doc.name))


def tax_bounds(net, rate):
	"""Accept the native rounded result of either inclusive or exclusive entry."""
	exclusive = money(net * rate / 100)
	values = {exclusive}
	for candidate in (exclusive - Decimal("0.01"), exclusive + Decimal("0.01")):
		if money((net + candidate) * rate / (100 + rate)) == candidate:
			values.add(candidate)
	return min(values), max(values)
