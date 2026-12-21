# Copyright (c) 2025, frappe.dev@arus.co.in and contributors
# For license information, please see license.txt

import math
from datetime import datetime, timezone

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class AUBASReport(Document):
	def before_submit(self):
		if self.reporting_status != "Validated":
			frappe.throw(_("Only BAS Report at Validated state can be submitted"))

	def on_submit(self):
		if self.create_settlement_entry:
			self.db_set("settlement_journal_entry", make_settlement_journal_entry(self))

	def on_cancel(self):
		# Only the settlement entry created by this report is cancelled with it,
		# not one made manually and linked after submit
		if not (self.settlement_journal_entry and self.create_settlement_entry):
			return
		journal_entry = frappe.get_doc("Journal Entry", self.settlement_journal_entry)
		if journal_entry.docstatus == 1:
			journal_entry.flags.ignore_permissions = True
			journal_entry.cancel()

	def before_insert(self):
		this_year = frappe.get_list(
			"AU BAS Report",
			filters=[
				["name", "like", "BAS-" + self.start_date[:4] + "%"],
				["company", "=", self.company],
				["docstatus", "!=", 2],
			],
			fields=["start_date", "end_date"],
		)
		start_date = datetime.strptime(self.start_date, "%Y-%m-%d").date()
		end_date = datetime.strptime(self.end_date, "%Y-%m-%d").date()
		for i in range(len(this_year)):
			if (start_date <= this_year[i].start_date and end_date >= this_year[i].start_date) or (
				this_year[i].start_date <= start_date and start_date <= this_year[i].end_date
			):
				frappe.throw(_("BAS Report found for this period"))


@frappe.whitelist(methods=["POST"])
def get_gst(name: str):
	"""
	Update the BAS Report G labels based on the reporting method
	"""
	doc = frappe.get_doc("AU BAS Report", name)
	doc.check_permission("write")

	frappe.enqueue(update_bas_report, queue="long", name=doc.name)


def update_bas_report(name):
	doc = frappe.get_doc("AU BAS Report", name)
	doc.bas_updation_datetime = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

	frappe.publish_realtime("bas_data_generator", user=frappe.session.user)
	frappe.publish_progress(1, title="BAS Label Generating..", description="getting ready...")

	if doc.reporting_method == "Full reporting method":
		update_full_bas_report(doc)
	else:
		update_simpler_bas_report(doc)

	doc.net_gst = abs(doc.get("1a") - doc.get("1b"))
	doc.save()


def update_full_bas_report(doc):
	"""
	Update the BAS Report from AU BAS Entry which is generated on transaction
	"""
	from frappe.model.mapper import get_mapped_doc

	bas_labels = frappe.get_all("AU BAS Label", pluck="name")

	bas_label_details = [{"bas_label": l, "fieldname": l.lower() + "_details"} for l in bas_labels]
	progress = 10
	for bas_label_detail in bas_label_details:
		frappe.publish_progress(
			progress,
			title="BAS Label Generating..",
			description=bas_label_detail["bas_label"],
		)
		progress += 10
		doc.update({bas_label_detail["fieldname"]: []})
		total = 0
		bas_entries = frappe.get_list(
			"AU BAS Entry",
			filters=[
				["date", ">=", doc.start_date],
				["date", "<=", doc.end_date],
				["company", "=", doc.company],
				["bas_label", "=", bas_label_detail["bas_label"]],
			],
			pluck="name",
		)
		for bas_entry in bas_entries:
			bas_report_entry = get_mapped_doc(
				"AU BAS Entry",
				bas_entry,
				{
					"AU BAS Entry": {
						"doctype": "AU BAS Report Entry",
					}
				},
				ignore_permissions=True,
			)
			total += (
				bas_report_entry.gst_pay_basis
				+ bas_report_entry.gst_pay_amount
				+ bas_report_entry.gst_offset_basis
				+ bas_report_entry.gst_offset_amount
			)
			doc.append(bas_label_detail["fieldname"], bas_report_entry)
		doc.update({bas_label_detail["bas_label"].lower(): total})

	doc._1a_only = doc.get("1a")
	doc._1b_only = doc.get("1b")

	doc.g5 = doc.g2 + doc.g3 + doc.g4
	doc.g6 = doc.g1 - doc.g5
	doc.g8 = doc.g6 + doc.g7
	doc.g9 = doc.g8 / 11

	doc.g12 = doc.g10 + doc.g11
	doc.g16 = doc.g13 + doc.g14 + doc.g15
	doc.g17 = doc.g12 - doc.g16
	doc.g19 = doc.g17 + doc.g18
	doc.g20 = doc.g19 / 11

	doc.update({"1a": doc._1a_only + doc.g7 / 11, "1b": doc._1b_only + doc.g18 / 11})

	for bas_label in [
		*bas_labels,
		"g5",
		"g6",
		"g7",
		"g8",
		"g9",
		"g12",
		"g17",
		"g18",
		"g19",
		"g20",
		"_1a_only",
		"_1b_only",
	]:
		label = bas_label.lower()
		doc.update({label: math.floor(doc.get(label))})


def update_simpler_bas_report(doc):
	"""
	Update BAS Report from GL Entry based on the account specifications in AU Simpler BAS Report Setup
	"""
	doc.update({"1a": 0, "1b": 0, "g1": 0})
	accounts_g1 = frappe.get_list(
		"Income Account for Simpler BAS",
		parent_doctype="AU Simpler BAS Report Setup",
		filters={"parent": doc.company},
		fields=["account"],
		pluck="account",
	)
	(account_1a, account_1b) = frappe.db.get_value(
		"AU Simpler BAS Report Setup", doc.company, ["account_1a", "account_1b"]
	)
	if not (accounts_g1 and account_1a and account_1b):
		frappe.throw(
			_(
				"Please Setup All the necessary accounts in <a href='/app/au-simpler-bas-report-setup/{0}'>AU Simpler BAS Report Setup</a>",
			).format(doc.company)
		)

	doc.update({"g1_details": []})
	doc.update({"1b_details": []})
	doc.update({"1a_details": []})

	frappe.publish_progress(40, title="BAS Label Generating..", description="1A")

	calculated_field = {"fieldname": "gst_pay_amount", "obtained_by": "credit_minus_debit"}
	entries_1a = get_gl_entries_for_accounts(
		doc.start_date, doc.end_date, doc.company, account_1a, calculated_field
	)
	for e in entries_1a:
		row = frappe.new_doc("AU BAS Report Entry")
		row.update(e)
		doc.update({"1a": doc.get("1a") + e.gst_pay_amount})
		doc.append("1a_details", row)

	frappe.publish_progress(70, title="BAS Label Generating..", description="1B")
	calculated_field = {"fieldname": "gst_offset_amount", "obtained_by": "debit_minus_credit"}
	entries_1b = get_gl_entries_for_accounts(
		doc.start_date, doc.end_date, doc.company, account_1b, calculated_field
	)
	for e in entries_1b:
		row = frappe.new_doc("AU BAS Report Entry")
		row.update(e)
		doc.update({"1b": doc.get("1b") + e.gst_offset_amount})
		doc.append("1b_details", row)

	frappe.publish_progress(100, title="BAS Label Generating..", description="G1")
	calculated_field = {"fieldname": "gst_pay_basis", "obtained_by": "credit_minus_debit"}
	entries_g1 = get_gl_entries_for_accounts(
		doc.start_date, doc.end_date, doc.company, accounts_g1, calculated_field
	)
	if entries_1a:
		entries_g1.extend(entries_1a)

	entries_g1 = sorted(entries_g1, key=lambda x: (x.date, x.voucher_no))
	for e in entries_g1:
		row = frappe.new_doc("AU BAS Report Entry")
		row.update(e)
		doc.g1 += e.get("gst_pay_basis") if e.get("gst_pay_basis") else e.get("gst_pay_amount")
		doc.append("g1_details", row)

	doc.update(
		{"1a": math.floor(doc.get("1a")), "1b": math.floor(doc.get("1b")), "g1": math.floor(doc.get("g1"))}
	)


def get_gl_entries_for_accounts(start_date, end_date, company, accounts, calculated_field):
	"""
	Return GL Entries with the given start_date, end_date, company and accounts
	"""
	filters = [
		["posting_date", ">=", start_date],
		["posting_date", "<=", end_date],
		["company", "=", company],
		["account", "in", accounts],
		["is_cancelled", "=", 0],
	]
	settlement_journal_entries = get_settlement_journal_entries(start_date, end_date, company)
	if settlement_journal_entries:
		filters.append(["voucher_no", "not in", settlement_journal_entries])

	gl_entries = frappe.get_list(
		"GL Entry",
		filters=filters,
		fields=[
			"posting_date as date",
			"voucher_type",
			"voucher_no",
			"account",
			"credit_in_account_currency",
			"debit_in_account_currency",
		],
		order_by="date desc",
	)
	for gl in gl_entries:
		if calculated_field["obtained_by"] == "credit_minus_debit":
			gl.update(
				{calculated_field["fieldname"]: gl.credit_in_account_currency - gl.debit_in_account_currency}
			)
		elif calculated_field["obtained_by"] == "debit_minus_credit":
			gl.update(
				{calculated_field["fieldname"]: gl.debit_in_account_currency - gl.credit_in_account_currency}
			)

	return gl_entries


def get_settlement_journal_entries(start_date, end_date, company):
	"""
	Return the Journal Entries with BAS Settlement ticked, whose GL Entries must not be reported in BAS
	"""
	return frappe.get_all(
		"Journal Entry",
		filters=[
			["posting_date", ">=", start_date],
			["posting_date", "<=", end_date],
			["company", "=", company],
			["bas_settlement", "=", 1],
		],
		pluck="name",
	)


def make_settlement_journal_entry(doc):
	"""
	Create and submit the Journal Entry that clears the GST accounts of the BAS period
	into the ATO Payment Clearing Account. The cents dropped when 1A and 1B are reported
	in whole dollars go to the BAS Rounding Off Account.
	"""
	setup = frappe.db.get_value(
		"AU Simpler BAS Report Setup",
		doc.company,
		["account_1a", "account_1b", "ato_payment_clearing_account", "rounding_off_account"],
		as_dict=True,
	)
	if not (
		setup
		and setup.account_1a
		and setup.account_1b
		and setup.ato_payment_clearing_account
		and setup.rounding_off_account
	):
		frappe.throw(
			_(
				"Please set the GST (1A, 1B), ATO Payment Clearing and BAS Rounding Off accounts in <a href='/app/au-simpler-bas-report-setup/{0}'>AU Simpler BAS Report Setup</a> to create the BAS settlement entry"
			).format(doc.company)
		)

	precision = frappe.get_precision("Journal Entry Account", "debit_in_account_currency")

	# Balances of the GST accounts for the period, to be cleared (in cents)
	gst_collected = flt(
		sum(
			e.gst_pay_amount
			for e in get_gl_entries_for_accounts(
				doc.start_date,
				doc.end_date,
				doc.company,
				[setup.account_1a],
				{"fieldname": "gst_pay_amount", "obtained_by": "credit_minus_debit"},
			)
		),
		precision,
	)
	gst_paid = flt(
		sum(
			e.gst_offset_amount
			for e in get_gl_entries_for_accounts(
				doc.start_date,
				doc.end_date,
				doc.company,
				[setup.account_1b],
				{"fieldname": "gst_offset_amount", "obtained_by": "debit_minus_credit"},
			)
		),
		precision,
	)

	# Amount payable to (or refundable by) the ATO, as reported in whole dollars
	ato_amount = flt(flt(doc.get("1a")) - flt(doc.get("1b")), precision)
	rounding_amount = flt(gst_collected - gst_paid - ato_amount, precision)

	# 1A and 1B are each rounded down to whole dollars, so the difference stays below one dollar.
	# A larger one means the GST accounts no longer match the reported labels.
	if abs(rounding_amount) >= 1:
		frappe.throw(
			_(
				"The GST account balances (1A: {0}, 1B: {1}) don't match the reported 1A and 1B. Please update the BAS data before submitting."
			).format(
				frappe.format(gst_collected, {"fieldtype": "Currency"}),
				frappe.format(gst_paid, {"fieldtype": "Currency"}),
			)
		)

	cost_center = frappe.get_cached_value(
		"Company", doc.company, "round_off_cost_center"
	) or frappe.get_cached_value("Company", doc.company, "cost_center")

	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.update(
		{
			"voucher_type": "Journal Entry",
			"company": doc.company,
			"posting_date": doc.end_date,
			"bas_settlement": 1,
			"user_remark": _("BAS settlement for {0} ({1} to {2})").format(
				doc.name, doc.start_date, doc.end_date
			),
		}
	)

	# (account, amount to debit); a negative amount is posted as a credit
	for account, amount in (
		(setup.account_1a, gst_collected),
		(setup.account_1b, -gst_paid),
		(setup.ato_payment_clearing_account, -ato_amount),
		(setup.rounding_off_account, -rounding_amount),
	):
		if not amount:
			continue
		journal_entry.append(
			"accounts",
			{
				"account": account,
				"cost_center": cost_center,
				"debit_in_account_currency": amount if amount > 0 else 0,
				"credit_in_account_currency": -amount if amount < 0 else 0,
			},
		)

	if not journal_entry.accounts:
		return None

	journal_entry.flags.ignore_permissions = True
	journal_entry.flags.from_bas_report = True
	journal_entry.submit()
	return journal_entry.name


@frappe.whitelist()
def get_quaterly_start_end_date(start_date):
	from frappe.utils.data import get_quarter_ending, get_quarter_start

	return get_quarter_start(start_date), get_quarter_ending(start_date)
