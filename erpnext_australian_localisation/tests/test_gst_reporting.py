"""Native accounting and BAS integration; run only on an isolated test site."""

from decimal import Decimal
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
from frappe.tests import IntegrationTestCase

from erpnext_australian_localisation.erpnext_australian_localisation.doctype.au_bas_report.au_bas_report import (
	get_gst,
	preview_gst,
)


class TestGSTReporting(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("gst_reporting_test")
		self.addCleanup(self.rollback)
		self.company = frappe.get_doc("Company", "_Test AU Company")
		self.company.enable_australian_localisation = 1
		self.company.save()
		self.customer = frappe.get_doc(
			dict(
				doctype="Customer",
				customer_name="_GST Reporting Customer",
				customer_group="Individual",
				territory="Australia",
				customer_type="Individual",
			)
		).insert()
		self.item = frappe.get_doc(
			dict(
				doctype="Item",
				item_code="_GST Reporting Service",
				item_group="Services",
				stock_uom="Nos",
				is_stock_item=0,
			)
		).insert()
		self.template = frappe.db.get_value(
			"Sales Taxes and Charges Template", {"company": self.company.name, "title": "AU Sales - GST"}
		)
		self.bank = frappe.db.get_value(
			"Account", {"company": self.company.name, "is_group": 0, "account_type": "Cash"}, "name"
		)
		self.assertTrue(self.template)
		self.assertTrue(self.bank)
		self.set_basis("Cash")

	def rollback(self):
		frappe.db.rollback(save_point="gst_reporting_test")
		frappe.clear_cache()

	def set_basis(self, basis):
		settings = frappe.get_doc("AU Localisation Settings")
		for row in settings.bas_reporting_period:
			if row.company == self.company.name:
				row.reporting_period = "Quarterly"
		settings.set(
			"gst_basis_periods",
			[row for row in settings.gst_basis_periods if row.company != self.company.name],
		)
		settings.append(
			"gst_basis_periods", dict(company=self.company.name, effective_from="2026-01-01", gst_basis=basis)
		)
		settings.save()

	def invoice(self, amount=1000, posting_date="2026-06-01", opening=False):
		account = self.company.default_income_account
		if opening:
			account = frappe.db.get_value(
				"Account", {"company": self.company.name, "account_type": "Temporary"}
			)
			if not account:
				parent = frappe.db.get_value(
					"Account", {"company": self.company.name, "root_type": "Asset", "is_group": 1}
				)
				account = (
					frappe.get_doc(
						dict(
							doctype="Account",
							account_name="GST Test Opening",
							company=self.company.name,
							parent_account=parent,
							account_type="Temporary",
						)
					)
					.insert()
					.name
				)
		invoice = frappe.get_doc(
			dict(
				doctype="Sales Invoice",
				company=self.company.name,
				customer=self.customer.name,
				posting_date=posting_date,
				due_date=posting_date,
				set_posting_time=1,
				disable_rounded_total=1,
				is_opening="Yes" if opening else "No",
				taxes_and_charges=None if opening else self.template,
				items=[
					dict(
						item_code=self.item.name,
						qty=1,
						rate=amount,
						income_account=account,
						cost_center=self.company.cost_center,
					)
				],
			)
		)
		if not opening:
			invoice.append_taxes_from_master()
		return invoice.insert().submit()

	def payment(self, invoice, amount, posting_date="2026-08-07"):
		entry = get_payment_entry("Sales Invoice", invoice.name, bank_account=self.bank, bank_amount=amount)
		entry.posting_date = posting_date
		entry.reference_no = "SYNTHETIC-GST-PAYMENT"
		entry.reference_date = posting_date
		entry.paid_amount = entry.received_amount = amount
		entry.references[0].allocated_amount = amount
		return entry.insert().submit()

	def report(self):
		return frappe.get_doc(
			dict(
				doctype="AU BAS Report",
				company=self.company.name,
				start_date="2026-07-01",
				end_date="2026-09-30",
				reporting_method="Full reporting method",
			)
		).insert()

	def update(self, report):
		get_gst(report.name)
		report.reload()
		return report

	def evidence(self, invoice):
		return (
			frappe.get_doc(
				dict(
					doctype="AU GST Reporting Evidence",
					company=self.company.name,
					evidence_type="Opening tax position",
					event_kind="Source classification",
					effective_date=invoice.posting_date,
					source_type=invoice.doctype,
					source_name=invoice.name,
					prior_gst_basis="Cash",
					explanation="Synthetic opening invoice: full amount unpaid, 10 percent GST inclusive.",
					evidence_attachment="/private/files/synthetic-gst-evidence.txt",
					lines=[dict(bas_label="G1", amount=17050), dict(bas_label="1A", amount=1550)],
				)
			)
			.insert()
			.submit()
		)

	def test_real_invoice_payment_in_both_formats_and_bases(self):
		invoice = self.invoice()
		payment = self.payment(invoice, 1100)
		report = self.report()
		for basis, expected in (("Cash", 100), ("Non-cash", 0)):
			self.set_basis(basis)
			for method in ("Full reporting method", "Simpler BAS reporting method"):
				report.reporting_method = method
				report.save()
				self.update(report)
				self.assertFalse(report.calculation_issues)
				self.assertEqual(report.get("1a"), expected)
				self.assertEqual(report.g1, expected * 11)
				if expected:
					self.assertEqual(
						{line.settlement_name for line in report.get("1a_details")}, {payment.name}
					)

	def test_zero_source_classification_remains_linked_after_bas_submission(self):
		equity = frappe.db.get_value(
			"Account", {"company": self.company.name, "root_type": "Equity", "is_group": 0}, "name"
		)
		self.assertTrue(equity)
		journal = (
			frappe.get_doc(
				dict(
					doctype="Journal Entry",
					company=self.company.name,
					posting_date="2026-08-07",
					voucher_type="Journal Entry",
					accounts=[
						dict(account=self.bank, debit_in_account_currency=100),
						dict(account=equity, credit_in_account_currency=100),
					],
				)
			)
			.insert()
			.submit()
		)
		evidence = (
			frappe.get_doc(
				dict(
					doctype="AU GST Reporting Evidence",
					company=self.company.name,
					evidence_type="Tax adjustment",
					event_kind="Source classification",
					effective_date="2026-08-07",
					source_type=journal.doctype,
					source_name=journal.name,
					explanation="Synthetic owner contribution: reviewed as outside GST sales.",
					evidence_attachment="/private/files/synthetic-gst-evidence.txt",
					lines=[dict(bas_label="G1", amount=0), dict(bas_label="1A", amount=0)],
				)
			)
			.insert()
			.submit()
		)
		report = self.update(self.report())
		self.assertFalse(report.calculation_issues)
		self.assertEqual(report.get("1a"), 0)
		self.assertEqual({r.evidence for r in report.get("1a_details")}, {evidence.name})
		report.reporting_status = "Validated"
		report.save().submit()
		with self.assertRaisesRegex(frappe.ValidationError, "submitted BAS"):
			evidence.cancel()

	def test_lidco_opening_credit_and_receipt(self):
		invoice = self.invoice(17050, "2026-07-01", opening=True)
		self.evidence(invoice)
		self.opening_gst_journal(invoice)
		credit = make_sales_return(invoice.name)
		credit.is_opening = "No"
		credit.posting_date = credit.due_date = "2026-08-07"
		credit.set_posting_time = 1
		credit.taxes_and_charges = self.template
		credit.items[0].qty = -1
		credit.items[0].rate = 5000
		credit.items[0].income_account = self.company.default_income_account
		credit.set("taxes", [])
		credit.append_taxes_from_master()
		for tax in credit.taxes:
			tax.included_in_print_rate = 1
		credit.insert().submit()
		self.assertAlmostEqual(credit.grand_total, -5000, places=2)
		self.payment(invoice, 12050)
		report = self.report()
		for method in ("Full reporting method", "Simpler BAS reporting method"):
			report.reporting_method = method
			report.save()
			self.update(report)
			self.assertFalse(report.calculation_issues)
			self.assertEqual(report.g1, 12050)
			self.assertEqual(report.get("1a"), 1095)
			self.assertEqual(
				sum(Decimal(str(row.gst_pay_amount)) for row in report.get("1a_details")), Decimal("1095.45")
			)
		from erpnext_australian_localisation.gst.ledger_review import review_report

		self.assertEqual(review_report(report.name)["closing_balance"], Decimal("1095.45"))

	def opening_gst_journal(self, invoice, amount=1550):
		account = frappe.db.get_value(
			"AU Simpler BAS Report Setup", {"company": self.company.name}, "account_1a"
		)
		return (
			frappe.get_doc(
				dict(
					doctype="Journal Entry",
					company=self.company.name,
					posting_date=invoice.posting_date,
					voucher_type="Opening Entry",
					is_opening="Yes",
					accounts=[
						dict(account=account, credit_in_account_currency=amount),
						dict(account=invoice.items[0].income_account, debit_in_account_currency=amount),
					],
				)
			)
			.insert()
			.submit()
		)

	def test_missing_opening_ledger_blocks_bas_and_journal_resolves_it(self):
		from erpnext_australian_localisation.gst.ledger_review import review_report

		invoice = self.invoice(17050, "2026-07-01", opening=True)
		self.evidence(invoice)
		self.payment(invoice, 17050)
		report = self.update(self.report())
		self.assertIn("missing_opening_gst_ledger", report.calculation_issues)
		self.assertEqual(report.get("1a"), 1550)
		report.reporting_status = "Validated"
		with self.assertRaises(frappe.ValidationError):
			report.save()
		report.reload()
		journal = self.opening_gst_journal(invoice)
		self.update(report)
		self.assertFalse(report.calculation_issues)
		self.assertEqual(review_report(report.name)["openings"][0]["difference"], 0)
		fingerprint = report.source_fingerprint
		duplicate = self.opening_gst_journal(invoice)
		preview = preview_gst(report.name)
		self.assertTrue(preview["changed"])
		self.assertIn("opening_gst_difference", {row["code"] for row in preview["issues"]})
		self.assertEqual(review_report(report.name)["openings"][0]["difference"], 1550)
		duplicate.cancel()
		self.update(report)
		self.assertEqual(report.source_fingerprint, fingerprint)
		journal.cancel()
		self.assertFalse(preview_gst(report.name)["valid"])

	def test_gst_ledger_review_requires_read_permission(self):
		from erpnext_australian_localisation.gst.ledger_review import review_report

		name = self.report().name
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				review_report(name)
		finally:
			frappe.set_user("Administrator")

	def test_gst_ledger_review_rejects_restricted_ledger_before_reading_balances(self):
		from erpnext_australian_localisation.gst.ledger_review import review_report

		name = self.report().name
		with (
			patch("erpnext.accounts.report.utils.has_gl_entry_restrictions", return_value=True),
			patch("erpnext_australian_localisation.gst.reporting.calculate_report") as calculate,
		):
			with self.assertRaises(frappe.PermissionError):
				review_report(name)
			calculate.assert_not_called()

	def test_submitted_report_is_frozen_but_preview_detects_changed_source(self):
		invoice = self.invoice()
		payment = self.payment(invoice, 550)
		report = self.update(self.report())
		report.reporting_status = "Validated"
		report.save().submit()
		fingerprint = report.source_fingerprint
		with self.assertRaises(frappe.ValidationError):
			get_gst(report.name)
		frappe.db.savepoint("protected_payment_cancel")
		with self.assertRaises(frappe.LinkExistsError):
			payment.cancel()
		# A failed HTTP cancellation rolls back; reproduce that transaction boundary.
		frappe.db.rollback(save_point="protected_payment_cancel")
		self.payment(invoice, 550, "2026-08-08")
		preview = preview_gst(report.name)
		self.assertTrue(preview["changed"])
		report.reload()
		self.assertEqual(report.get("1a"), 50)
		self.assertEqual(report.source_fingerprint, fingerprint)

	def test_amount_and_detail_tampering_prevent_validation(self):
		self.payment(self.invoice(), 1100)
		report = self.update(self.report())
		report.set("1a", 99)
		report.reporting_status = "Validated"
		with self.assertRaises(frappe.ValidationError):
			report.save()
		report.reload()
		self.update(report)
		report.get("1a_details")[0].gst_pay_amount = 99
		report.reporting_status = "Validated"
		with self.assertRaises(frappe.ValidationError):
			report.save()

	def test_recalculation_clears_old_rows_and_validation(self):
		invoice = self.invoice()
		payment = self.payment(invoice, 1100)
		report = self.update(self.report())
		count = len(report.get("1a_details"))
		report.reporting_status = "Validated"
		report.save()
		self.update(report)
		self.assertEqual(report.reporting_status, "In Review")
		self.assertEqual(len(report.get("1a_details")), count)
		payment.cancel()
		self.update(report)
		self.assertEqual(report.get("1a"), 0)
		self.assertFalse(report.get("1a_details"))

	def test_opening_evidence_issue_blocks_validation(self):
		invoice = self.invoice(17050, "2026-07-01", opening=True)
		self.payment(invoice, 12050)
		report = self.update(self.report())
		self.assertTrue(report.calculation_issues)
		report.reporting_status = "Validated"
		with self.assertRaises(frappe.ValidationError):
			report.save()

	def test_partial_reporting_period_rejected_by_server(self):
		report = self.report()
		report.end_date = "2026-08-31"
		report.save()
		with self.assertRaises(frappe.ValidationError):
			get_gst(report.name)

	def mixed_credit_report(self, credit_free):
		exempt = frappe.db.get_value(
			"Item Tax Template", {"company": self.company.name, "title": "GST Exempt Sales"}
		)
		self.assertTrue(exempt)
		invoice = frappe.get_doc(
			dict(
				doctype="Sales Invoice",
				company=self.company.name,
				customer=self.customer.name,
				posting_date="2026-06-01",
				due_date="2026-06-01",
				set_posting_time=1,
				disable_rounded_total=1,
				taxes_and_charges=self.template,
				items=[
					dict(
						item_code=self.item.name,
						qty=1,
						rate=100,
						income_account=self.company.default_income_account,
						cost_center=self.company.cost_center,
						item_tax_template=template,
					)
					for template in (None, exempt)
				],
			)
		)
		invoice.append_taxes_from_master()
		invoice.insert().submit()
		self.assertEqual(invoice.grand_total, 210)
		credit = make_sales_return(invoice.name)
		credit.posting_date = credit.due_date = "2026-07-01"
		credit.set_posting_time = 1
		credit.set("items", [row for row in credit.items if bool(row.item_tax_template) == credit_free])
		credit.insert().submit()
		self.assertEqual(credit.grand_total, -100 if credit_free else -110)
		self.payment(invoice, 110 if credit_free else 100)
		return self.update(self.report())

	def test_native_gst_free_credit_preserves_remaining_taxable_gst(self):
		report = self.mixed_credit_report(credit_free=True)
		self.assertFalse(report.calculation_issues)
		self.assertEqual(report.g1, 110)
		self.assertEqual(report.get("1a"), 10)

	def test_native_taxable_credit_leaves_zero_gst_free_receipt(self):
		report = self.mixed_credit_report(credit_free=False)
		self.assertFalse(report.calculation_issues)
		self.assertEqual(report.g1, 100)
		self.assertEqual(report.get("1a"), 0)
