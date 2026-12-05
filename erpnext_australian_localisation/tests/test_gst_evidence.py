from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from erpnext_australian_localisation.erpnext_australian_localisation.doctype.au_gst_reporting_evidence.au_gst_reporting_evidence import (
	AUGSTReportingEvidence,
)

MODULE = "erpnext_australian_localisation.erpnext_australian_localisation.doctype.au_gst_reporting_evidence.au_gst_reporting_evidence"


class TestGSTEvidenceValidation(UnitTestCase):
	def test_opening_reconciles_primary_labels_without_double_counting_tax(self):
		evidence = frappe._dict(
			evidence_type="Opening tax position",
			source_type="Sales Invoice",
			source_name="OPEN-1",
			prior_gst_basis="Cash",
			effective_date="2026-07-01",
			lines=[frappe._dict(bas_label="G1", amount=17050), frappe._dict(bas_label="1A", amount=1550)],
		)
		source = frappe._dict(
			is_opening="Yes",
			posting_date="2026-07-01",
			base_grand_total=17050,
			outstanding_amount=12050,
		)
		with patch(MODULE + ".frappe.get_doc", return_value=source):
			AUGSTReportingEvidence.validate_opening(evidence)
			self.assertEqual(evidence.source_gross_amount, 17050)
			evidence.lines[0].amount = 12050
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_opening(evidence)

	def test_prior_attribution_cannot_exceed_represented_balance(self):
		evidence = frappe._dict(
			evidence_type="Opening tax position",
			lines=[frappe._dict(bas_label="1A", amount=100, previously_attributed_amount=101)],
		)
		with self.assertRaises(frappe.ValidationError):
			AUGSTReportingEvidence.validate_lines(evidence)
		evidence.lines[0].previously_attributed_amount = 100
		AUGSTReportingEvidence.validate_lines(evidence)
		evidence.evidence_type = "Tax adjustment"
		with self.assertRaises(frappe.ValidationError):
			AUGSTReportingEvidence.validate_lines(evidence)

	def test_cross_company_reference_is_rejected_after_permission_check(self):
		evidence = frappe._dict(
			company="Expected",
			source_type="Journal Entry",
			source_name="JE-1",
			event_kind="Source classification",
		)
		source = frappe._dict(company="Different", docstatus=1, check_permission=Mock())
		with patch(MODULE + ".frappe.get_doc", return_value=source):
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_references(evidence)
		source.check_permission.assert_called_once_with("read")

	def test_evidence_used_by_submitted_report_cannot_be_cancelled(self):
		with patch(MODULE + ".frappe.get_all", return_value=["BAS-1"]):
			with patch(MODULE + ".frappe.db.exists", return_value="BAS-1"):
				with self.assertRaises(frappe.ValidationError):
					AUGSTReportingEvidence.check_submitted_reports(frappe._dict(name="EVIDENCE-1"))

	def test_opening_cutover_can_follow_posting_but_requires_explicit_tax(self):
		evidence = frappe._dict(
			evidence_type="Opening tax position",
			source_type="Sales Invoice",
			source_name="OPEN-1",
			prior_gst_basis="Cash",
			effective_date="2026-07-01",
			lines=[frappe._dict(bas_label="G1", amount=100)],
		)
		source = frappe._dict(is_opening="Yes", posting_date="2026-06-30", base_grand_total=100)
		with patch(MODULE + ".frappe.get_doc", return_value=source):
			with self.assertRaisesRegex(frappe.ValidationError, "explicit 1A"):
				AUGSTReportingEvidence.validate_opening(evidence)
			evidence.lines.append(frappe._dict(bas_label="1A", amount=0))
			AUGSTReportingEvidence.validate_opening(evidence)
			evidence.effective_date = "2026-06-29"
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_opening(evidence)

	def test_settlement_classification_used_by_submitted_bas_cannot_be_cancelled(self):
		evidence = frappe._dict(
			name="DEDUCTION-REVIEW",
			event_kind="Source classification",
			source_type="Payment Entry",
			source_name="PAY-WITH-FEE",
		)

		def report_links(doctype, filters, pluck):
			if filters == {"settlement_type": "Payment Entry", "settlement_name": "PAY-WITH-FEE"}:
				return ["SUBMITTED-BAS"]
			return []

		with (
			patch(MODULE + ".frappe.get_all", side_effect=report_links),
			patch(MODULE + ".frappe.db.exists", return_value="SUBMITTED-BAS"),
		):
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.check_submitted_reports(evidence)

	def test_payment_consideration_is_not_capped_to_net_bank_receipt(self):
		evidence = frappe._dict(
			event_kind="Source classification",
			source_type="Payment Entry",
			source_name="PAY-1",
			source_gross_amount=110,
		)
		payment = frappe._dict(
			payment_type="Receive",
			source_exchange_rate=1,
			base_received_amount=100,
			unallocated_amount=0,
			deductions=[frappe._dict(amount=10)],
			references=[frappe._dict(reference_doctype="Sales Invoice", allocated_amount=110)],
		)
		with patch(MODULE + ".frappe.get_doc", return_value=payment):
			AUGSTReportingEvidence.validate_payment_consideration(evidence)
			evidence.source_gross_amount = 111
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_payment_consideration(evidence)

	def test_unknown_bas_input_label_is_rejected(self):
		evidence = frappe._dict(
			evidence_type="Tax adjustment", lines=[frappe._dict(bas_label="G99", amount=100)]
		)
		with self.assertRaises(frappe.ValidationError):
			AUGSTReportingEvidence.validate_lines(evidence)

	def test_period_override_requires_complete_original_invoice_totals(self):
		evidence = frappe._dict(
			evidence_type="Tax adjustment",
			event_kind="Period override",
			source_type="Sales Invoice",
			source_name="SALE-1",
			lines=[frappe._dict(bas_label="G1", amount=110)],
			override_period=Mock(),
		)
		with patch(MODULE + ".frappe.get_doc", return_value=frappe._dict(is_return=0)):
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_period_override(evidence)
			evidence.lines.append(frappe._dict(bas_label="1A", amount=10))
			AUGSTReportingEvidence.validate_period_override(evidence)
			evidence.override_period.assert_called_once()
		with patch(MODULE + ".frappe.get_doc", return_value=frappe._dict(is_return=1)):
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_period_override(evidence)

	def test_duplicate_period_override_checks_the_entire_reporting_period(self):
		evidence = frappe._dict(
			doctype="AU GST Reporting Evidence",
			name="NEW",
			company="Test",
			evidence_type="Tax adjustment",
			event_kind="Period override",
			source_type="Sales Invoice",
			source_name="SALE-1",
			override_period=lambda: ("2026-07-01", "2026-09-30"),
		)
		with patch(MODULE + ".frappe.db.exists", return_value="EXISTING") as exists:
			with self.assertRaises(frappe.ValidationError):
				AUGSTReportingEvidence.validate_duplicates(evidence)
			self.assertEqual(
				exists.call_args.args[1]["effective_date"], ("between", ("2026-07-01", "2026-09-30"))
			)


class TestGSTEvidence(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = "_Test AU Company"
		company = frappe.get_doc("Company", self.company)
		company.enable_australian_localisation = 1
		company.save()

	def evidence(self, **kwargs):
		values = dict(
			doctype="AU GST Reporting Evidence",
			company=self.company,
			evidence_type="Tax adjustment",
			event_kind="Additional adjustment",
			effective_date="2026-07-01",
			explanation="Synthetic reviewed GST test evidence.",
			evidence_attachment="/private/files/synthetic-gst-evidence.txt",
			lines=[dict(bas_label="1A", amount=10)],
		)
		values.update(kwargs)
		return frappe.get_doc(values)

	def test_evidence_submission_does_not_post_ledger_entries(self):
		before = {dt: frappe.db.count(dt) for dt in ("GL Entry", "Payment Ledger Entry")}
		doc = self.evidence().insert()
		doc.submit()
		self.assertEqual(doc.docstatus, 1)
		for dt, count in before.items():
			self.assertEqual(frappe.db.count(dt), count)
		doc.cancel()
		for dt, count in before.items():
			self.assertEqual(frappe.db.count(dt), count)

	def test_import_declaration_cannot_be_reported_twice(self):
		doc = self.evidence(evidence_type="Import GST", external_reference="TEST-IMPORT-1").insert()
		doc.submit()
		with self.assertRaises(frappe.ValidationError):
			self.evidence(evidence_type="Import GST", external_reference="TEST-IMPORT-1").insert()

	def test_foreign_currency_requires_conversion_evidence(self):
		with self.assertRaises(frappe.ValidationError):
			self.evidence(source_currency="USD", conversion_rate=0).insert()
		doc = self.evidence(source_currency="USD", conversion_rate=1.5).insert()
		self.assertEqual(doc.conversion_rate, 1.5)
