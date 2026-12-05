"""Mixed service/disbursement invoices must retain debt without inflating BAS sales."""

from dataclasses import replace
from decimal import Decimal as D
from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe

from erpnext_australian_localisation.gst.disbursements import OUTSIDE_BAS_CODE, exclusion_error
from erpnext_australian_localisation.gst.engine import calculate
from erpnext_australian_localisation.gst.invoice_sources import InvoiceSources
from erpnext_australian_localisation.gst.models import BasisPeriod, Settlement
from erpnext_australian_localisation.overrides.invoices import (
	generate_bas_labels,
	update_tax_code_for_tax,
)


class TestDisbursements(TestCase):
	def invoice(self):
		return frappe._dict(
			doctype="Sales Invoice",
			name="MIXED",
			posting_date="2026-07-05",
			base_grand_total=19409.20,
			grand_total=19409.20,
			party_account_currency="AUD",
			currency="AUD",
			conversion_rate=1,
			items=[
				frappe._dict(
					name="SERVICE",
					idx=1,
					au_tax_code="AUSGST",
					income_account="Services",
					base_net_amount=15500,
				)
			],
			taxes=[
				frappe._dict(
					name="GST",
					idx=1,
					au_tax_code="AUSGST",
					account_head="GST",
					base_tax_amount_after_discount_amount=1550,
				),
				frappe._dict(
					name="AGENCY",
					idx=2,
					au_tax_code=OUTSIDE_BAS_CODE,
					account_head="Clearing",
					charge_type="Actual",
					base_tax_amount_after_discount_amount=2359.20,
				),
			],
		)

	def account(self, doctype, account, fields, **kwargs):
		if isinstance(fields, list):
			return frappe._dict(root_type="Asset", account_type="")
		return "Tax" if account == "GST" else ""

	def source(self, invoice=None):
		labels = [
			frappe._dict(
				tax_management=management,
				tax_allocation="Collected Sales",
				tax_code="AUSGST",
				bas_label=label,
			)
			for management, label in [("Subjected", "G1"), ("Tax Account", "G1"), ("Tax Account", "1A")]
		]
		with (
			patch("frappe.get_all", return_value=labels),
			patch("frappe.get_cached_value", side_effect=self.account),
		):
			reader = InvoiceSources()
			source = reader.source(invoice or self.invoice())
		return source, reader.diagnostics

	def test_native_gross_retained_but_disbursement_not_in_bas_components(self):
		source, diagnostics = self.source()
		self.assertEqual(source.gross, D("19409.2"))
		self.assertEqual(sum(c.amount for c in source.components if c.label == "G1"), D("17050"))
		self.assertEqual(sum(c.amount for c in source.components if c.label == "1A"), D("1550"))
		self.assertFalse(diagnostics)

	def test_cash_partial_and_final_payments_and_non_cash(self):
		source, _ = self.source()
		source = replace(
			source,
			settlements=(
				Settlement("2026-08-21", D("5000"), "Payment Entry", "P1"),
				Settlement("2026-09-09", D("5000"), "Payment Entry", "P2"),
				Settlement("2026-10-09", D("9409.20"), "Payment Entry", "P3"),
			),
		)
		q1 = calculate([source], [BasisPeriod("2026-07-01", "Cash")], "2026-07-01", "2026-09-30")
		q2 = calculate([source], [BasisPeriod("2026-07-01", "Cash")], "2026-10-01", "2026-12-31")
		self.assertTrue(q1.valid and q2.valid)
		self.assertEqual(q1.totals["1A"], (D("1550") * D("10000") / D("19409.20")).quantize(D("0.01")))
		self.assertEqual(q1.totals["G1"] + q2.totals["G1"], D("17050"))
		self.assertEqual(q1.totals["1A"] + q2.totals["1A"], D("1550"))
		non_cash = calculate([source], [BasisPeriod("2026-07-01", "Non-cash")], "2026-07-01", "2026-09-30")
		self.assertEqual(non_cash.totals, {"G1": D("17050"), "1A": D("1550")})

	def test_submit_preserves_explicit_code_and_legacy_tracking_excludes_it(self):
		row = self.invoice().taxes[1]
		with patch("frappe.get_cached_value", side_effect=self.account), patch("frappe.db", new=MagicMock()) as database:
			update_tax_code_for_tax(row, "Sales GST")
			database.get_value.assert_not_called()
		self.assertEqual(row.au_tax_code, OUTSIDE_BAS_CODE)
		with patch("frappe.get_all") as labels:
			self.assertEqual(
				generate_bas_labels(
					"Subjected", "Collected Sales", OUTSIDE_BAS_CODE, "Clearing", 2359.20, "gst_pay_amount"
				),
				[],
			)
			labels.assert_not_called()

	def test_tax_or_income_accounts_cannot_be_hidden_as_disbursements(self):
		for root, kind in [("Income", ""), ("Liability", "Tax"), ("Asset", "Receivable")]:
			with (
				self.subTest(root=root, kind=kind),
				patch(
					"frappe.get_cached_value", return_value=frappe._dict(root_type=root, account_type=kind)
				),
			):
				self.assertIsNotNone(exclusion_error(self.invoice().taxes[1]))
		with (
			patch("frappe.get_all", return_value=[]),
			patch("frappe.get_cached_value", return_value=frappe._dict(root_type="Income", account_type="")),
		):
			reader = InvoiceSources()
			doc = self.invoice()
			doc.items = []
			doc.taxes = [doc.taxes[1]]
			reader.source(doc)
			self.assertEqual(reader.diagnostics[0].code, "invalid_outside_bas_charge")

	def test_unknown_classification_is_still_blocking(self):
		doc = self.invoice()
		doc.taxes[1].au_tax_code = "UNKNOWN"
		_, diagnostics = self.source(doc)
		self.assertEqual(diagnostics[0].code, "missing_tax_classification")
