"""Adapter regressions: native links must not be mistaken for cash or GST evidence."""

from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from erpnext_australian_localisation.gst.invoice_sources import InvoiceSources, invoice_gross
from erpnext_australian_localisation.gst.models import BasisPeriod, Component, Diagnostic, Settlement, Source
from erpnext_australian_localisation.gst.payment_sources import PaymentSources
from erpnext_australian_localisation.gst.sources import NativeSources, evidence_components


def document(doctype, name, **values):
	return frappe._dict(doctype=doctype, name=name, **values)


class TestGSTSources(TestCase):
	def invoice(self, **values):
		defaults = dict(
			posting_date="2026-06-03",
			grand_total=17050,
			base_grand_total=17050,
			party_account_currency="AUD",
			currency="AUD",
			conversion_rate=1,
			items=[],
			taxes=[],
		)
		defaults.update(values)
		return document("Sales Invoice", "INV-107", **defaults)

	def payments(self, invoice=None, classifications=None):
		def loader(doctype, name):
			return invoice if invoice and (doctype, name) == (invoice.doctype, invoice.name) else None

		return PaymentSources("Example", "2026-09-30", loader, classifications or {})

	def test_receipt_uses_actual_payment_date_not_reconciliation_date(self):
		invoice = self.invoice()
		reader = self.payments(invoice)
		payment = document(
			"Payment Entry",
			"PAY-1",
			posting_date="2026-08-07",
			payment_type="Receive",
			paid_to="Bank",
			deductions=[],
			references=[
				frappe._dict(
					name="REF-1",
					reference_doctype=invoice.doctype,
					reference_name=invoice.name,
					allocated_amount=12050,
					reconcile_effect_on="2026-09-10",
				)
			],
		)
		with patch.object(reader, "cash_account", return_value=True):
			reader.payment(payment)
		settlement = reader.settlements[(invoice.doctype, invoice.name)][0]
		self.assertEqual(settlement.date, date(2026, 8, 7))
		self.assertEqual(settlement.amount, Decimal("12050"))
		self.assertEqual(settlement.reference, "REF-1")

	def test_credit_note_reconciliation_is_not_cash(self):
		reader = self.payments(self.invoice())
		journal = document(
			"Journal Entry",
			"CREDIT-ALLOCATION",
			posting_date="2026-08-07",
			accounts=[
				frappe._dict(
					account="Debtors", debit=5000, reference_type="Sales Invoice", reference_name="INV-107"
				),
				frappe._dict(
					account="Debtors", credit=5000, reference_type="Sales Invoice", reference_name="CREDIT-1"
				),
			],
		)
		with (
			patch.object(reader, "cash_account", return_value=False),
			patch.object(reader, "tax_relevant_account", return_value=False),
		):
			reader.journal(journal)
		self.assertEqual(dict(reader.settlements), {})
		self.assertEqual(reader.diagnostics, [])

	def test_cross_invoice_credit_requires_review_before_counting_consideration(self):
		original = self.invoice()
		credit = self.invoice(is_return=1, return_against="ANOTHER-INVOICE")
		credit.name = "CREDIT-1"
		invoices = {original.name: original, credit.name: credit}
		reader = PaymentSources("Example", "2026-09-30", lambda doctype, name: invoices.get(name), {})
		journal = document(
			"Journal Entry",
			"OFFSET",
			posting_date="2026-08-07",
			accounts=[
				frappe._dict(
					name="ONE",
					account="Debtors",
					credit_in_account_currency=110,
					reference_type="Sales Invoice",
					reference_name=original.name,
				),
				frappe._dict(
					name="TWO",
					account="Debtors",
					debit_in_account_currency=110,
					reference_type="Sales Invoice",
					reference_name=credit.name,
				),
			],
		)
		with (
			patch.object(reader, "cash_account", return_value=False),
			patch.object(reader, "tax_relevant_account", return_value=False),
		):
			reader.journal(journal)
		self.assertEqual(reader.diagnostics[0].code, "noncash_offset_review")
		self.assertEqual(dict(reader.settlements), {})
		reader.classifications[(journal.doctype, journal.name)] = frappe._dict(effective_date="2026-08-08")
		with (
			patch.object(reader, "cash_account", return_value=False),
			patch.object(reader, "tax_relevant_account", return_value=False),
		):
			reader.journal(journal)
		self.assertEqual(reader.settlements[(original.doctype, original.name)][0].date, date(2026, 8, 8))
		self.assertEqual(reader.settlements[(credit.doctype, credit.name)][0].amount, Decimal("-110"))

	def test_writeoff_cannot_silently_count_as_cash(self):
		invoice = self.invoice()
		reader = self.payments(invoice)
		payment = document(
			"Payment Entry",
			"PAY-WRITEOFF",
			posting_date="2026-08-07",
			payment_type="Receive",
			paid_to="Bank",
			deductions=[frappe._dict(amount=5000)],
			references=[
				frappe._dict(
					name="REF",
					reference_doctype=invoice.doctype,
					reference_name=invoice.name,
					allocated_amount=17050,
				)
			],
		)
		with patch.object(reader, "cash_account", return_value=True):
			reader.payment(payment)
		self.assertIn("payment_deductions", [issue.code for issue in reader.diagnostics])

	def test_reviewed_writeoff_uses_actual_consideration_without_changing_native_allocation(self):
		invoice = self.invoice(grand_total=110, base_grand_total=110)
		evidence = frappe._dict(source_gross_amount=100)
		reader = self.payments(invoice, {("Payment Entry", "PAY-WRITEOFF"): evidence})
		payment = document(
			"Payment Entry",
			"PAY-WRITEOFF",
			posting_date="2026-08-07",
			payment_type="Receive",
			paid_to="Bank",
			source_exchange_rate=1,
			deductions=[frappe._dict(amount=10)],
			references=[
				frappe._dict(
					name="REF",
					reference_doctype=invoice.doctype,
					reference_name=invoice.name,
					allocated_amount=110,
				)
			],
		)
		with patch.object(reader, "cash_account", return_value=True):
			reader.payment(payment)
		self.assertEqual(reader.settlements[(invoice.doctype, invoice.name)][0].amount, Decimal("100"))
		self.assertEqual(payment.references[0].allocated_amount, 110)
		self.assertEqual(reader.diagnostics, [])

	def test_reviewed_withheld_fee_can_include_full_customer_consideration(self):
		invoice = self.invoice(grand_total=110, base_grand_total=110)
		reader = self.payments(invoice, {("Payment Entry", "PAY-FEE"): frappe._dict(source_gross_amount=110)})
		payment = document(
			"Payment Entry",
			"PAY-FEE",
			posting_date="2026-08-07",
			payment_type="Receive",
			paid_to="Bank",
			received_amount=100,
			source_exchange_rate=1,
			deductions=[frappe._dict(amount=10)],
			references=[
				frappe._dict(
					name="REF",
					reference_doctype=invoice.doctype,
					reference_name=invoice.name,
					allocated_amount=110,
				)
			],
		)
		with patch.object(reader, "cash_account", return_value=True):
			reader.payment(payment)
		self.assertEqual(reader.settlements[(invoice.doctype, invoice.name)][0].amount, Decimal("110"))
		self.assertEqual(reader.diagnostics, [])

	def test_reviewed_multiinvoice_deduction_uses_declared_proportional_allocation(self):
		reader = self.payments(
			classifications={("Payment Entry", "PROPORTIONAL"): frappe._dict(source_gross_amount=300)}
		)
		payment = document(
			"Payment Entry",
			"PROPORTIONAL",
			payment_type="Receive",
			source_exchange_rate=1,
			deductions=[frappe._dict(amount=30)],
			references=[
				frappe._dict(name="ONE", reference_doctype="Sales Invoice", allocated_amount=110),
				frappe._dict(name="TWO", reference_doctype="Sales Invoice", allocated_amount=220),
			],
		)
		self.assertEqual(
			reader.reviewed_payment_allocations(payment), {"ONE": Decimal(100), "TWO": Decimal(200)}
		)
		self.assertEqual(reader.diagnostics, [])

	def test_noncash_advance_classification_matches_full_first_payment_attribution(self):
		reader = NativeSources.__new__(NativeSources)
		reader.basis_periods = (BasisPeriod(date(2026, 7, 1), "Non-cash"),)
		reader.payments = self.payments()
		reader.diagnostics = []
		reader.sources = {
			("Sales Invoice", "ADV-INVOICE"): Source(
				"Sales Invoice",
				"ADV-INVOICE",
				date(2026, 9, 1),
				Decimal(110),
				(Component("G1", Decimal(110)), Component("1A", Decimal(10))),
				(Settlement(date(2026, 8, 1), Decimal(55), "Payment Entry", "ADVANCE", "REF"),),
			)
		}
		evidence = frappe._dict(
			effective_date="2026-08-01",
			lines=[
				frappe._dict(name="E-G1", bas_label="G1", amount=110),
				frappe._dict(name="E-GST", bas_label="1A", amount=10),
			],
		)
		reader.check_linked_classification(evidence, ("Payment Entry", "ADVANCE"))
		self.assertEqual(reader.diagnostics, [])

	def test_unallocated_receipt_requires_explicit_tax_evidence(self):
		reader = self.payments()
		payment = document(
			"Payment Entry",
			"ADVANCE",
			posting_date="2026-08-01",
			payment_type="Receive",
			paid_to="Bank",
			unallocated_amount=110,
			references=[],
			deductions=[],
		)
		with patch.object(reader, "cash_account", return_value=True):
			reader.payment(payment)
		self.assertEqual(reader.diagnostics[0].code, "unclassified_advance")

	def test_foreign_invoice_gst_uses_base_tax_amount(self):
		labels = [
			frappe._dict(
				tax_management="Subjected",
				tax_allocation="Collected Sales",
				tax_code="AUSGST",
				bas_label="G1",
			),
			frappe._dict(
				tax_management="Tax Account",
				tax_allocation="Collected Sales",
				tax_code="AUSGST",
				bas_label="1A",
			),
		]
		invoice = self.invoice(
			currency="USD",
			party_account_currency="USD",
			conversion_rate=1.5,
			grand_total=110,
			base_grand_total=165,
			items=[
				frappe._dict(name="ITEM", au_tax_code="AUSGST", base_net_amount=150, income_account="Sales")
			],
			taxes=[
				frappe._dict(
					name="TAX",
					au_tax_code="AUSGST",
					account_head="GST",
					tax_amount_after_discount_amount=10,
					base_tax_amount_after_discount_amount=15,
				)
			],
		)
		with (
			patch("frappe.get_all", return_value=labels),
			patch("frappe.get_cached_value", return_value="Tax"),
		):
			reader = InvoiceSources()
			source = reader.source(invoice)
		self.assertEqual(source.gross, Decimal("110"))
		self.assertEqual(next(row.amount for row in source.components if row.label == "1A"), Decimal("15"))
		self.assertEqual(source.currency, "USD")
		self.assertEqual(source.conversion_rate, Decimal("1.5"))
		self.assertEqual(invoice.taxes[0].tax_amount_after_discount_amount, 10)

	def test_party_currency_denominator_matches_native_allocation(self):
		invoice = self.invoice(
			currency="USD", party_account_currency="AUD", grand_total=110, base_grand_total=165
		)
		self.assertEqual(invoice_gross(invoice), Decimal("165"))

	def test_private_purchase_gst_is_excluded_from_credit_using_native_split(self):
		labels = [
			frappe._dict(
				tax_management=management,
				tax_allocation="Deductible Purchase",
				tax_code=code,
				bas_label=label,
			)
			for management, code, label in [
				("Subjected", "AUPNCASGT", "G11"),
				("Tax Account", "AUPNCASGT", "G11"),
				("Tax Account", "AUPNCASGT", "1B"),
				("Subjected", "AUPPVTUSE", "G11"),
				("Subjected", "AUPPVTUSE", "G13"),
			]
		]
		invoice = document(
			"Purchase Invoice",
			"MIXED",
			posting_date="2026-08-01",
			party_account_currency="AUD",
			base_grand_total=220,
			items=[
				frappe._dict(
					name="BUSINESS", au_tax_code="AUPNCASGT", base_net_amount=100, expense_account="Expenses"
				),
				frappe._dict(
					name="PRIVATE", au_tax_code="AUPPVTUSE", base_net_amount=100, expense_account="Expenses"
				),
			],
			taxes=[
				frappe._dict(
					name="TAX",
					au_tax_code="AUPNCASGT",
					account_head="GST",
					base_tax_amount_after_discount_amount=20,
				)
			],
			item_wise_tax_details=[
				frappe._dict(item_row="BUSINESS", tax_row="TAX", amount=10),
				frappe._dict(item_row="PRIVATE", tax_row="TAX", amount=10),
			],
		)
		with (
			patch("frappe.get_all", return_value=labels),
			patch("frappe.get_cached_value", return_value="Tax"),
		):
			reader = InvoiceSources()
			source = reader.source(invoice)
		totals = {
			label: sum(row.amount for row in source.components if row.label == label)
			for label in ("G11", "1B", "G13")
		}
		self.assertEqual(totals, {"G11": 220, "1B": 10, "G13": 110})
		self.assertEqual(reader.diagnostics, [])

	def test_missing_tax_mapping_is_not_treated_as_exempt(self):
		invoice = self.invoice(
			items=[
				frappe._dict(name="ITEM", au_tax_code="UNKNOWN", base_net_amount=100, income_account="Sales")
			]
		)
		with patch("frappe.get_all", return_value=[]):
			reader = InvoiceSources()
			reader.source(invoice)
		self.assertEqual(reader.diagnostics[0].code, "missing_tax_classification")

	def test_direct_expense_journal_needs_reviewed_classification(self):
		reader = self.payments()
		journal = document(
			"Journal Entry",
			"DIRECT",
			posting_date="2026-08-07",
			accounts=[
				frappe._dict(account="Bank", credit=110),
				frappe._dict(account="Expense", debit=100),
				frappe._dict(account="GST", debit=10),
			],
		)
		with (
			patch.object(reader, "cash_account", side_effect=lambda value: value == "Bank"),
			patch.object(reader, "tax_relevant_account", return_value=True),
		):
			reader.journal(journal)
		self.assertTrue(reader.diagnostics)
		classified = self.payments(classifications={("Journal Entry", "DIRECT"): object()})
		with patch.object(classified, "cash_account", side_effect=lambda value: value == "Bank"):
			classified.journal(journal)
		self.assertEqual(classified.diagnostics, [])

	def test_opening_invoice_without_evidence_blocks(self):
		reader = NativeSources.__new__(NativeSources)
		reader.openings = {}
		reader.diagnostics = []
		reader.opening(self.invoice(is_opening="Yes"))
		self.assertEqual(reader.diagnostics[0].code, "opening_tax_evidence")

	def test_opening_prior_attribution_keeps_same_component_identity(self):
		doc = frappe._dict(
			lines=[
				frappe._dict(
					name="OPEN-1",
					bas_label="1A",
					amount=1550,
					previously_attributed_amount=1550,
					account="GST",
					tax_code="AUSGST",
				)
			]
		)
		self.assertEqual(evidence_components(doc), evidence_components(doc, prior=True))

	def test_reviewed_evidence_keeps_explicit_zero_gst(self):
		doc = frappe._dict(
			event_kind="Period override",
			lines=[
				frappe._dict(name="GROSS", bas_label="G1", amount=0),
				frappe._dict(name="TAX", bas_label="1A", amount=0),
			],
		)
		for kind in ("Period override", "Source classification", "Additional adjustment"):
			with self.subTest(event_kind=kind):
				doc.event_kind = kind
				self.assertEqual({row.label for row in evidence_components(doc)}, {"G1", "1A"})
				self.assertEqual(evidence_components(doc, prior=True), ())

	def test_closed_prior_year_sources_and_unrelated_journal_do_not_block_current_report(self):
		reader = self.history_reader()
		reader.scope_history()
		self.assertEqual(reader.sources, {})
		self.assertEqual(reader.diagnostics, [])

	def test_prior_year_source_is_retained_for_current_credit(self):
		reader = self.history_reader()
		reader.sources[("Sales Invoice", "CREDIT")] = Source(
			"Sales Invoice",
			"CREDIT",
			date(2026, 8, 1),
			Decimal(-55),
			(Component("1A", Decimal(-5)),),
			return_against="OLD",
		)
		reader.scope_history()
		self.assertIn(("Sales Invoice", "OLD"), reader.sources)
		self.assertIn("missing_tax_classification", [issue.code for issue in reader.diagnostics])

	def test_unrelated_old_cancelled_evidence_does_not_block_a_later_period(self):
		reader = self.history_reader()
		key = ("Journal Entry", "CANCELLED-OLD")
		reader.unavailable_evidence[key] = date(2026, 5, 1)
		reader.diagnostics.append(Diagnostic("cancelled_evidence_source", "Old evidence", *key))
		reader.scope_history()
		self.assertEqual(reader.diagnostics, [])

	def test_current_cancelled_evidence_remains_a_blocking_issue(self):
		reader = self.history_reader()
		key = ("Journal Entry", "CANCELLED-CURRENT")
		reader.unavailable_evidence[key] = date(2026, 8, 1)
		reader.diagnostics.append(Diagnostic("cancelled_evidence_source", "Current evidence", *key))
		reader.scope_history()
		self.assertEqual([d.code for d in reader.diagnostics], ["cancelled_evidence_source"])

	def history_reader(self):
		reader = NativeSources.__new__(NativeSources)
		reader.start_date, reader.end_date = date(2026, 7, 1), date(2026, 9, 30)
		reader.basis_periods = (BasisPeriod(reader.start_date, "Cash"),)
		reader.reviewed = []
		reader.unavailable_evidence = {}
		reader.sources = {
			("Sales Invoice", "OLD"): Source(
				"Sales Invoice",
				"OLD",
				date(2026, 4, 1),
				Decimal(110),
				(),
				(Settlement(date(2026, 5, 1), Decimal(110), "Payment Entry", "OLD-RECEIPT"),),
			)
		}
		reader.payments = self.payments()
		reader.payments.documents[("Journal Entry", "OLD-EXPENSE")] = frappe._dict(posting_date="2026-05-02")
		reader.diagnostics = [
			Diagnostic("missing_tax_classification", "Old item", "Sales Invoice", "OLD"),
			Diagnostic("journal_tax_classification", "Old expense", "Journal Entry", "OLD-EXPENSE"),
		]
		return reader

	def test_embedded_pos_payment_subtracts_change(self):
		invoice = self.invoice(
			is_pos=1,
			posting_date="2026-08-07",
			payments=[frappe._dict(base_amount=200)],
			base_change_amount=35,
		)
		reader = self.payments(invoice)
		reader.embedded(invoice)
		self.assertEqual(reader.settlements[(invoice.doctype, invoice.name)][0].amount, Decimal("165"))
