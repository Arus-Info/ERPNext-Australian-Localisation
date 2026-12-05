from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from erpnext_australian_localisation.gst.configuration import (
	basis_for_date,
	get_basis_for_period,
	protect_submitted_history,
	validate_basis_periods,
)
from erpnext_australian_localisation.gst.models import BasisPeriod

MODULE = "erpnext_australian_localisation.gst.configuration"


class TestGSTConfiguration(UnitTestCase):
	def test_effective_basis_uses_history(self):
		periods = (BasisPeriod(date(2025, 7, 1), "Cash"), BasisPeriod(date(2026, 7, 1), "Non-cash"))
		self.assertEqual(basis_for_date(periods, "2026-06-30").basis, "Cash")
		self.assertEqual(basis_for_date(periods, "2026-07-01").basis, "Non-cash")
		with self.assertRaises(frappe.ValidationError):
			basis_for_date(periods, "2025-06-30")

	def test_report_cannot_span_a_basis_change(self):
		periods = (BasisPeriod(date(2026, 7, 1), "Cash"), BasisPeriod(date(2026, 10, 1), "Non-cash"))
		with patch(MODULE + ".get_basis_periods", return_value=periods):
			self.assertEqual(get_basis_for_period("Test", "2026-07-01", "2026-09-30").basis, "Cash")
			with self.assertRaises(frappe.ValidationError):
				get_basis_for_period("Test", "2026-07-01", "2026-10-31")

	def test_quarter_boundary_and_duplicate_basis(self):
		settings = self.settings(("2026-08-01", "Cash"))
		with patch(MODULE + ".require_enabled"):
			with self.assertRaises(frappe.ValidationError):
				validate_basis_periods(settings)
			settings = self.settings(("2026-07-01", "Cash"), ("2026-07-01", "Non-cash"))
			with self.assertRaises(frappe.ValidationError):
				validate_basis_periods(settings)
			validate_basis_periods(self.settings(("2026-07-01", "Cash"), ("2026-10-01", "Non-cash")))

	def test_submitted_report_protects_its_basis_snapshot(self):
		report = frappe._dict(
			name="BAS-1",
			company="Test",
			start_date="2026-07-01",
			end_date="2026-09-30",
			gst_basis="Cash",
			gst_basis_effective_from="2026-07-01",
		)
		old = self.settings(("2026-07-01", "Cash"))
		with patch(MODULE + ".frappe.get_all", return_value=[report]):
			with self.assertRaises(frappe.ValidationError):
				protect_submitted_history({"Test": [BasisPeriod(date(2026, 7, 1), "Non-cash")]}, old)
			protect_submitted_history(
				{"Test": [BasisPeriod(date(2026, 7, 1), "Cash"), BasisPeriod(date(2026, 10, 1), "Non-cash")]},
				old,
			)

	def settings(self, *periods):
		return frappe._dict(
			bas_reporting_period=[frappe._dict(company="Test", reporting_period="Quarterly")],
			gst_basis_periods=[
				frappe._dict(company="Test", effective_from=d, gst_basis=b) for d, b in periods
			],
		)

	def test_legacy_report_does_not_imply_non_cash_basis(self):
		report = frappe._dict(
			name="LEGACY-BAS",
			company="Test",
			start_date="2026-07-01",
			end_date="2026-09-30",
			gst_basis=None,
			gst_basis_effective_from=None,
		)
		with patch(MODULE + ".frappe.get_all", return_value=[report]):
			protect_submitted_history({"Test": []}, self.settings())
			protect_submitted_history({"Test": [BasisPeriod(date(2026, 10, 1), "Cash")]}, self.settings())
			with self.assertRaises(frappe.ValidationError):
				protect_submitted_history(
					{"Test": [BasisPeriod(date(2026, 7, 1), "Non-cash")]}, self.settings()
				)
		self.assertIsNone(report.gst_basis)

	def test_frequency_change_preserves_valid_monthly_basis_history(self):
		old = self.settings(("2026-08-01", "Cash"))
		old.bas_reporting_period[0].reporting_period = "Monthly"
		quarterly = self.settings(("2026-08-01", "Cash"), ("2026-10-01", "Non-cash"))
		with patch(MODULE + ".require_enabled"), patch(MODULE + ".frappe.get_all", return_value=[]):
			validate_basis_periods(quarterly, old)
			quarterly.gst_basis_periods[1].effective_from = "2026-11-01"
			with self.assertRaises(frappe.ValidationError):
				validate_basis_periods(quarterly, old)
