"""Ordinary bank transactions must reach GST reporting through their native rows."""

from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from erpnext_australian_localisation.gst.engine import calculate
from erpnext_australian_localisation.gst.journal_entry import JournalTaxCalculator
from erpnext_australian_localisation.gst.journal_sources import JournalSources
from erpnext_australian_localisation.gst.models import BasisPeriod
from erpnext_australian_localisation.gst.payment_sources import PaymentSources
from erpnext_australian_localisation.setup.install_fixtures import get_au_bas_label_setup


class TestGSTJournals(TestCase):
	def setUp(self):
		self.accounts = {
			"Bank": frappe._dict(root_type="Asset", account_type="Bank"),
			"Interest": frappe._dict(
				root_type="Income", account_type="Income Account", au_tax_code="AUSINPTAX"
			),
			"Sales": frappe._dict(root_type="Income", account_type="Income Account"),
			"Expense": frappe._dict(root_type="Expense", account_type="Expense Account"),
			"Equipment": frappe._dict(root_type="Asset", account_type="Fixed Asset"),
			"Loan": frappe._dict(root_type="Liability", account_type="Liability"),
			"Debtors": frappe._dict(root_type="Asset", account_type="Receivable"),
			"Equity": frappe._dict(root_type="Equity", account_type="Equity"),
			"GST Collected": frappe._dict(root_type="Liability", account_type="Tax", tax_rate=10),
			"GST Paid": frappe._dict(root_type="Asset", account_type="Tax", tax_rate=10),
		}
		for value in self.accounts.values():
			value.update(company="Example", account_currency="AUD", is_group=0, disabled=0)
		self.patches = [
			patch("frappe.get_all", return_value=[frappe._dict(r) for r in get_au_bas_label_setup()]),
			patch("frappe.get_cached_value", side_effect=self.account_value),
			patch("frappe.db.get_value", side_effect=self.setup_value),
		]
		for context in self.patches:
			context.start()
			self.addCleanup(context.stop)

	def account_value(self, doctype, name, field, as_dict=False):
		account = self.accounts[name]
		return account if as_dict else account.get(field)

	def setup_value(self, doctype, name, field, as_dict=False):
		setup = frappe._dict(account_1a="GST Collected", account_1b="GST Paid")
		return setup if as_dict else setup.get(field)

	def journal(self, *rows):
		return frappe._dict(
			doctype="Journal Entry",
			name="BANK-ENTRY",
			company="Example",
			posting_date="2026-08-01",
			accounts=[frappe._dict(name=f"ROW-{i}", idx=i, **row) for i, row in enumerate(rows, 1)],
		)

	def report(self, source, basis="Cash"):
		return calculate([source], [BasisPeriod(date(2026, 7, 1), basis)], "2026-07-01", "2026-09-30")

	def test_interest_has_no_extra_evidence_and_no_gst_under_either_basis(self):
		doc = self.journal(
			dict(account="Bank", debit=19.16), dict(account="Interest", credit=19.16, au_tax_code="AUSINPTAX")
		)
		reader = JournalSources(check_rates=True)
		source = reader.source(doc)
		self.assertEqual(reader.diagnostics, [])
		for basis in ("Cash", "Non-cash"):
			result = self.report(source, basis)
			self.assertTrue(result.valid)
			self.assertEqual(result.totals, {"G1": Decimal("19.16"), "G4": Decimal("19.16")})
			self.assertTrue(all(not row.evidence for row in result.details))

	def test_tax_inclusive_expense_creates_native_net_and_gst_rows(self):
		doc = self.journal(
			dict(account="Bank", credit=110), dict(account="Expense", debit=110, au_tax_code="AUPNCASGT")
		)
		result = JournalTaxCalculator(doc).calculate(inclusive=True)
		self.assertEqual(
			[(r.account, r.debit or 0, r.credit or 0) for r in result["accounts"]],
			[("Bank", 0, 110), ("Expense", 100, 0), ("GST Paid", 10, 0)],
		)
		doc.accounts = result["accounts"]
		for basis in ("Cash", "Non-cash"):
			calculation = self.report(JournalSources().source(doc), basis)
			self.assertEqual(calculation.totals, {"G11": Decimal("110.00"), "1B": Decimal("10.00")})
		self.assertEqual(JournalTaxCalculator(doc).calculate(inclusive=False)["accounts"][1].debit, 100)

	def test_mixed_capital_and_gst_free_purchase_keeps_distinct_bas_labels(self):
		doc = self.journal(
			dict(account="Bank", credit=165),
			dict(account="Equipment", debit=110, au_tax_code="AUPCAGST"),
			dict(account="Expense", debit=55, au_tax_code="AUPNCAFR"),
		)
		doc.accounts = JournalTaxCalculator(doc).calculate(inclusive=True)["accounts"]
		self.assertEqual(
			self.report(JournalSources().source(doc)).totals,
			{
				"G10": Decimal("110.00"),
				"G11": Decimal("55.00"),
				"G14": Decimal("55.00"),
				"1B": Decimal("10.00"),
			},
		)

	def test_purchase_refund_reverses_the_gst_credit(self):
		doc = self.journal(
			dict(account="Bank", debit=110), dict(account="Expense", credit=110, au_tax_code="AUPNCASGT")
		)
		doc.accounts = JournalTaxCalculator(doc).calculate(inclusive=True)["accounts"]
		self.assertEqual(
			self.report(JournalSources().source(doc)).totals,
			{"G11": Decimal("-110.00"), "1B": Decimal("-10.00")},
		)

	def test_taxable_row_without_gst_cannot_silently_report_as_zero_tax(self):
		doc = self.journal(
			dict(account="Bank", debit=110), dict(account="Sales", credit=110, au_tax_code="AUSGST")
		)
		reader = JournalSources()
		self.assertIsNone(reader.source(doc))
		self.assertIn("journal_missing_gst", [issue.code for issue in reader.diagnostics])

	def test_cashless_asset_purchase_requires_attribution_review(self):
		doc = self.journal(
			dict(account="Loan", credit=110, au_tax_code="AUNOSCOPE"),
			dict(account="Equipment", debit=110, au_tax_code="AUPCAGST"),
		)
		reader = JournalSources()
		self.assertIsNone(reader.source(doc))
		self.assertEqual(reader.diagnostics[0].code, "journal_attribution_review")

	def test_explicit_loan_principal_is_outside_bas(self):
		doc = self.journal(
			dict(account="Bank", debit=100), dict(account="Loan", credit=100, au_tax_code="AUNOSCOPE")
		)
		reader = JournalSources()
		self.assertIsNone(reader.source(doc))
		self.assertEqual(reader.diagnostics, [])

	def test_owner_funded_agency_receivable_is_outside_bas(self):
		doc = self.journal(
			dict(account="Debtors", debit=100, au_tax_code="AUNOSCOPE"),
			dict(account="Equity", credit=100),
		)
		reader = JournalSources()
		self.assertIsNone(reader.source(doc))
		self.assertEqual(reader.diagnostics, [])

	def test_unclassified_asset_and_customer_deposit_are_not_silently_ignored(self):
		for account in ("Equipment", "Loan"):
			self.assertTrue(PaymentSources.tax_relevant_account(account))
		self.assertFalse(PaymentSources.tax_relevant_account("Bank"))
		self.assertFalse(PaymentSources.tax_relevant_account("Equity"))

	def test_existing_evidence_wins_without_adding_another_source(self):
		doc = self.journal(
			dict(account="Bank", debit=19.16), dict(account="Interest", credit=19.16, au_tax_code="AUSINPTAX")
		)
		reader = PaymentSources(
			"Example", "2026-09-30", lambda *_: None, {("Journal Entry", doc.name): frappe._dict()}
		)
		reader.journal(doc)
		self.assertEqual(reader.direct_sources, {})
		self.assertEqual(reader.diagnostics, [])

	def test_recalculation_does_not_divide_an_existing_net_amount_again(self):
		doc = self.journal(
			dict(account="Bank", credit=110),
			dict(account="Expense", debit=100, au_tax_code="AUPNCASGT"),
			dict(account="GST Paid", debit=10, au_tax_code="AUPNCASGT"),
		)
		with self.assertRaises(frappe.ValidationError):
			JournalTaxCalculator(doc).calculate(inclusive=True)

	def test_saved_tax_amount_survives_a_later_default_rate_change(self):
		doc = self.journal(
			dict(account="Bank", credit=110),
			dict(account="Expense", debit=100, au_tax_code="AUPNCASGT"),
			dict(account="GST Paid", debit=10, au_tax_code="AUPNCASGT"),
		)
		self.accounts["GST Paid"].tax_rate = 15
		self.assertEqual(self.report(JournalSources().source(doc)).totals["1B"], Decimal("10"))
		reader = JournalSources(check_rates=True)
		self.assertIsNone(reader.source(doc))
		self.assertIn("journal_gst_amount", [issue.code for issue in reader.diagnostics])

	def test_partly_unpaid_purchase_cannot_claim_all_gst_as_cash_paid(self):
		doc = self.journal(
			dict(account="Bank", credit=55),
			dict(account="Loan", credit=55, au_tax_code="AUNOSCOPE"),
			dict(account="Expense", debit=100, au_tax_code="AUPNCASGT"),
			dict(account="GST Paid", debit=10, au_tax_code="AUPNCASGT"),
		)
		reader = JournalSources(check_rates=True)
		self.assertIsNone(reader.source(doc))
		self.assertIn("journal_partial_settlement", [issue.code for issue in reader.diagnostics])

	def test_control_account_change_does_not_rewrite_saved_journal_treatment(self):
		doc = self.journal(
			dict(account="Bank", credit=110),
			dict(account="Expense", debit=100, au_tax_code="AUPNCASGT"),
			dict(account="GST Paid", debit=10, au_tax_code="AUPNCASGT"),
		)
		with patch("frappe.db.get_value", return_value="New GST control account"):
			self.assertEqual(self.report(JournalSources().source(doc)).totals["1B"], Decimal("10"))

	def test_native_credit_allocation_is_excluded_even_on_receivable_accounts(self):
		invoices = {
			"INVOICE": frappe._dict(doctype="Sales Invoice", name="INVOICE"),
			"CREDIT": frappe._dict(
				doctype="Sales Invoice", name="CREDIT", is_return=1, return_against="INVOICE"
			),
		}
		doc = self.journal(
			dict(account="Debtors", debit=110, reference_type="Sales Invoice", reference_name="CREDIT"),
			dict(account="Debtors", credit=110, reference_type="Sales Invoice", reference_name="INVOICE"),
		)
		reader = PaymentSources("Example", "2026-09-30", lambda doctype, name: invoices.get(name), {})
		reader.journal(doc)
		self.assertEqual(reader.diagnostics, [])
		self.assertEqual(dict(reader.settlements), {})

	def test_deferred_accounting_entry_does_not_create_a_second_tax_event(self):
		doc = self.journal(
			dict(account="Sales", credit=100, au_tax_code="AUSGST"),
			dict(account="Loan", debit=100, au_tax_code="AUNOSCOPE"),
		)
		doc.voucher_type = "Deferred Revenue"
		reader = PaymentSources("Example", "2026-09-30", lambda *_: None, {})
		reader.journal(doc)
		self.assertEqual(reader.diagnostics, [])
		self.assertEqual(reader.direct_sources, {})
