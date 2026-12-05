"""Pure regression tests: no Frappe site or database required."""

import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from erpnext_australian_localisation.gst.engine import calculate
from erpnext_australian_localisation.gst.models import BasisPeriod, Component, Evidence, Settlement, Source


def source(name="INV-1", gross="1100", tax="100", when="2026-06-01", payments=(), **kwargs):
	return Source(
		"Sales Invoice",
		name,
		when,
		D(gross),
		(Component("G1", D(gross)), Component("1A", D(tax))),
		tuple(payments),
		**kwargs,
	)


def payment(when, amount, name="PAY-1", reference="1"):
	return Settlement(when, D(amount), "Payment Entry", name, reference)


class TestGSTEngine(unittest.TestCase):
	def calculate(self, sources, basis="Cash", start="2026-07-01", end="2026-09-30", **kwargs):
		periods = [BasisPeriod("2020-01-01", basis)] if isinstance(basis, str) else basis
		return calculate(sources, periods, start, end, **kwargs)

	def test_unpaid_cash_invoice_has_no_tax(self):
		result = self.calculate([source()])
		self.assertTrue(result.valid)
		self.assertEqual(result.totals, {})

	def test_june_invoice_august_payment_differs_by_basis(self):
		invoice = source(payments=[payment("2026-08-07", "1100")])
		self.assertEqual(self.calculate([invoice]).totals["1A"], D("100"))
		self.assertEqual(self.calculate([invoice], "Non-cash").totals, {})

	def test_partial_payments_across_quarters(self):
		invoice = source(payments=[payment("2026-08-01", "440"), payment("2026-10-01", "660", "PAY-2")])
		self.assertEqual(self.calculate([invoice]).totals["1A"], D("40"))
		self.assertEqual(
			self.calculate([invoice], start="2026-10-01", end="2026-12-31").totals["1A"], D("60")
		)

	def test_lidco_unpaid_price_reduction_does_not_create_cash_refund(self):
		invoice = source(gross="17050", tax="1550", payments=[payment("2026-08-07", "12050")])
		credit = source("CREDIT-1", "-5000", "-454.55", "2026-08-07")
		result = self.calculate([invoice, credit])
		self.assertTrue(result.valid)
		self.assertEqual(result.totals, {"1A": D("1095.45"), "G1": D("12050")})

	def test_paid_refund_recognises_credit_on_refund_date(self):
		invoice = source(payments=[payment("2026-06-10", "1100")])
		credit = source("CREDIT-1", "-550", "-50", "2026-07-01", [payment("2026-08-01", "-550", "REFUND-1")])
		result = self.calculate([invoice, credit])
		self.assertEqual(result.totals, {"G1": D("-550"), "1A": D("-50")})

	def test_noncash_recognises_advance_before_invoice(self):
		invoice = source(when="2026-10-01", payments=[payment("2026-08-01", "110")])
		self.assertEqual(self.calculate([invoice], "Non-cash").totals["1A"], D("100"))
		self.assertEqual(self.calculate([invoice]).totals["1A"], D("10"))
		self.assertEqual(self.calculate([invoice], "Non-cash", "2026-10-01", "2026-12-31").totals, {})

	def test_cash_to_noncash_brings_in_unattributed_balance_once(self):
		invoice = source(payments=[payment("2026-06-10", "440"), payment("2026-11-01", "660", "PAY-2")])
		periods = [BasisPeriod("2020-01-01", "Cash"), BasisPeriod("2026-07-01", "Non-cash")]
		result = self.calculate([invoice], periods)
		self.assertEqual(result.totals["1A"], D("60"))
		self.assertEqual({line.reason for line in result.details}, {"Basis transition"})
		self.assertEqual(self.calculate([invoice], periods, "2026-10-01", "2026-12-31").totals, {})

	def test_noncash_to_cash_does_not_tax_old_receipt_again(self):
		invoice = source(payments=[payment("2026-08-01", "1100")])
		periods = [BasisPeriod("2020-01-01", "Non-cash"), BasisPeriod("2026-07-01", "Cash")]
		self.assertEqual(self.calculate([invoice], periods).totals, {})

	def test_opening_cash_balance_with_reviewed_tax(self):
		invoice = source(when="2026-07-01", payments=[payment("2026-08-01", "1100")], opening=True)
		self.assertEqual(self.calculate([invoice]).totals["1A"], D("100"))

	def test_opening_noncash_baseline_prevents_duplicate_tax(self):
		invoice = source(when="2026-07-01", payments=[payment("2026-08-01", "1100")], opening=True)
		invoice = replace(invoice, prior_attributed=invoice.components)
		result = self.calculate([invoice], "Non-cash")
		self.assertTrue(result.valid)
		self.assertEqual(result.totals, {})

	def test_opening_noncash_without_prior_attribution_is_incomplete(self):
		result = self.calculate([source(when="2026-07-01", opening=True)], "Non-cash")
		self.assertFalse(result.valid)
		self.assertEqual(result.diagnostics[0].code, "incomplete_noncash_opening")

	def test_original_gross_opening_can_carry_prior_cash_settlement(self):
		invoice = source(
			when="2026-07-01",
			payments=[payment("2026-08-01", "660")],
			opening=True,
			prior_attributed=(Component("G1", D("440")), Component("1A", D("40"))),
			prior_settled=D("440"),
		)
		self.assertEqual(self.calculate([invoice]).totals["1A"], D("60"))

	def test_unclaimed_opening_purchase_tax_requires_dated_claim_evidence(self):
		purchase = Source(
			"Purchase Invoice",
			"OLD-BILL",
			"2026-07-01",
			D("1100"),
			(Component("G11", D("1100")), Component("1B", D("100"))),
			(payment("2026-08-01", "1100"),),
			opening=True,
			prior_attributed=(Component("G11", D("1100")), Component("1B", D("25"))),
		)
		unclaimed = self.calculate([purchase], "Non-cash")
		self.assertTrue(unclaimed.valid, unclaimed.diagnostics)
		self.assertEqual(unclaimed.totals, {})
		claim = Evidence(
			"LATER-CLAIM",
			"2026-09-30",
			(Component("1B", D("75")),),
			"Reviewed claim of previously unclaimed purchase GST",
			source_doctype=purchase.doctype,
			source_name=purchase.name,
		)
		claimed = self.calculate([purchase], "Non-cash", evidence=[claim])
		self.assertEqual(claimed.totals, {"1B": D("75")})

	def test_rounding_uses_cumulative_paid_ratio(self):
		invoice = source(
			gross="3",
			tax="1",
			payments=[
				payment("2026-07-01", "1", "P1"),
				payment("2026-08-01", "1", "P2"),
				payment("2026-09-01", "1", "P3"),
			],
		)
		result = self.calculate([invoice])
		self.assertEqual(
			[line.amount for line in result.details if line.label == "1A"], [D("0.33"), D("0.34"), D("0.33")]
		)
		self.assertEqual(result.totals["1A"], D("1"))

	def test_mixed_tax_supply_uses_components_not_payment_divided_by_eleven(self):
		invoice = source(gross="220", tax="10", payments=[payment("2026-08-01", "110")])
		self.assertEqual(self.calculate([invoice]).totals["1A"], D("5"))

	def test_label_rounding_preserves_gross_receipt_across_accounts(self):
		invoice = Source(
			"Sales Invoice",
			"SPLIT-1",
			"2026-06-01",
			D("3"),
			(Component("G1", D("1"), "A"), Component("G1", D("1"), "B"), Component("G1", D("1"), "C")),
			(payment("2026-08-01", "1"),),
		)
		result = self.calculate([invoice])
		self.assertEqual(result.totals["G1"], D("1"))
		self.assertEqual(sorted(line.amount for line in result.details), [D("0.33"), D("0.33"), D("0.34")])

	def test_small_payments_can_redistribute_rounding_without_changing_label_total(self):
		invoice = Source(
			"Sales Invoice",
			"SMALL-1",
			"2026-06-01",
			D("3"),
			(Component("G1", D("1"), "A"), Component("G1", D("1"), "B"), Component("G1", D("1"), "C")),
			(payment("2026-08-01", "0.01", "P1"), payment("2026-08-02", "0.01", "P2")),
		)
		result = self.calculate([invoice])
		self.assertEqual(result.totals["G1"], D("0.02"))

	def test_purchase_uses_same_attribution_and_label(self):
		purchase = Source(
			"Purchase Invoice",
			"BILL-1",
			"2026-06-01",
			D("1100"),
			(Component("G11", D("1100")), Component("1B", D("100"))),
			(payment("2026-08-01", "550"),),
		)
		self.assertEqual(self.calculate([purchase]).totals, {"G11": D("550"), "1B": D("50")})

	def test_foreign_currency_ratio_preserves_aud_tax_and_provenance(self):
		invoice = Source(
			"Sales Invoice",
			"USD-1",
			"2026-06-01",
			D("1100"),
			(Component("G1", D("1650")), Component("1A", D("150"))),
			(payment("2026-08-01", "550"),),
			currency="USD",
			conversion_rate=D("1.5"),
		)
		result = self.calculate([invoice])
		self.assertEqual(result.totals, {"G1": D("825"), "1A": D("75")})
		self.assertEqual({line.source_currency for line in result.details}, {"USD"})
		self.assertEqual({line.allocated_amount for line in result.details}, {D("550")})
		self.assertEqual({line.conversion_rate for line in result.details}, {D("1.5")})

	def test_import_and_transition_adjustments_are_explicit_aud_events(self):
		evidence = [
			Evidence("IMPORT-1", "2026-08-01", (Component("1B", D("200")),), "Import GST"),
			Evidence("ADJUST-1", "2026-08-02", (Component("1A", D("-50")),), "Transition bad debt"),
		]
		for basis in ("Cash", "Non-cash"):
			result = self.calculate([], basis, evidence=evidence)
			self.assertEqual(result.totals, {"1B": D("200"), "1A": D("-50")})
			self.assertEqual({line.evidence for line in result.details}, {"IMPORT-1", "ADJUST-1"})

	def test_replay_and_order_do_not_change_fingerprint_or_lines(self):
		one = source("ONE", payments=[payment("2026-08-01", "1100")])
		two = source("TWO", payments=[payment("2026-09-01", "550", "P2")])
		first, second = self.calculate([one, two]), self.calculate([two, one])
		self.assertEqual(first.input_fingerprint, second.input_fingerprint)
		self.assertEqual(first.details, second.details)
		self.assertEqual(len({line.key for line in first.details}), len(first.details))

	def test_future_basis_or_settlement_does_not_change_historical_fingerprint(self):
		invoice = source(payments=[payment("2026-08-01", "550")])
		before = self.calculate([invoice])
		later = replace(invoice, settlements=(*invoice.settlements, payment("2026-10-01", "550", "P2")))
		periods = [BasisPeriod("2020-01-01", "Cash"), BasisPeriod("2026-10-01", "Non-cash")]
		after = self.calculate([later], periods)
		self.assertEqual(before.input_fingerprint, after.input_fingerprint)
		self.assertEqual(before.details, after.details)

	def test_equivalent_types_and_component_order_have_same_fingerprint(self):
		invoice = source(payments=[payment("2026-08-01", "550")])
		other = replace(
			invoice,
			date=date(2026, 6, 1),
			gross=1100.0,
			components=tuple(replace(row, amount=float(row.amount)) for row in reversed(invoice.components)),
			settlements=(replace(invoice.settlements[0], date=date(2026, 8, 1), amount=550.0),),
		)
		self.assertEqual(
			self.calculate([invoice]).input_fingerprint, self.calculate([other]).input_fingerprint
		)

	def test_opening_evidence_reference_survives_attribution(self):
		invoice = source(
			when="2026-07-01", opening=True, evidence="EVIDENCE-1", payments=[payment("2026-08-01", "1100")]
		)
		result = self.calculate([invoice])
		self.assertEqual({line.evidence for line in result.details}, {"EVIDENCE-1"})

	def mixed_invoice(self, payments=()):
		return Source(
			"Sales Invoice",
			"MIXED",
			"2026-06-01",
			D("210"),
			(Component("G1", D("210")), Component("G3", D("100")), Component("1A", D("10"))),
			tuple(payments),
		)

	def test_unpaid_gst_free_credit_keeps_remaining_taxable_supply_gst(self):
		invoice = self.mixed_invoice([payment("2026-08-01", "110")])
		credit = Source(
			"Sales Invoice",
			"FREE-CREDIT",
			"2026-07-01",
			D("-100"),
			(Component("G1", D("-100")), Component("G3", D("-100"))),
			return_against=invoice.name,
		)
		result = self.calculate([invoice, credit])
		self.assertTrue(result.valid, result.diagnostics)
		self.assertEqual(result.totals, {"G1": D("110"), "1A": D("10")})

	def test_unpaid_taxable_credit_leaves_zero_gst_on_free_supply(self):
		invoice = self.mixed_invoice([payment("2026-08-01", "100")])
		credit = Source(
			"Sales Invoice",
			"TAX-CREDIT",
			"2026-07-01",
			D("-110"),
			(Component("G1", D("-110")), Component("1A", D("-10"))),
			return_against=invoice.name,
		)
		result = self.calculate([invoice, credit])
		self.assertTrue(result.valid, result.diagnostics)
		self.assertEqual(result.totals, {"G1": D("100"), "G3": D("100")})

	def test_partial_payment_before_selective_credit_preserves_old_period(self):
		invoice = self.mixed_invoice([payment("2026-06-10", "100"), payment("2026-08-01", "10", "P2")])
		credit = Source(
			"Sales Invoice",
			"FREE-CREDIT",
			"2026-07-01",
			D("-100"),
			(Component("G1", D("-100")), Component("G3", D("-100"))),
			return_against=invoice.name,
		)
		previous = self.calculate([invoice, credit], start="2026-04-01", end="2026-06-30")
		current = self.calculate([invoice, credit])
		self.assertEqual(previous.totals["1A"], D("4.76"))
		self.assertEqual(current.totals["1A"], D("5.24"))
		self.assertEqual(current.totals["G1"], D("10"))

	def test_uniform_partial_credit_refund_is_payment_timed(self):
		invoice = source(payments=[payment("2026-06-10", "900")])
		credit = source(
			"REFUND",
			"-550",
			"-50",
			"2026-07-01",
			[payment("2026-08-01", "-175", "R1"), payment("2026-10-01", "-175", "R2")],
			return_against=invoice.name,
		)
		current = self.calculate([invoice, credit])
		following = self.calculate([invoice, credit], start="2026-10-01", end="2026-12-31")
		self.assertTrue(current.valid, current.diagnostics)
		self.assertEqual(current.totals["1A"], D("-15.91"))
		self.assertEqual(following.totals["1A"], D("-15.91"))

	def test_old_noncash_invoice_unpaid_credit_after_switch_to_cash(self):
		invoice = source(payments=[payment("2026-08-01", "550")])
		credit = source("CREDIT", "-550", "-50", "2026-07-01", return_against=invoice.name)
		periods = [BasisPeriod("2020-01-01", "Non-cash"), BasisPeriod("2026-07-01", "Cash")]
		result = self.calculate([invoice, credit], periods)
		self.assertTrue(result.valid, result.diagnostics)
		self.assertEqual(result.totals, {"G1": D("-550"), "1A": D("-50")})

	def test_cash_to_noncash_releases_pending_refund_adjustment_once(self):
		invoice = source(payments=[payment("2026-06-10", "1100")])
		credit = source(
			"CREDIT",
			"-550",
			"-50",
			"2026-06-20",
			[payment("2026-08-01", "-550", "R1")],
			return_against=invoice.name,
		)
		periods = [BasisPeriod("2020-01-01", "Cash"), BasisPeriod("2026-07-01", "Non-cash")]
		result = self.calculate([invoice, credit], periods)
		self.assertEqual(result.totals["1A"], D("-50"))
		self.assertEqual({line.date for line in result.details}, {date(2026, 7, 1)})

	def test_partial_refunds_after_transition_do_not_reverse_tax_already_released(self):
		invoice = source(payments=[payment("2026-06-10", "1100")])
		credit = source(
			"CREDIT",
			"-550",
			"-50",
			"2026-06-20",
			[payment("2026-08-01", "-275", "R1"), payment("2026-10-01", "-275", "R2")],
			return_against=invoice.name,
		)
		periods = [BasisPeriod("2020-01-01", "Cash"), BasisPeriod("2026-07-01", "Non-cash")]
		current = self.calculate([invoice, credit], periods)
		following = self.calculate([invoice, credit], periods, "2026-10-01", "2026-12-31")
		self.assertEqual(current.totals["1A"], D("-50"))
		self.assertEqual({line.date for line in current.details}, {date(2026, 7, 1)})
		self.assertEqual(following.totals, {})

	def test_reviewed_period_override_resolves_only_its_complex_group(self):
		invoice = self.mixed_invoice([payment("2026-06-10", "150")])
		credit = Source(
			"Sales Invoice",
			"TAX-CREDIT",
			"2026-07-01",
			D("-110"),
			(Component("G1", D("-110")), Component("1A", D("-10"))),
			(payment("2026-08-01", "-50", "R1"),),
			return_against=invoice.name,
		)
		unreviewed = self.calculate([invoice, credit])
		self.assertFalse(unreviewed.valid)
		self.assertIn("mixed_credit_refund_allocation", {issue.code for issue in unreviewed.diagnostics})
		evidence = Evidence(
			"REVIEW-1",
			"2026-09-30",
			(Component("G1", D("-50")), Component("1A", D("-7.14"))),
			"Reviewed period allocation",
			source_doctype=invoice.doctype,
			source_name=invoice.name,
			override_source=True,
		)
		reviewed = self.calculate([invoice, credit], evidence=[evidence])
		self.assertTrue(reviewed.valid, reviewed.diagnostics)
		self.assertEqual(reviewed.totals, {"G1": D("-50"), "1A": D("-7.14")})
		self.assertEqual({line.evidence for line in reviewed.details}, {evidence.name})

	def test_period_override_cannot_omit_explicit_tax_classification(self):
		invoice = source(payments=[payment("2026-08-01", "1100")])
		evidence = Evidence(
			"REVIEW-1",
			"2026-09-30",
			(Component("G1", D("1100")),),
			"Reviewed result",
			source_doctype=invoice.doctype,
			source_name=invoice.name,
			override_source=True,
		)
		result = self.calculate([invoice], evidence=[evidence])
		self.assertFalse(result.valid)
		self.assertIn("incomplete_period_override", {issue.code for issue in result.diagnostics})

	def test_zero_period_result_keeps_evidence_links(self):
		invoice = source()
		evidence = Evidence(
			"REVIEW-ZERO",
			"2026-09-30",
			(Component("G1", D(0)), Component("1A", D(0))),
			"Reviewed zero result",
			source_doctype=invoice.doctype,
			source_name=invoice.name,
			override_source=True,
		)
		result = self.calculate([invoice], evidence=[evidence])
		self.assertTrue(result.valid)
		self.assertEqual(len(result.details), 2)
		self.assertEqual({line.evidence for line in result.details}, {evidence.name})

	def test_period_override_requires_original_invoice_and_cannot_hide_bad_native_facts(self):
		invoice = source(payments=[payment("2026-08-01", "1200")])
		credit = source("CREDIT", "-100", "-9.09", "2026-07-01", return_against=invoice.name)
		evidence = Evidence(
			"REVIEW",
			"2026-09-30",
			(Component("G1", D("1000")), Component("1A", D("90.91"))),
			"Reviewed result",
			source_doctype=invoice.doctype,
			source_name=credit.name,
			override_source=True,
		)
		invalid = self.calculate([invoice, credit], evidence=[evidence])
		self.assertIn("invalid_period_override", {issue.code for issue in invalid.diagnostics})
		original = replace(evidence, source_name=invoice.name)
		result = self.calculate([invoice, credit], evidence=[original])
		self.assertIn("overallocated_source", {issue.code for issue in result.diagnostics})

	def test_period_override_does_not_apply_to_future_report(self):
		invoice = source(payments=[payment("2026-08-01", "550"), payment("2026-10-01", "550", "P2")])
		evidence = Evidence(
			"REVIEW",
			"2026-09-30",
			(Component("G1", D("550")), Component("1A", D("50"))),
			"Reviewed result",
			source_doctype=invoice.doctype,
			source_name=invoice.name,
			override_source=True,
		)
		result = self.calculate([invoice], start="2026-10-01", end="2026-12-31", evidence=[evidence])
		self.assertTrue(result.valid)
		self.assertEqual(result.totals, {"G1": D("550"), "1A": D("50")})
		self.assertEqual({line.evidence for line in result.details}, {""})

	def test_duplicate_sources_and_settlements_block_finalisation(self):
		paid = payment("2026-08-01", "550")
		invoice = source(payments=[paid, paid])
		result = self.calculate([invoice, invoice])
		self.assertFalse(result.valid)
		self.assertEqual(
			{issue.code for issue in result.diagnostics}, {"duplicate_source", "duplicate_settlement"}
		)
		self.assertEqual(result.totals["1A"], D("50"))

	def test_overallocation_is_reported(self):
		result = self.calculate([source(payments=[payment("2026-08-01", "1200")])])
		self.assertFalse(result.valid)
		self.assertEqual(result.diagnostics[0].code, "overallocated_source")

	def test_missing_basis_history_is_reported(self):
		result = self.calculate([source()], [BasisPeriod("2026-07-01", "Cash")])
		self.assertFalse(result.valid)
		self.assertEqual(result.diagnostics[0].code, "missing_source_basis")

	def test_inclusive_period_boundaries(self):
		invoice = source(payments=[payment("2026-07-01", "550", "P1"), payment("2026-09-30", "550", "P2")])
		result = self.calculate([invoice])
		self.assertEqual({line.date for line in result.details}, {date(2026, 7, 1), date(2026, 9, 30)})


if __name__ == "__main__":
	unittest.main()
