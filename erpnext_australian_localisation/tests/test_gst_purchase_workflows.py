"""Native purchase invoices, payments and non-creditable GST journeys."""

from decimal import Decimal

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note
from frappe.tests import IntegrationTestCase

from erpnext_australian_localisation.gst.reporting import calculate_report


class TestGSTPurchaseWorkflows(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("gst_purchase_workflow")
		self.addCleanup(self.rollback)
		self.company = frappe.get_doc("Company", "_Test AU Company")
		self.company.enable_australian_localisation = 1
		self.company.save()
		self.supplier = frappe.get_doc(
			dict(
				doctype="Supplier",
				supplier_name="_GST Purchase Supplier",
				supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}),
				supplier_type="Company",
				country="Australia",
			)
		).insert()
		self.item = frappe.get_doc(
			dict(
				doctype="Item",
				item_code="_GST Purchase Service",
				item_group="Services",
				stock_uom="Hour",
				is_stock_item=0,
			)
		).insert()
		self.template = frappe.db.get_value(
			"Purchase Taxes and Charges Template",
			{"company": self.company.name, "title": "AU Non Capital Purchase - GST"},
		)
		self.bank = frappe.db.get_value(
			"Account", {"company": self.company.name, "account_type": "Cash", "is_group": 0}
		)
		self.assertTrue(self.template)
		self.gst_account = (
			frappe.get_doc("Purchase Taxes and Charges Template", self.template).taxes[0].account_head
		)
		setup = frappe.get_doc("AU Simpler BAS Report Setup", self.company.name)
		setup.account_1b = self.gst_account
		setup.save()
		self.private_account = (
			frappe.get_doc(
				dict(
					doctype="Account",
					account_name="_GST Noncreditable Cost",
					company=self.company.name,
					parent_account=frappe.db.get_value(
						"Account", {"company": self.company.name, "root_type": "Expense", "is_group": 1}
					),
				)
			)
			.insert()
			.name
		)
		self.set_basis("Cash")

	def rollback(self):
		frappe.db.rollback(save_point="gst_purchase_workflow")
		frappe.clear_cache()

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

	def invoice(self, private=False, input_taxed=False, mixed=False, submit=True):
		invoice = frappe.get_doc(
			dict(
				doctype="Purchase Invoice",
				company=self.company.name,
				supplier=self.supplier.name,
				posting_date="2026-06-01",
				set_posting_time=1,
				due_date="2026-06-01",
				bill_no="GST-SYNTHETIC",
				disable_rounded_total=1,
				taxes_and_charges=self.template,
				items=[
					dict(
						item_code=self.item.name,
						qty=1,
						rate=100,
						expense_account=self.private_account
						if private or input_taxed
						else self.company.default_expense_account,
						cost_center=self.company.cost_center,
						private_use=int(private),
						input_taxed=int(input_taxed),
					)
				],
			)
		)
		if mixed:
			invoice.append(
				"items",
				dict(
					item_code=self.item.name,
					qty=1,
					rate=100,
					expense_account=self.company.default_expense_account,
					cost_center=self.company.cost_center,
				),
			)
		invoice.append_taxes_from_master()
		invoice.insert()
		return invoice.submit() if submit else invoice

	def payment(self, invoice, value):
		payment = get_payment_entry(
			"Purchase Invoice", invoice.name, bank_account=self.bank, bank_amount=value
		)
		payment.posting_date = "2026-08-07"
		payment.reference_no = "GST-SYNTHETIC"
		payment.reference_date = payment.posting_date
		payment.paid_amount = payment.received_amount = value
		payment.references[0].allocated_amount = value
		return payment.insert().submit()

	def report(self, start="2026-07-01", end="2026-09-30"):
		result, _ = calculate_report(
			frappe._dict(company=self.company.name, start_date=start, end_date=end, docstatus=0)
		)
		self.assertTrue(result.valid, result.diagnostics)
		return result

	def test_purchase_partial_payment_uses_payment_date_and_real_tax(self):
		invoice = self.invoice()
		self.payment(invoice, 55)
		self.assertEqual(self.report().totals, {"G11": Decimal("55"), "1B": Decimal("5")})
		self.set_basis("Non-cash")
		self.assertEqual(self.report().totals, {})

	def test_private_purchase_has_no_gst_asset_or_bas_credit(self):
		invoice = self.invoice(private=True)
		self.payment(invoice, 110)
		result = self.report()
		self.assertEqual(result.totals.get("1B", 0), 0)
		self.assertEqual(invoice.grand_total, 110)
		self.assertEqual(self.postings(invoice).get(self.gst_account, 0), 0)
		self.assertEqual(self.postings(invoice)[self.private_account], 110)
		self.assertEqual(result.totals, {"G11": Decimal("110"), "G15": Decimal("110")})

	def postings(self, invoice):
		result = {}
		for row in frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Purchase Invoice", "voucher_no": invoice.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		):
			result[row.account] = (
				result.get(row.account, Decimal(0)) + Decimal(str(row.debit)) - Decimal(str(row.credit))
			)
		return {account: value for account, value in result.items() if value}

	def test_mixed_use_preserves_supplier_total_and_only_business_gst(self):
		invoice = self.invoice(private=True, mixed=True)
		self.assertEqual(invoice.grand_total, 220)
		self.assertEqual(
			self.postings(invoice),
			{
				self.private_account: Decimal(110),
				self.company.default_expense_account: Decimal(100),
				self.gst_account: Decimal(10),
				invoice.credit_to: Decimal(-220),
			},
		)
		self.payment(invoice, 110)
		self.assertEqual(self.report().totals, {"G11": Decimal(110), "G15": Decimal(55), "1B": Decimal(5)})
		self.set_basis("Non-cash")
		self.assertEqual(
			self.report("2026-04-01", "2026-06-30").totals,
			{"G11": Decimal(220), "G15": Decimal(110), "1B": Decimal(10)},
		)

	def test_input_taxed_cost_and_return_reverse_ledger_and_bas(self):
		invoice = self.invoice(input_taxed=True)
		self.assertEqual(self.postings(invoice).get(self.gst_account, 0), 0)
		self.assertEqual(self.postings(invoice)[self.private_account], 110)
		self.set_basis("Non-cash")
		self.assertEqual(
			self.report("2026-04-01", "2026-06-30").totals, {"G11": Decimal(110), "G13": Decimal(110)}
		)
		credit = make_debit_note(invoice.name)
		credit.posting_date = "2026-08-10"
		credit.items[0].qty = -0.5
		credit.insert().submit()
		self.assertEqual(credit.grand_total, -55)
		self.assertEqual(
			self.postings(credit), {self.private_account: Decimal(-55), credit.credit_to: Decimal(55)}
		)
		self.assertEqual(self.report().totals, {"G11": Decimal(-55), "G13": Decimal(-55)})
		credit.cancel()
		self.assertEqual(self.report().totals, {})

	def test_private_stock_requires_reviewed_valuation(self):
		invoice = self.invoice(private=True, submit=False)
		frappe.db.set_value("Item", self.item.name, "is_stock_item", 1)
		frappe.clear_document_cache("Item", self.item.name)
		with self.assertRaisesRegex(frappe.ValidationError, "reviewed valuation"):
			invoice.submit()
		self.assertFalse(self.postings(invoice))

	def test_company_opt_out_leaves_native_gst_posting(self):
		self.company.enable_australian_localisation = 0
		self.company.save()
		invoice = self.invoice(private=True)
		self.assertEqual(invoice.grand_total, 110)
		self.assertEqual(self.postings(invoice)[self.gst_account], 10)
		self.assertEqual(self.postings(invoice)[self.private_account], 100)

	def test_conflicting_private_and_input_taxed_flags_rejected(self):
		with self.assertRaisesRegex(frappe.ValidationError, "not both"):
			self.invoice(private=True, input_taxed=True)

	def test_manual_tax_rows_use_same_private_classification_as_ledger(self):
		invoice = self.invoice(private=True, submit=False)
		invoice.taxes_and_charges = None
		invoice.items[0].au_tax_code = "AUPNCASGT"
		invoice.submit()
		self.assertEqual(invoice.items[0].au_tax_code, "AUPPVTUSE")
		self.payment(invoice, 110)
		self.assertEqual(self.postings(invoice).get(self.gst_account, 0), 0)
		self.assertEqual(self.report().totals.get("1B", 0), 0)

	def test_repost_and_return_cannot_rewrite_legacy_private_gst(self):
		self.company.enable_australian_localisation = 0
		self.company.save()
		invoice = self.invoice(private=True)
		self.company.enable_australian_localisation = 1
		self.company.save()
		original = self.postings(invoice)
		with self.assertRaisesRegex(frappe.ValidationError, "Reposting"):
			frappe.get_doc("Purchase Invoice", invoice.name).get_gl_entries()
		self.assertEqual(self.postings(invoice), original)
		credit = make_debit_note(invoice.name)
		credit.posting_date = "2026-08-10"
		credit.insert()
		with self.assertRaisesRegex(frappe.ValidationError, "original invoice"):
			credit.submit()
		self.assertFalse(self.postings(credit))

	def test_foreign_currency_noncreditable_gst_requires_allocation_review(self):
		invoice = self.invoice(private=True, submit=False)
		invoice.credit_to = (
			frappe.get_doc(
				dict(
					doctype="Account",
					account_name="_GST USD Supplier",
					company=self.company.name,
					parent_account=frappe.db.get_value(
						"Account", {"company": self.company.name, "root_type": "Liability", "is_group": 1}
					),
					account_type="Payable",
					account_currency="USD",
				)
			)
			.insert()
			.name
		)
		invoice.party_account_currency = "USD"
		invoice.currency = "USD"
		invoice.conversion_rate = 1.3
		with self.assertRaisesRegex(frappe.ValidationError, "reviewed currency allocation"):
			invoice.submit()

	def test_zero_net_tax_preserves_nonzero_private_and_business_shares(self):
		frappe.db.set_single_value("Buying Settings", "allow_negative_rates_for_items", 1)
		invoice = self.invoice(private=True, mixed=True, submit=False)
		invoice.items[1].rate = -100
		exempt = frappe.db.get_value(
			"Item Tax Template", {"company": self.company.name, "title": "GST Exempt Purchase"}
		)
		self.assertTrue(exempt)
		invoice.append(
			"items",
			dict(
				item_code=self.item.name,
				qty=1,
				rate=100,
				item_tax_template=exempt,
				expense_account=self.company.default_expense_account,
				cost_center=self.company.cost_center,
			),
		)
		invoice.submit()
		self.assertEqual(invoice.grand_total, 100)
		self.assertEqual(self.postings(invoice)[self.private_account], 110)
		self.assertEqual(self.postings(invoice)[self.gst_account], -10)
		self.payment(invoice, 100)
		self.assertEqual(
			self.report().totals,
			{"G11": Decimal(100), "G15": Decimal(110), "G14": Decimal(100), "1B": Decimal(-10)},
		)

	def test_return_cannot_change_original_gst_eligibility(self):
		for private in (False, True):
			invoice = self.invoice(private=private)
			credit = make_debit_note(invoice.name)
			credit.posting_date = "2026-08-10"
			credit.items[0].private_use = int(not private)
			credit.insert()
			with self.assertRaisesRegex(frappe.ValidationError, "original item's GST eligibility"):
				credit.submit()
			self.assertFalse(self.postings(credit))
