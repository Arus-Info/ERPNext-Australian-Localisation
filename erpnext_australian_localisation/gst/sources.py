"""Read native accounting documents and reviewed evidence for a BAS calculation."""

from dataclasses import dataclass, replace
from decimal import Decimal

import frappe
from frappe.utils import getdate

from erpnext_australian_localisation.gst.invoice_sources import (
	InvoiceSources,
	amount,
	invoice_gross,
	invoice_rate,
)
from erpnext_australian_localisation.gst.models import Component, Diagnostic, Evidence, Source
from erpnext_australian_localisation.gst.payment_sources import PaymentSources


@dataclass(frozen=True)
class SourceBundle:
	sources: tuple[Source, ...]
	evidence: tuple[Evidence, ...]
	diagnostics: tuple[Diagnostic, ...]


def load_sources(company, end_date, basis_periods=(), start_date=None):
	return NativeSources(company, end_date, basis_periods, start_date).load()


class NativeSources:
	def __init__(self, company, end_date, basis_periods=(), start_date=None):
		self.company = company
		self.end_date = getdate(end_date)
		self.start_date = getdate(start_date) if start_date else None
		self.currency = frappe.get_cached_value("Company", company, "default_currency")
		self.basis_periods = tuple(basis_periods)
		self.invoices = {}
		self.sources = {}
		self.diagnostics = []
		self.unavailable_evidence = {}
		self.reviewed = self.load_evidence()
		self.openings = self.evidence_map("Opening tax position")
		self.classifications = self.evidence_map(event_kind="Source classification")
		self.profiles = InvoiceSources(self.currency)
		self.payments = PaymentSources(company, end_date, self.invoice, self.classifications)

	def load(self):
		if self.currency != "AUD":
			self.diagnostics.append(
				Diagnostic(
					"company_currency",
					"Australian BAS reporting requires amounts converted to AUD.",
					"Company",
					self.company,
				)
			)
		for doctype in ("Sales Invoice", "Purchase Invoice"):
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
				self.invoice(doctype, row.name)
		self.payments.load()
		for doc in self.invoices.values():
			self.payments.embedded(doc)
		for key, source in self.sources.items():
			self.sources[key] = replace(source, settlements=tuple(self.payments.settlements[key]))
		self.sources.update(self.payments.direct_sources)
		self.diagnostics.extend(self.profiles.diagnostics)
		self.diagnostics.extend(self.payments.diagnostics)
		evidence = self.events()
		self.scope_history()
		return SourceBundle(tuple(self.sources.values()), tuple(evidence), tuple(self.diagnostics))

	def invoice(self, doctype, name):
		if doctype not in ("Sales Invoice", "Purchase Invoice") or not name:
			return None
		key = (doctype, name)
		if key in self.invoices:
			return self.invoices[key]
		if not frappe.db.exists(doctype, {"name": name, "company": self.company, "docstatus": 1}):
			self.diagnostics.append(
				Diagnostic(
					"invalid_invoice_reference",
					"Payment references an unavailable submitted invoice in this company.",
					doctype,
					name,
				)
			)
			return None
		doc = frappe.get_doc(doctype, name)
		self.invoices[key] = doc
		if doc.get("is_opening") == "Yes":
			self.opening(doc)
		else:
			self.sources[key] = self.profiles.source(doc)
		return doc

	def opening(self, doc):
		key = (doc.doctype, doc.name)
		evidence = self.openings.get(key)
		if evidence is None:
			self.diagnostics.append(
				Diagnostic(
					"opening_tax_evidence",
					"Opening invoice needs a submitted opening tax position; missing tax rows do not mean GST-free.",
					*key,
				)
			)
			return
		if abs(amount(evidence.source_gross_amount) - amount(doc.base_grand_total)) > Decimal("0.01"):
			self.diagnostics.append(
				Diagnostic(
					"opening_amount_changed",
					"Opening evidence no longer matches the invoice's imported gross amount.",
					*key,
				)
			)
			return
		self.sources[key] = Source(
			doctype=doc.doctype,
			name=doc.name,
			date=getdate(doc.posting_date),
			gross=invoice_gross(doc, self.currency),
			components=evidence_components(evidence),
			opening=True,
			prior_attributed=evidence_components(evidence, prior=True),
			baseline_date=getdate(evidence.effective_date),
			currency=doc.get("party_account_currency") or doc.get("currency") or self.currency,
			conversion_rate=invoice_rate(doc, self.currency),
			evidence=evidence.name,
			return_against=doc.get("return_against") or "",
		)

	def events(self):
		result = []
		for doc in self.reviewed:
			if doc.evidence_type == "Opening tax position":
				continue
			key = (doc.get("source_type"), doc.get("source_name"))
			if doc.get("event_kind") == "Source classification":
				if key in self.payments.linked_payments:
					self.check_linked_classification(doc, key)
					continue
				if key[0] in ("Sales Invoice", "Purchase Invoice"):
					self.diagnostics.append(
						Diagnostic(
							"invoice_classification_conflict",
							"Use native invoice tax rows or opening evidence; a second invoice classification would duplicate attribution.",
							*key,
						)
					)
					continue
			result.append(
				Evidence(
					doc.name,
					getdate(doc.effective_date),
					evidence_components(doc),
					doc.evidence_type,
					doc.get("source_type") or "",
					doc.get("source_name") or "",
					doc.get("settlement_type") or "",
					doc.get("settlement_name") or "",
					source_currency=doc.get("source_currency") or "AUD",
					conversion_rate=amount(doc.get("conversion_rate")) or Decimal(1),
					override_source=doc.get("event_kind") == "Period override",
				)
			)
		return result

	def check_linked_classification(self, evidence, key):
		"""A reviewed advance is superseded only by an equivalent native allocation."""
		expected = {}
		for source in self.sources.values():
			if not source.gross:
				continue
			allocated = sum((s.amount for s in source.settlements if (s.doctype, s.name) == key), Decimal(0))
			ratio = allocated / source.gross
			if (
				key not in self.payments.reviewed_consideration
				and self.basis_at(evidence.effective_date) == "Non-cash"
			):
				first_date = min([source.date] + [s.date for s in source.settlements])
				if key[0] == "Payment Entry" and allocated:
					ratio = Decimal(1) if first_date == getdate(evidence.effective_date) else Decimal(0)
			for row in source.components:
				expected[row.label] = expected.get(row.label, Decimal(0)) + row.amount * ratio
		actual = {}
		for row in evidence_components(evidence):
			actual[row.label] = actual.get(row.label, Decimal(0)) + row.amount
		if any(
			abs(expected.get(label, Decimal(0)) - actual.get(label, Decimal(0))) > Decimal("0.01")
			for label in expected.keys() | actual.keys()
		):
			self.diagnostics.append(
				Diagnostic(
					"advance_allocation_mismatch",
					"Reviewed advance classification differs from its native invoice allocations. Review before reporting; neither is counted twice.",
					*key,
				)
			)

	def basis_at(self, value):
		matching = [row for row in self.basis_periods if getdate(row.date) <= getdate(value)]
		return max(matching, key=lambda row: getdate(row.date)).basis if matching else None

	def scope_history(self):
		if not self.start_date:
			return
		overrides = {
			(doc.get("source_type"), doc.get("source_name"))
			for doc in self.reviewed
			if doc.get("event_kind") == "Period override" and getdate(doc.effective_date) >= self.start_date
		}
		groups = {}
		for key, source in self.sources.items():
			group = (source.doctype, source.return_against or source.name)
			groups.setdefault(group, []).append((key, source))
		discarded = set()
		for members in groups.values():
			if any(
				key in overrides
				or source.opening
				or source.date >= self.start_date
				or any(settlement.date >= self.start_date for settlement in source.settlements)
				for key, source in members
			):
				continue
			gross = sum((source.gross for _, source in members), Decimal(0))
			paid = sum(
				(settlement.amount for _, source in members for settlement in source.settlements), Decimal(0)
			)
			if abs(gross - paid) <= Decimal("0.01"):
				discarded.update(key for key, _ in members)
		for key in discarded:
			del self.sources[key]
		active = {
			key
			for key, source in self.sources.items()
			if key in overrides
			or source.date >= self.start_date
			or any(settlement.date >= self.start_date for settlement in source.settlements)
		}
		for members in groups.values():
			if any(key in active for key, _ in members):
				active.update(key for key, _ in members)
		if any(
			index and self.start_date <= getdate(period.date) <= self.end_date
			for index, period in enumerate(sorted(self.basis_periods, key=lambda row: row.date))
		):
			active.update(self.sources)
		payments = {
			(settlement.doctype, settlement.name)
			for key, source in self.sources.items()
			if key in active
			for settlement in source.settlements
		}
		self.diagnostics = [
			issue for issue in self.diagnostics if self.relevant_issue(issue, discarded, payments)
		]

	def relevant_issue(self, issue, discarded, active_payments):
		key = (issue.doctype, issue.name)
		if key in discarded:
			return False
		if (
			issue.code == "cancelled_evidence_source"
			and key not in active_payments
			and self.unavailable_evidence.get(key, self.start_date) < self.start_date
		):
			return False
		doc = self.payments.documents.get(key)
		if doc and getdate(doc.posting_date) < self.start_date and key not in active_payments:
			return False
		return True

	def load_evidence(self):
		if not frappe.db.exists("DocType", "AU GST Reporting Evidence"):
			return []
		result = []
		for row in frappe.get_all(
			"AU GST Reporting Evidence",
			filters={
				"company": self.company,
				"docstatus": 1,
				"effective_date": ["<=", self.end_date],
			},
			fields=["name"],
			limit_page_length=0,
		):
			doc = frappe.get_doc("AU GST Reporting Evidence", row.name)
			if doc.get("source_type") and doc.get("source_name"):
				status = frappe.db.get_value(doc.source_type, doc.source_name, "docstatus")
				if status != 1:
					key = (doc.source_type, doc.source_name)
					when = getdate(doc.effective_date)
					self.unavailable_evidence[key] = max(when, self.unavailable_evidence.get(key, when))
					self.diagnostics.append(
						Diagnostic(
							"cancelled_evidence_source",
							"Submitted GST evidence refers to an unavailable submitted accounting document.",
							doc.source_type,
							doc.source_name,
						)
					)
					continue
			result.append(doc)
		return result

	def evidence_map(self, evidence_type=None, event_kind=None):
		result = {}
		for doc in self.reviewed:
			if evidence_type and doc.evidence_type != evidence_type:
				continue
			if event_kind and (
				doc.get("event_kind") != event_kind or doc.evidence_type == "Opening tax position"
			):
				continue
			key = (doc.get("source_type"), doc.get("source_name"))
			if key in result:
				self.diagnostics.append(
					Diagnostic(
						"duplicate_tax_evidence",
						"Multiple submitted GST evidence records classify the same source.",
						*key,
					)
				)
			result[key] = doc
		return result


def evidence_components(doc, prior=False):
	field = "previously_attributed_amount" if prior else "amount"
	return tuple(
		Component(
			row.bas_label,
			amount(row.get(field)),
			row.get("account") or "",
			row.get("tax_code") or "",
			row.name,
		)
		for row in doc.get("lines", [])
		if not prior or amount(row.get(field))
	)
