"""Combined import tests, restricted to the synthetic test site."""

from copy import deepcopy
from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.file_manager import save_file
from pypdf import PdfWriter

from erpnext_australian_localisation.overrides.opening_invoice_creation_tool import create_with_gst


class TestOpeningGSTImport(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("opening_test")
		self.addCleanup(self.rollback)
		self.company = frappe.get_doc("Company", "_Test AU Company")
		self.company.enable_australian_localisation = 1
		self.company.save()
		self.tax_account = frappe.db.get_value(
			"AU Simpler BAS Report Setup", {"company": self.company.name}, "account_1a"
		)
		settings = frappe.get_doc("AU Localisation Settings")
		for row in settings.bas_reporting_period:
			if row.company == self.company.name:
				row.reporting_period = "Quarterly"
		settings.set("gst_basis_periods", [])
		settings.append(
			"gst_basis_periods",
			dict(company=self.company.name, effective_from="2026-07-01", gst_basis="Cash"),
		)
		settings.save()
		customer = frappe.get_doc(
			dict(
				doctype="Customer",
				customer_name="_Opening GST Customer",
				customer_group="Individual",
				territory="Australia",
				customer_type="Individual",
			)
		).insert()
		account = frappe.db.get_value("Account", {"company": self.company.name, "account_type": "Temporary"})
		if not account:
			parent = frappe.db.get_value(
				"Account", {"company": self.company.name, "is_group": 1, "root_type": "Asset"}
			)
			account = (
				frappe.get_doc(
					dict(
						doctype="Account",
						account_name="Opening GST Temporary",
						account_type="Temporary",
						company=self.company.name,
						parent_account=parent,
					)
				)
				.insert()
				.name
			)
		pdf = PdfWriter()
		pdf.add_blank_page(width=100, height=100)
		content = BytesIO()
		pdf.write(content)
		self.file = save_file("synthetic-opening.pdf", content.getvalue(), None, None, is_private=1)
		self.tool = dict(
			company=self.company.name,
			invoice_type="Sales",
			invoices=[
				dict(
					invoice_number="_AU-OPEN-001",
					party=customer.name,
					temporary_opening_account=account,
					posting_date="2026-07-01",
					due_date="2026-07-01",
					currency="AUD",
					outstanding_amount=17050,
					qty=1,
				)
			],
		)
		self.reviews = [
			dict(
				invoice_number="_AU-OPEN-001",
				original_date="2026-05-25",
				prior_gst_basis="Cash",
				attachment=self.file.file_url,
				lines=[
					dict(bas_label="G1", amount=17050, previously_attributed_amount=0),
					dict(
						bas_label="1A", amount=1550, previously_attributed_amount=0, account=self.tax_account
					),
				],
			)
		]

	def rollback(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="opening_test")
		frappe.clear_cache()

	def create(self):
		return create_with_gst(self.tool, self.reviews, confirmed=True)

	def test_creates_submitted_pair_at_midnight_and_invoice_attachment(self):
		result = self.create()[0]
		invoice = frappe.get_doc("Sales Invoice", result["invoice"])
		evidence = frappe.get_doc("AU GST Reporting Evidence", result["evidence"])
		file = frappe.get_doc("File", result["attachment"])
		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(str(invoice.posting_time), "0:00:00")
		self.assertEqual(invoice.outstanding_amount, 17050)
		self.assertEqual(invoice.taxes[0].tax_amount, 1550)
		self.assertEqual(invoice.net_total, 15500)
		self.assertIn("2026-05-25", invoice.remarks)
		self.assertEqual(evidence.docstatus, 1)
		self.assertEqual(evidence.source_name, invoice.name)
		self.assertEqual(evidence.source_gross_amount, 17050)
		self.assertEqual(file.attached_to_name, invoice.name)
		self.assertEqual(file.attached_to_doctype, "Sales Invoice")
		self.assertEqual(evidence.evidence_attachment, file.file_url)
		self.assertEqual(frappe.db.count("GL Entry", {"voucher_no": invoice.name}), 3)
		self.assertEqual(
			frappe.db.get_value(
				"GL Entry",
				{"voucher_no": invoice.name, "account": self.tax_account, "is_cancelled": 0},
				"credit",
			),
			1550,
		)

	def test_invalid_evidence_rolls_back_invoice_ledger_and_file_link(self):
		self.reviews[0]["lines"][0]["amount"] = 1
		with self.assertRaises(frappe.ValidationError):
			self.create()
		self.assertFalse(frappe.db.exists("Sales Invoice", "_AU-OPEN-001"))
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": "_AU-OPEN-001"}))
		self.assertFalse(frappe.db.exists("AU GST Reporting Evidence", {"source_name": "_AU-OPEN-001"}))
		self.file.reload()
		self.assertFalse(self.file.attached_to_name)

	def test_later_row_failure_rolls_back_entire_batch(self):
		self.tool["invoices"].append({**self.tool["invoices"][0], "invoice_number": "_AU-OPEN-002"})
		self.reviews.append(deepcopy(self.reviews[0]))
		self.reviews[1]["invoice_number"] = "_AU-OPEN-002"
		self.reviews[1]["lines"][0]["amount"] = 1
		with self.assertRaises(frappe.ValidationError):
			self.create()
		for name in ("_AU-OPEN-001", "_AU-OPEN-002"):
			self.assertFalse(frappe.db.exists("Sales Invoice", name))

	def test_duplicate_retry_does_not_create_more_records(self):
		self.create()
		before = frappe.db.count("AU GST Reporting Evidence")
		with self.assertRaises(frappe.ValidationError):
			self.create()
		self.assertEqual(frappe.db.count("AU GST Reporting Evidence"), before)

	def test_import_suppresses_invoice_notifications(self):
		frappe.get_doc(
			dict(
				doctype="Notification",
				name="_Opening GST Email",
				subject="Migration invoice",
				document_type="Sales Invoice",
				event="Submit",
				channel="Email",
				enabled=1,
				message="Invoice submitted",
				recipients=[dict(receiver_by_document_field="owner")],
			)
		).insert()
		with patch("frappe.email.doctype.notification.notification.evaluate_alert") as alert:
			self.create()
			alert.assert_not_called()
		self.assertFalse(frappe.flags.mute_emails)
		self.assertFalse(frappe.flags.in_import)

	def test_missing_confirmation_or_role_cannot_import(self):
		with self.assertRaises(frappe.ValidationError):
			create_with_gst(self.tool, self.reviews)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			self.create()

	def test_file_permissions_are_checked_before_reading_content(self):
		from frappe.core.doctype.file.file import File

		with (
			patch.object(File, "check_permission", side_effect=frappe.PermissionError),
			patch.object(File, "get_content") as read,
		):
			with self.assertRaises(frappe.PermissionError):
				self.create()
			read.assert_not_called()
		self.assertFalse(frappe.db.exists("Sales Invoice", "_AU-OPEN-001"))

	def test_wrong_labels_disabled_company_and_foreign_currency_rejected(self):
		for change in ("label", "currency", "company"):
			if change == "label":
				self.reviews[0]["lines"][1]["bas_label"] = "1B"
			elif change == "currency":
				self.reviews[0]["lines"][1]["bas_label"] = "1A"
				self.tool["invoices"][0]["currency"] = "USD"
			else:
				self.tool["invoices"][0]["currency"] = "AUD"
				self.company.enable_australian_localisation = 0
				self.company.save()
			with self.assertRaises(frappe.ValidationError):
				self.create()
		self.assertFalse(frappe.db.exists("Sales Invoice", "_AU-OPEN-001"))

	def test_purchase_and_zero_tax_opening_use_native_payable(self):
		supplier = frappe.get_doc(
			dict(
				doctype="Supplier",
				supplier_name="_Opening GST Supplier",
				supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}),
				supplier_type="Company",
			)
		).insert()
		self.tool["invoice_type"] = "Purchase"
		self.tool["invoices"][0]["party"] = supplier.name
		self.reviews[0]["lines"] = [dict(bas_label="G11", amount=17050), dict(bas_label="1B", amount=0)]
		result = self.create()[0]
		invoice = frappe.get_doc("Purchase Invoice", result["invoice"])
		self.assertEqual(invoice.outstanding_amount, 17050)
		self.assertEqual(invoice.docstatus, 1)

	def test_shared_pdf_stays_on_original_invoice(self):
		first = self.create()[0]
		self.tool["invoices"][0]["invoice_number"] = "_AU-OPEN-002"
		self.reviews[0]["invoice_number"] = "_AU-OPEN-002"
		second = self.create()[0]
		self.assertNotEqual(first["attachment"], second["attachment"])
		self.assertEqual(
			frappe.db.get_value("File", first["attachment"], "attached_to_name"), first["invoice"]
		)
		self.assertEqual(
			frappe.db.get_value("File", second["attachment"], "attached_to_name"), second["invoice"]
		)

	def test_original_reference_blocks_duplicate_under_another_erp_name(self):
		first = self.create()[0]
		frappe.db.set_value(
			"AU GST Reporting Evidence", first["evidence"], "external_reference", "_AU-OPEN-002"
		)
		self.tool["invoices"][0]["invoice_number"] = "_AU-OPEN-002"
		self.reviews[0]["invoice_number"] = "_AU-OPEN-002"
		with self.assertRaises(frappe.ValidationError):
			self.create()
		self.assertFalse(frappe.db.exists("Sales Invoice", "_AU-OPEN-002"))

	def test_imported_tax_is_reported_only_when_cash_arrives(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		from erpnext_australian_localisation.gst.reporting import calculate_report

		invoice = self.create()[0]["invoice"]
		report = frappe.get_doc(
			dict(
				doctype="AU BAS Report",
				company=self.company.name,
				start_date="2026-07-01",
				end_date="2026-09-30",
				reporting_method="Simpler BAS reporting method",
			)
		)
		before, _ = calculate_report(report)
		self.assertTrue(before.valid)
		self.assertFalse(before.totals.get("1A"))
		bank = frappe.db.get_value(
			"Account", {"company": self.company.name, "is_group": 0, "account_type": "Cash"}
		)
		payment = get_payment_entry("Sales Invoice", invoice, bank_account=bank, bank_amount=17050)
		payment.posting_date = payment.reference_date = "2026-07-09"
		payment.reference_no = "SYNTHETIC-OPENING-RECEIPT"
		payment.insert().submit()
		after, _ = calculate_report(report)
		self.assertTrue(after.valid)
		self.assertEqual(after.totals["1A"], 1550)
		self.assertEqual(after.totals["G1"], 17050)

	def journal(self, value=1550):
		return (
			frappe.get_doc(
				dict(
					doctype="Journal Entry",
					company=self.company.name,
					posting_date="2026-07-01",
					voucher_type="Opening Entry",
					is_opening="Yes",
					accounts=[
						dict(account=self.tax_account, credit_in_account_currency=value),
						dict(
							account=self.tool["invoices"][0]["temporary_opening_account"],
							debit_in_account_currency=value,
						),
					],
				)
			)
			.insert()
			.submit()
		)

	def test_existing_opening_journal_prevents_duplicate_gst_import(self):
		self.journal()
		with self.assertRaisesRegex(frappe.ValidationError, "Opening GST journals already exist"):
			self.create()
		self.assertFalse(frappe.db.exists("Sales Invoice", "_AU-OPEN-001"))
		# Reproduce a gross-only native migration covered by that opening journal.
		with patch(
			"erpnext_australian_localisation.overrides.opening_invoice_creation_tool.add_opening_taxes",
			return_value=17050,
		):
			self.create()
		self.tool["invoices"][0]["invoice_number"] = "_AU-OPEN-002"
		self.reviews[0]["invoice_number"] = "_AU-OPEN-002"
		self.create()
		from erpnext_australian_localisation.gst.ledger_review import opening_review

		rows, issues = opening_review(self.company.name, "2026-09-30")
		self.assertFalse(issues)
		self.assertEqual(rows[0]["opening_gl"], 3100)
		self.assertEqual(rows[0]["difference"], 0)

	def test_prior_attribution_and_wrong_accounts_cannot_be_reposted(self):
		line = self.reviews[0]["lines"][1]
		line["previously_attributed_amount"] = 1550
		with self.assertRaisesRegex(frappe.ValidationError, "Previously reported"):
			self.create()
		line["previously_attributed_amount"] = 0
		line["account"] = self.company.default_income_account
		with self.assertRaisesRegex(frappe.ValidationError, "balance-sheet Tax"):
			self.create()
		line["account"] = None
		with self.assertRaisesRegex(frappe.ValidationError, "Choose a GST ledger"):
			self.create()

	def test_partial_cash_cancel_and_non_cash_keep_same_gst_ledger(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		from erpnext_australian_localisation.gst.ledger_review import review_report
		from erpnext_australian_localisation.gst.reporting import calculate_report

		invoice = self.create()[0]["invoice"]
		report = frappe.get_doc(
			dict(
				doctype="AU BAS Report",
				company=self.company.name,
				start_date="2026-07-01",
				end_date="2026-09-30",
				reporting_method="Full reporting method",
			)
		).insert()
		bank = frappe.db.get_value(
			"Account", {"company": self.company.name, "account_type": "Cash", "is_group": 0}
		)
		payment = get_payment_entry("Sales Invoice", invoice, bank_account=bank, bank_amount=8525)
		payment.posting_date = payment.reference_date = "2026-07-09"
		payment.reference_no = "SYNTHETIC-PARTIAL"
		payment.paid_amount = payment.received_amount = payment.references[0].allocated_amount = 8525
		payment.insert().submit()
		for method in ("Full reporting method", "Simpler BAS reporting method"):
			report.reporting_method = method
			result, _ = calculate_report(report)
			self.assertTrue(result.valid)
			self.assertEqual(result.totals["1A"], 775)
		review = review_report(report.name)
		self.assertEqual(review["closing_balance"], 1550)
		self.assertEqual(review["bas_gst"], 775)
		payment.cancel()
		self.assertFalse(calculate_report(report)[0].totals.get("1A"))
		settings = frappe.get_doc("AU Localisation Settings")
		settings.gst_basis_periods[0].effective_from = "2026-04-01"
		settings.append(
			"gst_basis_periods",
			dict(company=self.company.name, effective_from="2026-07-01", gst_basis="Non-cash"),
		)
		settings.save()
		self.assertEqual(calculate_report(report)[0].totals["1A"], 1550)
		self.assertEqual(review_report(report.name)["closing_balance"], 1550)

	def test_purchase_gst_posts_debit_and_claims_only_on_payment(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		from erpnext_australian_localisation.gst.reporting import calculate_report

		supplier = frappe.get_doc(
			dict(
				doctype="Supplier",
				supplier_name="_Opening Tax Supplier",
				supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}),
				supplier_type="Company",
			)
		).insert()
		self.tool["invoice_type"] = "Purchase"
		self.tool["invoices"][0]["party"] = supplier.name
		account = frappe.db.get_value(
			"AU Simpler BAS Report Setup", {"company": self.company.name}, "account_1b"
		)
		self.reviews[0]["lines"] = [
			dict(bas_label="G11", amount=17050),
			dict(bas_label="1B", amount=1550, account=account),
		]
		invoice = self.create()[0]["invoice"]
		self.assertEqual(
			frappe.db.get_value("GL Entry", {"voucher_no": invoice, "account": account}, "debit"), 1550
		)
		report = frappe.get_doc(
			dict(
				doctype="AU BAS Report",
				company=self.company.name,
				start_date="2026-07-01",
				end_date="2026-09-30",
				reporting_method="Full reporting method",
			)
		)
		self.assertFalse(calculate_report(report)[0].totals.get("1B"))
		bank = frappe.db.get_value(
			"Account", {"company": self.company.name, "account_type": "Cash", "is_group": 0}
		)
		payment = get_payment_entry("Purchase Invoice", invoice, bank_account=bank, bank_amount=17050)
		payment.posting_date = payment.reference_date = "2026-07-09"
		payment.reference_no = "SYNTHETIC-PURCHASE"
		payment.insert().submit()
		self.assertEqual(calculate_report(report)[0].totals["1B"], 1550)
