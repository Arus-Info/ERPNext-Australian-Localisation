"""Real journal posting, bank reconciliation and BAS; isolated synthetic site only."""

from decimal import Decimal

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	create_bank_entry_and_reconcile,
)
from erpnext.tests.permission_test_utils import make_bank_account
from frappe.tests import IntegrationTestCase

from erpnext_australian_localisation.gst.journal_entry import calculate_gst
from erpnext_australian_localisation.gst.journal_review import submit_for_gst_review
from erpnext_australian_localisation.gst.reporting import calculate_report


class TestGSTJournalWorkflows(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("gst_journal_workflow")
		self.addCleanup(self.rollback)
		self.company = frappe.get_doc("Company", "_Test AU Company")
		self.company.enable_australian_localisation = 1
		self.company.save()
		self.run_id = frappe.generate_hash(length=8)
		self.bank = self.account("Bank", "Asset", "Bank")
		self.interest = self.account("Interest", "Income", "Income Account", "AUSINPTAX")
		self.expense = self.account("Expense", "Expense", "Expense Account", "AUPNCASGT")
		self.gst_paid = self.account("GST Paid", "Asset", "Tax")
		self.gst_collected = self.account("GST Collected", "Liability", "Tax")
		setup = frappe.get_doc("AU Simpler BAS Report Setup", self.company.name)
		setup.account_1a, setup.account_1b = self.gst_collected, self.gst_paid
		setup.save()
		self.bank_account = make_bank_account("GST Journey Bank " + self.run_id, self.company.name, self.bank)
		self.set_basis("Cash")

	def rollback(self):
		frappe.db.rollback(save_point="gst_journal_workflow")
		frappe.clear_cache()

	def account(self, label, root_type, account_type, code=None):
		parent = frappe.db.get_value(
			"Account", {"company": self.company.name, "root_type": root_type, "is_group": 1}
		)
		return (
			frappe.get_doc(
				dict(
					doctype="Account",
					account_name="_GST Journey " + label + " " + self.run_id,
					company=self.company.name,
					parent_account=parent,
					account_type=account_type,
					account_currency="AUD",
					tax_rate=10 if account_type == "Tax" else 0,
					au_tax_code=code,
				)
			)
			.insert()
			.name
		)

	def set_basis(self, basis):
		settings = frappe.get_doc("AU Localisation Settings")
		for row in settings.bas_reporting_period:
			if row.company == self.company.name:
				row.reporting_period = "Quarterly"
		settings.set(
			"gst_basis_periods", [r for r in settings.gst_basis_periods if r.company != self.company.name]
		)
		settings.append(
			"gst_basis_periods", dict(company=self.company.name, effective_from="2026-01-01", gst_basis=basis)
		)
		settings.save()

	def bank_entry(self, receipt, value, account, code):
		transaction = (
			frappe.get_doc(
				dict(
					doctype="Bank Transaction",
					date="2026-08-01",
					bank_account=self.bank_account,
					currency="AUD",
					deposit=value if receipt else 0,
					withdrawal=0 if receipt else value,
					description="Synthetic GST workflow",
					reference_number=frappe.generate_hash(length=10),
				)
			)
			.insert()
			.submit()
		)
		doc = dict(
			doctype="Journal Entry",
			company=self.company.name,
			posting_date="2026-08-01",
			accounts=[
				dict(account=self.bank, debit=value if receipt else 0, credit=0 if receipt else value),
				dict(
					account=account,
					debit=0 if receipt else value,
					credit=value if receipt else 0,
					au_tax_code=code,
				),
			],
		)
		prepared = calculate_gst(doc, tax_inclusive=True, amounts_in="Company currency")
		result = create_bank_entry_and_reconcile(
			transaction.name,
			"2026-08-01",
			"2026-08-01",
			transaction.reference_number,
			prepared["accounts"],
		)
		journal = frappe.get_doc("Journal Entry", result["journal_entry"].name)
		self.assertEqual(journal.docstatus, 1)
		self.assertEqual(transaction.reload().unallocated_amount, 0)
		return journal

	def report(self):
		result, _ = calculate_report(
			frappe._dict(
				company=self.company.name,
				start_date="2026-07-01",
				end_date="2026-09-30",
				docstatus=0,
			)
		)
		self.assertTrue(result.valid, result.diagnostics)
		return result

	def postings(self, journal):
		return {
			row.account: Decimal(str(row.debit)) - Decimal(str(row.credit))
			for row in frappe.get_all(
				"GL Entry",
				filters={"voucher_type": "Journal Entry", "voucher_no": journal.name, "is_cancelled": 0},
				fields=["account", "debit", "credit"],
			)
		}

	def test_interest_reconciles_and_reports_without_evidence(self):
		before = frappe.db.count("AU GST Reporting Evidence")
		journal = self.bank_entry(True, 19.16, self.interest, "AUSINPTAX")
		self.assertEqual(
			self.postings(journal), {self.bank: Decimal("19.16"), self.interest: Decimal("-19.16")}
		)
		for basis in ("Cash", "Non-cash"):
			self.set_basis(basis)
			self.assertEqual(self.report().totals, {"G1": Decimal("19.16"), "G4": Decimal("19.16")})
		self.assertEqual(frappe.db.count("AU GST Reporting Evidence"), before)

	def test_expense_posts_tax_once_and_reconciles(self):
		journal = self.bank_entry(False, 110, self.expense, "AUPNCASGT")
		self.assertEqual(
			self.postings(journal),
			{self.bank: Decimal("-110"), self.expense: Decimal("100"), self.gst_paid: Decimal("10")},
		)
		for basis in ("Cash", "Non-cash"):
			self.set_basis(basis)
			self.assertEqual(self.report().totals, {"G11": Decimal("110"), "1B": Decimal("10")})

	def test_uncalculated_taxable_journal_is_stopped_before_gl_posting(self):
		journal = frappe.get_doc(
			dict(
				doctype="Journal Entry",
				company=self.company.name,
				posting_date="2026-08-01",
				accounts=[
					dict(account=self.bank, credit_in_account_currency=110),
					dict(
						account=self.expense,
						debit_in_account_currency=110,
						cost_center=self.company.cost_center,
					),
				],
			)
		).insert()
		self.assertEqual(journal.accounts[1].au_tax_code, "AUPNCASGT")
		with self.assertRaises(frappe.ValidationError):
			journal.submit()
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": journal.name}))

	def test_blank_account_currency_uses_native_company_currency(self):
		for account in (self.expense, self.gst_paid):
			frappe.db.set_value("Account", account, "account_currency", None)
			frappe.clear_document_cache("Account", account)
		journal = self.bank_entry(False, 110, self.expense, "AUPNCASGT")
		self.assertEqual(self.postings(journal)[self.gst_paid], 10)
		self.assertEqual(self.report().totals, {"G11": Decimal(110), "1B": Decimal(10)})

	def test_manager_can_post_exception_but_bas_requires_review(self):
		unknown = self.account("Unclassified receipt", "Income", "Income Account")
		journal = frappe.get_doc(
			dict(
				doctype="Journal Entry",
				company=self.company.name,
				posting_date="2026-08-01",
				accounts=[
					dict(account=self.bank, debit_in_account_currency=20),
					dict(
						account=unknown, credit_in_account_currency=20, cost_center=self.company.cost_center
					),
				],
			)
		).insert()
		with self.assertRaises(frappe.ValidationError):
			journal.submit()
		submit_for_gst_review(
			journal.name,
			"Receipt needs supporting documents to confirm its tax treatment.",
			journal.reload().modified,
		)
		self.assertEqual(journal.reload().docstatus, 1)
		self.assertTrue(
			frappe.db.exists("Comment", {"reference_name": journal.name, "comment_type": "Comment"})
		)
		result, _ = calculate_report(
			frappe._dict(
				company=self.company.name, start_date="2026-07-01", end_date="2026-09-30", docstatus=0
			)
		)
		self.assertFalse(result.valid)
		evidence = (
			frappe.get_doc(
				dict(
					doctype="AU GST Reporting Evidence",
					company=self.company.name,
					evidence_type="Tax adjustment",
					event_kind="Source classification",
					effective_date="2026-08-01",
					source_type="Journal Entry",
					source_name=journal.name,
					explanation="Reviewed synthetic receipt: input-taxed bank interest.",
					evidence_attachment="/private/files/synthetic-evidence.txt",
					lines=[dict(bas_label="G1", amount=20), dict(bas_label="G4", amount=20)],
				)
			)
			.insert()
			.submit()
		)
		self.assertEqual(self.report().totals, {"G1": Decimal("20"), "G4": Decimal("20")})
		self.assertEqual(evidence.docstatus, 1)
		self.assertIsNone(frappe.flags.au_gst_review_journal)

	def test_review_submission_requires_accounts_manager(self):
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				submit_for_gst_review("NOT-A-JOURNAL", "Cannot bypass permissions", "2026-08-01")
		finally:
			frappe.set_user("Administrator")

	def test_cancelled_direct_journal_drops_out_of_bas_and_reverses_gl(self):
		journal = self.bank_entry(False, 110, self.expense, "AUPNCASGT")
		self.assertEqual(self.report().totals["1B"], Decimal("10"))
		journal.cancel()
		self.assertEqual(self.report().totals, {})
		self.assertFalse(self.postings(journal))

	def test_one_cent_taxable_payment_can_be_posted(self):
		journal = self.bank_entry(False, 0.01, self.expense, "AUPNCASGT")
		self.assertEqual(self.postings(journal), {self.bank: Decimal("-.01"), self.expense: Decimal(".01")})
		self.assertEqual(self.report().totals.get("1B", 0), 0)

	def test_desk_http_boolean_and_account_currency_payload(self):
		for flag, entered in (("true", 110), ("false", 100)):
			doc = dict(
				doctype="Journal Entry",
				company=self.company.name,
				posting_date="2026-08-01",
				accounts=[
					dict(account=self.bank, credit_in_account_currency=110),
					dict(account=self.expense, debit_in_account_currency=entered, au_tax_code="AUPNCASGT"),
				],
			)
			result = calculate_gst(frappe.as_json(doc), tax_inclusive=flag)
			self.assertEqual([r.debit_in_account_currency for r in result["accounts"]], [0, 100, 10])

	def test_split_inclusive_rounding_posts_and_refunds_exactly(self):
		for sign in (1, -1):
			doc = dict(
				doctype="Journal Entry",
				company=self.company.name,
				posting_date="2026-08-01",
				accounts=[dict(account=self.bank, credit=max(sign * 20.12, 0), debit=max(-sign * 20.12, 0))]
				+ [
					dict(
						account=self.expense,
						debit=max(sign * 10.06, 0),
						credit=max(-sign * 10.06, 0),
						au_tax_code="AUPNCASGT",
						cost_center=self.company.cost_center,
					)
					for _ in range(2)
				],
			)
			prepared = calculate_gst(doc, tax_inclusive=True, amounts_in="Company currency")
			doc["accounts"] = prepared["accounts"]
			journal = frappe.get_doc(doc).insert().submit()
			gst = sum(
				frappe.get_all(
					"GL Entry", filters={"voucher_no": journal.name, "account": self.gst_paid}, pluck="debit"
				)
			) - sum(
				frappe.get_all(
					"GL Entry", filters={"voucher_no": journal.name, "account": self.gst_paid}, pluck="credit"
				)
			)
			self.assertAlmostEqual(gst, sign * 1.82)
		self.assertEqual(self.report().totals.get("1B", 0), 0)

	def test_review_route_cannot_bypass_wrong_gst_amount(self):
		journal = frappe.get_doc(
			dict(
				doctype="Journal Entry",
				company=self.company.name,
				posting_date="2026-08-01",
				accounts=[
					dict(account=self.bank, credit_in_account_currency=199),
					dict(
						account=self.expense,
						debit_in_account_currency=100,
						au_tax_code="AUPNCASGT",
						cost_center=self.company.cost_center,
					),
					dict(account=self.gst_paid, debit_in_account_currency=99, au_tax_code="AUPNCASGT"),
				],
			)
		).insert()
		with self.assertRaises(frappe.ValidationError):
			submit_for_gst_review(journal.name, "Cannot hide incorrect GST", journal.modified)
		self.assertEqual(journal.reload().docstatus, 0)

	def test_review_route_rejects_a_changed_draft(self):
		journal = frappe.get_doc(
			dict(
				doctype="Journal Entry",
				company=self.company.name,
				posting_date="2026-08-01",
				accounts=[
					dict(account=self.bank, debit_in_account_currency=20),
					dict(
						account=self.interest,
						credit_in_account_currency=20,
						cost_center=self.company.cost_center,
					),
				],
			)
		).insert()
		modified = journal.modified
		journal.user_remark = "Changed since manager read the draft"
		journal.save()
		with self.assertRaises(frappe.TimestampMismatchError):
			submit_for_gst_review(journal.name, "Reviewed an older draft", modified)
		self.assertEqual(journal.reload().docstatus, 0)

	def test_bulk_taxable_payments_reconcile_with_individual_gst(self):
		from erpnext_australian_localisation.gst.bank_entry import create_bulk_bank_entries

		transactions = [
			frappe.get_doc(
				dict(
					doctype="Bank Transaction",
					date="2026-08-01",
					bank_account=self.bank_account,
					currency="AUD",
					withdrawal=value,
					description="Synthetic bulk GST",
					reference_number=frappe.generate_hash(length=10),
				)
			)
			.insert()
			.submit()
			for value in (110, 220)
		]
		result = create_bulk_bank_entries([t.name for t in transactions], self.expense, "AUPNCASGT")
		self.assertEqual(len(result), 2)
		self.assertTrue(all(t.reload().unallocated_amount == 0 for t in transactions))
		self.assertEqual(self.report().totals, {"G11": Decimal("330"), "1B": Decimal("30")})
		with self.assertRaises(frappe.ValidationError):
			create_bulk_bank_entries([t.name for t in transactions], self.expense, "AUPNCASGT")
