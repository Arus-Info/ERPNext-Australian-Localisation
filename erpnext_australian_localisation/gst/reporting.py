"""Persist GST calculations only in BAS report snapshots, never in the GL."""

from dataclasses import asdict
from decimal import ROUND_DOWN, Decimal

import frappe
from frappe import _
from frappe.utils import (
	get_first_day,
	get_last_day,
	get_quarter_ending,
	get_quarter_start,
	getdate,
	now_datetime,
)

from .configuration import get_basis_for_period, get_basis_periods
from .engine import VERSION, calculate
from .ledger_review import opening_review
from .money import decimal, fingerprint
from .sources import load_sources

LABELS = ("G1", "G2", "G3", "G4", "G7", "G10", "G11", "G13", "G14", "G15", "G18", "1A", "1B", "7A")


def update_report(doc):
	result, basis = calculate_report(doc)
	apply_result(doc, result, basis)
	doc.reporting_status = "In Review"
	doc.bas_updation_datetime = now_datetime()


def calculate_report(doc):
	check_reporting_period(doc)
	basis = get_basis_for_period(doc.company, doc.start_date, doc.end_date)
	periods = get_basis_periods(doc.company)
	bundle = load_sources(doc.company, doc.end_date, basis_periods=periods, start_date=doc.start_date)
	result = calculate(
		bundle.sources,
		periods,
		doc.start_date,
		doc.end_date,
		evidence=bundle.evidence,
		diagnostics=bundle.diagnostics,
	)
	opening_rows, opening_issues = opening_review(doc.company, doc.end_date)
	result.diagnostics.extend(opening_issues)
	result.input_fingerprint = fingerprint((result.input_fingerprint, opening_rows, opening_issues))
	if result.totals.get("7A"):
		frequency = frappe.db.get_value(
			"AU BAS Reporting Period", {"company": doc.company}, "reporting_period"
		)
		if frequency != "Monthly":
			from .models import Diagnostic

			result.diagnostics.append(
				Diagnostic("deferred_gst_frequency", "Deferred import GST requires monthly BAS reporting.")
			)
	return result, basis


def check_reporting_period(doc):
	start, end = getdate(doc.start_date), getdate(doc.end_date)
	monthly = start == getdate(get_first_day(start)) and end == getdate(get_last_day(start))
	quarterly = start == getdate(get_quarter_start(start)) and end == getdate(get_quarter_ending(start))
	if doc.docstatus == 1:
		valid = monthly or quarterly
	else:
		frequency = frappe.db.get_value(
			"AU BAS Reporting Period", {"company": doc.company}, "reporting_period"
		)
		valid = monthly if frequency == "Monthly" else quarterly if frequency == "Quarterly" else False
	if not valid:
		frappe.throw(_("BAS dates must cover a complete configured monthly or quarterly tax period."))


def apply_result(doc, result, basis):
	doc.gst_basis = basis.basis
	doc.gst_basis_effective_from = basis.date
	doc.calculation_version = VERSION
	doc.source_fingerprint = report_fingerprint(doc, result)
	doc.calculation_issues = "\n".join(
		f"{issue.code}: {issue.doctype} {issue.name} — {issue.message}" for issue in result.diagnostics
	)
	for label in LABELS:
		if doc.meta.has_field(label.lower() + "_details"):
			doc.set(label.lower() + "_details", [])
	for field, amount in report_amounts(result.totals).items():
		if doc.meta.has_field(field):
			doc.set(field, float(amount))
	for detail in result.details:
		field = detail.label.lower() + "_details"
		if not doc.meta.has_field(field):
			frappe.throw(_("BAS label {0} has no detail table.").format(detail.label))
		doc.append(field, detail_values(detail))


def report_amounts(totals):
	"""Tax amount labels are authoritative; worksheet values are explanatory."""
	amounts = {label.lower(): decimal(totals.get(label, 0)) for label in LABELS}
	amounts.update(
		{
			"g5": amounts["g2"] + amounts["g3"] + amounts["g4"],
			"g12": amounts["g10"] + amounts["g11"],
			"g16": amounts["g13"] + amounts["g14"] + amounts["g15"],
			"_1a_only": amounts["1a"],
			"_1b_only": amounts["1b"],
		}
	)
	amounts["g6"] = amounts["g1"] - amounts["g5"]
	amounts["g8"] = amounts["g6"] + amounts["g7"]
	amounts["g9"] = amounts["g8"] / Decimal(11)
	amounts["g17"] = amounts["g12"] - amounts["g16"]
	amounts["g19"] = amounts["g17"] + amounts["g18"]
	amounts["g20"] = amounts["g19"] / Decimal(11)
	amounts = {field: amount.quantize(Decimal(1), rounding=ROUND_DOWN) for field, amount in amounts.items()}
	amounts["net_gst"] = amounts["1a"] + amounts["7a"] - amounts["1b"]
	return amounts


def detail_values(detail):
	if detail.label in {"1A", "7A"}:
		amount_field = "gst_pay_amount"
	elif detail.label == "1B":
		amount_field = "gst_offset_amount"
	elif detail.label in {"G10", "G11", "G13", "G14", "G15", "G18"}:
		amount_field = "gst_offset_basis"
	else:
		amount_field = "gst_pay_basis"
	return {
		"date": detail.date,
		"voucher_type": detail.source_doctype or None,
		"voucher_no": detail.source_name or None,
		"account": detail.account or None,
		"tax_code": detail.tax_code or None,
		amount_field: float(detail.amount),
		"settlement_type": detail.settlement_doctype or None,
		"settlement_name": detail.settlement_name or None,
		"evidence": detail.evidence or None,
		"attribution_reason": detail.reason,
		"event_key": detail.key,
		"allocated_amount": float(getattr(detail, "allocated_amount", 0)),
		"source_currency": getattr(detail, "source_currency", "AUD"),
		"conversion_rate": float(getattr(detail, "conversion_rate", 1)),
	}


def check_current_calculation(doc):
	if not doc.calculation_version or not doc.source_fingerprint:
		frappe.throw(
			_(
				"Update BAS Data before validating this report. Legacy calculations are preserved for reference."
			)
		)
	result, basis = calculate_report(doc)
	if not result.valid:
		frappe.throw(_("Resolve the GST evidence issues and update BAS data before validating."))
	if (
		doc.source_fingerprint != report_fingerprint(doc, result)
		or doc.gst_basis != basis.basis
		or doc.calculation_version != VERSION
		or getdate(doc.gst_basis_effective_from) != basis.date
	):
		frappe.throw(_("GST source data or settings changed. Update BAS Data and review the result again."))
	if any(decimal(doc.get(field) or 0) != amount for field, amount in report_amounts(result.totals).items()):
		frappe.throw(_("Calculated BAS amounts changed. Update BAS Data before validating."))
	expected = [(line.label.lower() + "_details", detail_values(line)) for line in result.details]
	actual = []
	for label in LABELS:
		field = label.lower() + "_details"
		for line in doc.get(field) or []:
			actual.append((field, line))
	if len(expected) != len(actual):
		frappe.throw(_("BAS detail rows changed. Update BAS Data before validating."))
	by_key = {line.event_key: (field, line) for field, line in actual}
	for field, values in expected:
		found = by_key.get(values["event_key"])
		if not found or found[0] != field:
			frappe.throw(_("BAS detail rows changed. Update BAS Data before validating."))
		line = found[1]
		if any(_comparable(line.get(key)) != _comparable(value) for key, value in values.items()):
			frappe.throw(_("BAS detail rows changed. Update BAS Data before validating."))


def preview_report(doc):
	result, basis = calculate_report(doc)
	return {
		"gst_basis": basis.basis,
		"valid": result.valid,
		"changed": doc.source_fingerprint != report_fingerprint(doc, result),
		"totals": {key: float(value) for key, value in result.totals.items()},
		"issues": [asdict(issue) for issue in result.diagnostics],
	}


def report_fingerprint(doc, result):
	return fingerprint((doc.company, doc.reporting_method, result.input_fingerprint))


def _comparable(value):
	if value is None or value == "":
		return ""
	if isinstance(value, int | float | Decimal):
		return str(decimal(value).normalize())
	return str(value)
