"""Effective-dated GST basis settings and protection of submitted BAS history."""

from collections import defaultdict
from itertools import pairwise

import frappe
from frappe import _
from frappe.utils import getdate

from erpnext_australian_localisation.gst.models import BasisPeriod
from erpnext_australian_localisation.overrides.company import require_enabled


def get_basis_periods(company):
	rows = frappe.get_all(
		"AU GST Basis Period",
		filters={
			"parent": "AU Localisation Settings",
			"parenttype": "AU Localisation Settings",
			"company": company,
		},
		fields=["effective_from", "gst_basis"],
		order_by="effective_from asc",
	)
	return tuple(BasisPeriod(getdate(r.effective_from), r.gst_basis) for r in rows)


def get_basis_for_date(company, date):
	return basis_for_date(get_basis_periods(company), date, company)


def get_basis_for_period(company, start_date, end_date):
	periods = get_basis_periods(company)
	start, end = getdate(start_date), getdate(end_date)
	if end < start:
		frappe.throw(_("The BAS end date must not precede its start date."))
	basis = basis_for_date(periods, start, company)
	if any(start < getdate(p.date) <= end for p in periods):
		frappe.throw(_("A BAS report cannot straddle a GST accounting-basis change."))
	return basis


def validate_basis_periods(settings, old=None):
	rows_by_company = defaultdict(list)
	frequencies = {r.company: r.reporting_period for r in settings.bas_reporting_period}
	previous = (
		{(r.company, getdate(r.effective_from), r.gst_basis) for r in old.get("gst_basis_periods", [])}
		if old
		else set()
	)
	for row in settings.gst_basis_periods:
		date = getdate(row.effective_from)
		changed = (row.company, date, row.gst_basis) not in previous
		if changed:
			require_enabled(row.company)
		if row.gst_basis not in ("Cash", "Non-cash"):
			frappe.throw(_("Select Cash or Non-cash for each GST basis period."))
		if not row.effective_from or date.day != 1:
			frappe.throw(_("GST basis periods must begin on the first day of a tax period."))
		if changed and frequencies.get(row.company) == "Quarterly" and date.month not in (1, 4, 7, 10):
			frappe.throw(_("Quarterly GST basis periods must begin in January, April, July or October."))
		if any(p.date == date for p in rows_by_company[row.company]):
			frappe.throw(_("A company cannot have two GST accounting bases effective on the same day."))
		rows_by_company[row.company].append(BasisPeriod(date, row.gst_basis))
	for periods in rows_by_company.values():
		periods.sort(key=lambda p: p.date)
		if any(a.basis == b.basis for a, b in pairwise(periods)):
			frappe.throw(_("Add a GST basis period only when the accounting basis changes."))
	if old:
		protect_submitted_history(rows_by_company, old)


def protect_submitted_history(rows_by_company, old):
	companies = set(rows_by_company) | {r.company for r in old.get("gst_basis_periods", [])}
	if not companies:
		return
	reports = frappe.get_all(
		"AU BAS Report",
		filters={"company": ("in", sorted(companies)), "docstatus": 1},
		fields=["name", "company", "start_date", "end_date", "gst_basis", "gst_basis_effective_from"],
	)
	for report in reports:
		periods = rows_by_company.get(report.company, [])
		if not report.gst_basis:
			protect_legacy_report(report, periods, old)
			continue
		basis = basis_for_date(periods, report.start_date, report.company)
		changed = basis.basis != report.gst_basis
		if report.gst_basis_effective_from:
			changed |= getdate(basis.date) != getdate(report.gst_basis_effective_from)
		changed |= any(getdate(report.start_date) < p.date <= getdate(report.end_date) for p in periods)
		if changed:
			frappe.throw(
				_("GST basis settings cannot change submitted BAS {0}. Add a future tax-period row.").format(
					report.name
				)
			)


def protect_legacy_report(report, periods, old):
	end = getdate(report.end_date)
	previous = {
		(getdate(r.effective_from), r.gst_basis)
		for r in old.get("gst_basis_periods", [])
		if r.company == report.company and getdate(r.effective_from) <= end
	}
	proposed = {(getdate(p.date), p.basis) for p in periods if getdate(p.date) <= end}
	if previous != proposed:
		frappe.throw(
			_(
				"Legacy BAS {0} has no recorded GST basis. Preserve its history and start new settings after its period."
			).format(report.name)
		)


def basis_for_date(periods, date, company=""):
	eligible = [p for p in periods if getdate(p.date) <= getdate(date)]
	if not eligible:
		frappe.throw(
			_("Set the GST accounting basis for {0} on or before {1} in AU Localisation Settings.").format(
				company, date
			)
		)
	return max(eligible, key=lambda p: getdate(p.date))
