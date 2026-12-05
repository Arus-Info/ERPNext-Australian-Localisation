"""Prepare GST postings for a draft native journal; never submit or reconcile here."""

from copy import deepcopy
from decimal import Decimal

import frappe
from erpnext.accounts.utils import get_account_currency
from frappe import _

from erpnext_australian_localisation.overrides.company import require_enabled

from .disbursements import OUTSIDE_BAS_CODE
from .invoice_sources import amount
from .journal_sources import JournalSources
from .money import money


@frappe.whitelist()
def get_setup(company):
	doc = frappe.get_doc("Company", company)
	doc.check_permission("read")
	if not doc.get("enable_australian_localisation") or doc.country != "Australia":
		return {"enabled": False}
	if not frappe.get_meta("Journal Entry Account").has_field("au_tax_code"):
		frappe.throw(_("Complete the Australian localisation migration before entering GST journals."))
	return {
		"enabled": True,
		"codes": frappe.get_list("AU Tax Code", fields=["name", "tax_description"], limit_page_length=0),
		"accounts": frappe.get_list(
			"Account",
			filters={"company": company, "is_group": 0, "disabled": 0},
			fields=["name", "account_type", "root_type", "au_tax_code"],
			limit_page_length=0,
		),
	}


@frappe.whitelist()
def calculate_gst(doc, tax_inclusive=True, amounts_in="Account currency"):
	data = deepcopy(frappe.parse_json(doc) if isinstance(doc, str) else doc)
	if data.get("doctype") != "Journal Entry":
		frappe.throw(_("GST calculation requires a Journal Entry."))
	if amounts_in not in ("Account currency", "Company currency"):
		frappe.throw(_("Select the source amount fields."))
	if not data.get("name"):
		data["__islocal"] = 1
	for row in data.get("accounts", []):
		for side in ("debit", "credit"):
			field = side if amounts_in == "Company currency" else side + "_in_account_currency"
			value = amount(row.get(field))
			row[side] = row[side + "_in_account_currency"] = float(value)
		row["exchange_rate"] = 1
	journal = frappe.get_doc(data)
	journal.flags.ignore_permissions = False
	journal.check_permission("create" if journal.is_new() else "write")
	if not journal.is_new():
		stored = frappe.get_doc("Journal Entry", journal.name)
		stored.check_permission("write")
		if stored.docstatus != 0 or stored.company != journal.company:
			frappe.throw(_("Calculate GST only on a draft journal in its original company."))
	if journal.docstatus != 0:
		frappe.throw(_("Calculate GST only before submission."))
	require_enabled(journal.company)
	for row in journal.accounts:
		account = frappe.get_doc("Account", row.account)
		account.check_permission("read")
		if account.company != journal.company or account.is_group or account.disabled:
			frappe.throw(_("Select active posting accounts from this company."))
		if get_account_currency(account.name) != "AUD" or journal.get("multi_currency"):
			frappe.throw(_("Use the invoice workflow for foreign-currency GST calculations."))
	journal.set_amounts_in_company_currency()
	inclusive = frappe.utils.sbool(tax_inclusive)
	if inclusive not in (True, False):
		frappe.throw(_("Choose Tax inclusive or Tax exclusive."))
	return JournalTaxCalculator(journal).calculate(bool(inclusive))


class JournalTaxCalculator:
	def __init__(self, doc):
		self.doc = doc
		self.reader = JournalSources(check_rates=True)
		self.gst_accounts = (
			frappe.db.get_value(
				"AU Simpler BAS Report Setup", doc.company, ["account_1a", "account_1b"], as_dict=True
			)
			or frappe._dict()
		)

	def calculate(self, inclusive):
		result = []
		taxes = []
		for original in self.doc.accounts:
			row = frappe._dict(deepcopy(dict(original) if isinstance(original, dict) else original.as_dict()))
			if row.get("reference_type"):
				frappe.throw(_("Use the native invoice payment workflow for referenced invoices."))
			account = self.reader.account(row.account)
			if account.account_type in ("Bank", "Cash"):
				result.append(row)
				continue
			if account.account_type == "Tax" and row.get("au_tax_code") != OUTSIDE_BAS_CODE:
				if row.account not in self.gst_accounts.values():
					frappe.throw(_("Review other tax postings separately before using Calculate GST."))
				if inclusive:
					frappe.throw(
						_(
							"GST postings already exist. Choose Tax exclusive to recalculate their net amounts."
						)
					)
				continue
			code = row.get("au_tax_code")
			if not code:
				code = frappe.get_cached_value("Account", row.account, "au_tax_code")
				row.au_tax_code = code
			allocation = self.reader.allocation(code)
			if code == OUTSIDE_BAS_CODE or (not code and account.root_type == "Equity"):
				result.append(row)
				continue
			if not allocation:
				frappe.throw(_("Select AU Tax Treatment on row {0}.").format(row.idx))
			label = "1A" if allocation == "Collected Sales" else "1B"
			if label in self.reader.profiles.labels.get(("Tax Account", allocation, code), []):
				taxes.append(self.tax_row(row, label, inclusive))
			result.append(row)
		result.extend(row for row in taxes if row.debit or row.credit)
		for index, row in enumerate(result, 1):
			row.idx = index
			row.name = row.get("name") or f"new-gst-{index}"
		preview = frappe._dict(
			doctype="Journal Entry",
			name=self.doc.name or "New journal",
			company=self.doc.company,
			posting_date=self.doc.posting_date,
			accounts=result,
		)
		source = self.reader.source(preview)
		if self.reader.diagnostics:
			frappe.throw("\n".join(issue.message for issue in self.reader.diagnostics))
		difference = money(
			sum((amount(r.get("debit")) - amount(r.get("credit")) for r in result), Decimal(0))
		)
		if difference:
			frappe.throw(
				_(
					"The journal is out of balance by {0} after GST. Check the entered amounts and bank total."
				).format(difference)
			)
		return {
			"accounts": result,
			"bas": [{"label": c.label, "amount": float(c.amount)} for c in source.components]
			if source
			else [],
		}

	def tax_row(self, row, label, inclusive):
		account_name = self.gst_accounts.get("account_" + label.lower())
		if not account_name:
			frappe.throw(_("Configure the company's GST account for {0} first.").format(label))
		account = frappe.get_cached_value(
			"Account",
			account_name,
			["company", "account_type", "tax_rate", "account_currency", "is_group", "disabled"],
			as_dict=True,
		)
		if (
			account.company != self.doc.company
			or account.account_type != "Tax"
			or account.is_group
			or account.disabled
		):
			frappe.throw(_("The configured GST account must be an active Tax account in this company."))
		currency = account.account_currency or get_account_currency(account_name)
		if currency != "AUD" or self.doc.get("multi_currency"):
			frappe.throw(_("Use the invoice workflow for foreign-currency tax calculations."))
		rate = amount(account.tax_rate)
		if rate <= 0:
			frappe.throw(_("Set the native GST account's tax rate before calculating GST."))
		signed = amount(row.get("debit")) - amount(row.get("credit"))
		gst = money(signed * rate / (100 + rate if inclusive else 100))
		if inclusive:
			signed -= gst
		row.update(debit=float(max(signed, 0)), credit=float(max(-signed, 0)))
		row.debit_in_account_currency, row.credit_in_account_currency = row.debit, row.credit
		return frappe._dict(
			account=account_name,
			debit=float(max(gst, 0)),
			credit=float(max(-gst, 0)),
			debit_in_account_currency=float(max(gst, 0)),
			credit_in_account_currency=float(max(-gst, 0)),
			au_tax_code=row.au_tax_code,
			cost_center=row.get("cost_center"),
			user_remark=_("GST for row {0}").format(row.idx),
		)
