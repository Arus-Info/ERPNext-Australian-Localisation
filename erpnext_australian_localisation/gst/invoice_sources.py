"""Read tax components from native invoice rows without changing their ledger."""

from decimal import Decimal

import frappe
from frappe.utils import getdate

from erpnext_australian_localisation.gst.disbursements import OUTSIDE_BAS_CODE, exclusion_error
from erpnext_australian_localisation.gst.models import Component, Diagnostic, Source


class InvoiceSources:
	def __init__(self, company_currency="AUD"):
		self.currency = company_currency
		self.diagnostics = []
		self.labels = {}
		for row in frappe.get_all(
			"AU BAS Label Setup", fields=["tax_management", "tax_allocation", "tax_code", "bas_label"]
		):
			key = (row.tax_management, row.tax_allocation, row.tax_code)
			self.labels.setdefault(key, []).append(row.bas_label)

	def source(self, doc):
		return Source(
			doctype=doc.doctype,
			name=doc.name,
			date=getdate(doc.posting_date),
			gross=invoice_gross(doc, self.currency),
			components=self.components(doc),
			currency=doc.get("party_account_currency") or doc.get("currency") or self.currency,
			conversion_rate=invoice_rate(doc, self.currency),
			return_against=doc.get("return_against") or "",
		)

	def components(self, doc):
		sales = doc.doctype == "Sales Invoice"
		allocation = "Collected Sales" if sales else "Deductible Purchase"
		account_field = "income_account" if sales else "expense_account"
		result = []
		for row in doc.get("items", []):
			code = self.tax_code(doc, row, sales)
			result.extend(
				self.component_rows(
					doc,
					row,
					code,
					"Subjected",
					allocation,
					row.get(account_field),
					amount(row.get("base_net_amount")),
				)
			)
		for row in doc.get("taxes", []):
			code = self.tax_code(doc, row, sales, tax_row=True)
			if code == OUTSIDE_BAS_CODE:
				if error := exclusion_error(row):
					self.diagnostics.append(
						Diagnostic("invalid_outside_bas_charge", error, doc.doctype, doc.name)
					)
				continue
			account = row.get("account_head")
			kind = frappe.get_cached_value("Account", account, "account_type")
			management = "Tax Account" if kind == "Tax" else "Subjected"
			value = row.get("base_tax_amount_after_discount_amount")
			if value is None:
				value = row.get("base_tax_amount")
			value = amount(value)
			if row.get("add_deduct_tax") == "Deduct":
				value = -value
			if management == "Tax Account":
				result.extend(self.split_tax(doc, row, allocation, sales, value))
			else:
				result.extend(self.component_rows(doc, row, code, management, allocation, account, value))
		return tuple(result)

	def split_tax(self, doc, row, allocation, sales, value):
		items = {item.name: item for item in doc.get("items", [])}
		codes = {name: self.tax_code(doc, item, sales) for name, item in items.items()}
		details = [part for part in (doc.get("item_wise_tax_details") or []) if part.tax_row == row.name]
		if not details:
			if not value:
				return []
			if len(set(codes.values())) > 1:
				self.diagnostics.append(
					Diagnostic(
						"missing_item_tax_split",
						"Mixed tax classifications require native item-wise tax amounts or reviewed evidence.",
						doc.doctype,
						doc.name,
					)
				)
				return []
			code = next(iter(codes.values()), None) or self.tax_code(doc, row, sales, tax_row=True)
			return self.tax_components(doc, row, code, allocation, value)
		if abs(sum((amount(part.amount) for part in details), Decimal(0)) - value) > Decimal("0.01"):
			self.diagnostics.append(
				Diagnostic(
					"item_tax_total_mismatch",
					"Native item-wise tax amounts do not match the invoice's AUD tax total.",
					doc.doctype,
					doc.name,
				)
			)
			return []
		result = []
		for part in details:
			parts = self.tax_components(doc, row, codes.get(part.item_row), allocation, amount(part.amount))
			result.extend(
				Component(p.label, p.amount, p.account, p.tax_code, f"{p.key}:{part.item_row}") for p in parts
			)
		return result

	def tax_components(self, doc, row, code, allocation, value):
		# Private and input-taxed purchase GST forms part of the cost, not a 1B credit.
		management = "Subjected" if code in ("AUPPVTUSE", "AUPINPTAX") else "Tax Account"
		return self.component_rows(doc, row, code, management, allocation, row.account_head, value)

	def component_rows(self, doc, row, code, management, allocation, account, value):
		if not value:
			return []
		labels = self.labels.get((management, allocation, code), [])
		if not labels:
			self.diagnostics.append(
				Diagnostic(
					"missing_tax_classification",
					f"Row {row.get('idx') or row.get('name')} has no complete Australian tax classification.",
					doc.doctype,
					doc.name,
				)
			)
			return []
		return [Component(label, value, account or "", code or "", f"{row.name}:{label}") for label in labels]

	def tax_code(self, doc, row, sales, tax_row=False):
		if row.get("au_tax_code"):
			return row.au_tax_code
		if not tax_row:
			if row.get("input_taxed"):
				return "AUSINPTAX" if sales else "AUPINPTAX"
			if row.get("private_use"):
				return "AUPPVTUSE"
		template_type = "Sales Taxes and Charges Template" if sales else "Purchase Taxes and Charges Template"
		template = (
			frappe.get_cached_value(template_type, doc.get("taxes_and_charges"), "title")
			if doc.get("taxes_and_charges")
			else ""
		)
		item_template = ""
		if not tax_row and row.get("item_tax_template"):
			item_template = frappe.get_cached_value("Item Tax Template", row.item_tax_template, "title")
		return frappe.db.get_value(
			"AU Tax Determination",
			{
				"bp_tax_template": template,
				"item_tax_template": item_template,
			},
			"tax_code",
		)


def invoice_gross(doc, company_currency="AUD"):
	"""ERPNext allocations are denominated in the invoice's party account currency."""
	if doc.get("party_account_currency") == company_currency:
		return amount(doc.get("base_rounded_total") or doc.get("base_grand_total"))
	return amount(doc.get("rounded_total") or doc.get("grand_total"))


def invoice_rate(doc, company_currency="AUD"):
	if doc.get("party_account_currency") == company_currency:
		return Decimal(1)
	return amount(doc.get("conversion_rate")) or Decimal(1)


def amount(value):
	return Decimal(str(value or 0))
