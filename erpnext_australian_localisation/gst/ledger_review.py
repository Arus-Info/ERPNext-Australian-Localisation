"""Read-only GST control-account review, including migrated invoice balances."""

from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import getdate

from .models import Diagnostic
from .money import decimal


def opening_review(company, end_date):
	"""Compare unreported invoice GST with native opening GL, not BAS receipts."""
	setup = (
		frappe.db.get_value(
			"AU Simpler BAS Report Setup", {"company": company}, ["account_1a", "account_1b"], as_dict=True
		)
		or {}
	)
	expected = defaultdict(Decimal)
	sources = defaultdict(list)
	issues = []
	for name in frappe.get_all(
		"AU GST Reporting Evidence",
		filters={
			"company": company,
			"docstatus": 1,
			"evidence_type": "Opening tax position",
			"effective_date": ["<=", end_date],
		},
		pluck="name",
	):
		doc = frappe.get_doc("AU GST Reporting Evidence", name)
		if frappe.db.get_value(doc.source_type, doc.source_name, "docstatus") != 1:
			continue
		for line in doc.lines:
			if line.bas_label not in ("1A", "1B"):
				continue
			value = decimal(line.amount or 0) - decimal(line.previously_attributed_amount or 0)
			if not value:
				continue
			account = line.account or setup.get("account_" + line.bas_label.lower())
			if not account:
				issues.append(
					Diagnostic(
						"opening_gst_account",
						"Select the GST account on the opening evidence or in AU Simpler BAS Report Setup.",
						doc.doctype,
						doc.name,
					)
				)
				continue
			expected[account] += value if line.bas_label == "1A" else -value
			sources[account].append(
				{"doctype": doc.source_type, "name": doc.source_name, "evidence": doc.name}
			)
	rows = []
	for account, value in sorted(expected.items()):
		ledger = frappe.db.sql(
			"""
			select count(*) as entries, coalesce(sum(credit-debit),0) as balance
			from `tabGL Entry` where company=%s and account=%s and is_cancelled=0
			and is_opening='Yes' and posting_date<=%s
		""",
			(company, account, end_date),
			as_dict=True,
		)[0]
		balance = decimal(ledger.balance)
		rows.append(
			{
				"account": account,
				"unreported_gst": value,
				"opening_gl": balance,
				"difference": balance - value,
				"sources": sources[account],
			}
		)
		if value and not ledger.entries:
			issues.append(
				Diagnostic(
					"missing_opening_gst_ledger",
					f"Opening invoices contain unreported GST of AUD {value:.2f}, but {account} has no opening GST ledger entry. Reconcile the opening trial balance before validating BAS.",
					"Account",
					account,
				)
			)
		elif abs(balance - value) > Decimal("0.01"):
			issues.append(
				Diagnostic(
					"opening_gst_difference",
					f"Opening GST in {account} differs from unreported invoice GST by AUD {balance-value:.2f}. Review earlier BAS liabilities, adjustments and duplicate/missing opening balances against the source trial balance.",
					"Account",
					account,
					blocking=False,
				)
			)
	return rows, issues


@frappe.whitelist()
def review_report(name):
	"""Show the accounting movements beside the BAS, without posting a journal."""
	from erpnext.accounts.report.utils import has_gl_entry_restrictions

	from erpnext_australian_localisation.overrides.company import require_enabled

	from .reporting import calculate_report

	doc = frappe.get_doc("AU BAS Report", name)
	doc.check_permission("read")
	frappe.get_doc("Company", doc.company).check_permission("read")
	frappe.has_permission("GL Entry", "read", throw=True)
	if has_gl_entry_restrictions():
		frappe.throw(
			_(
				"GST ledger review requires unrestricted ledger access. Use the General Ledger for your permitted entries."
			),
			frappe.PermissionError,
		)
	require_enabled(doc.company)
	result, basis = calculate_report(doc)
	openings, opening_issues = opening_review(doc.company, doc.end_date)
	accounts = {row["account"] for row in openings}
	setup = (
		frappe.db.get_value(
			"AU Simpler BAS Report Setup",
			{"company": doc.company},
			["account_1a", "account_1b"],
			as_dict=True,
		)
		or {}
	)
	accounts.update(account for account in setup.values() if account)
	accounts.update(row.account for row in result.details if row.label in ("1A", "1B", "7A") and row.account)
	movements = []
	if accounts:
		movements = frappe.db.sql(
			"""
			select posting_date, account, voucher_type, voucher_no, is_opening,
				sum(credit-debit) as amount
			from `tabGL Entry` where company=%s and account in %s and is_cancelled=0
			and posting_date<=%s
			group by posting_date, account, voucher_type, voucher_no, is_opening
			order by posting_date, voucher_type, voucher_no, account
		""",
			(doc.company, tuple(sorted(accounts)), doc.end_date),
			as_dict=True,
		)
	opening = sum(
		(decimal(row.amount) for row in movements if row.posting_date < getdate(doc.start_date)), Decimal(0)
	)
	period = [row for row in movements if row.posting_date >= getdate(doc.start_date)]
	return {
		"gst_basis": basis.basis,
		"openings": openings,
		"movements": period,
		"opening_balance": opening,
		"closing_balance": sum((decimal(row.amount) for row in movements), Decimal(0)),
		"bas_gst": result.totals.get("1A", 0) + result.totals.get("7A", 0) - result.totals.get("1B", 0),
		"issues": [issue.message for issue in result.diagnostics],
		"explanation": _(
			"Credit balances are positive; debit balances are negative. The ledger includes GST on unpaid invoices. Cash BAS includes attributable receipts/payments. Opening differences require review against the original trial balance: they may include earlier BAS liabilities or duplicate/missing imports. This comparison does not certify the complete GST reconciliation. GST evidence and BAS calculation never post ledger entries."
		),
	}
