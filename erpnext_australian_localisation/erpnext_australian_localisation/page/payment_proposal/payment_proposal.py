import json

import frappe
from frappe import _

from erpnext_australian_localisation.erpnext_australian_localisation.doctype.payment_batch.payment_batch import (
	update_payment_batch,
)


@frappe.whitelist()
def get_unpaid_entries(filters: str):
	frappe.only_for(["Accounts User", "Accounts Manager"])

	filters = json.loads(filters)

	party_type = filters.get("party_type")
	if party_type == "Supplier":
		frappe.has_permission("Purchase Invoice", "read", throw=True)
		get_query = get_query_for_supplier_outstanding_entries
	elif party_type == "Employee":
		frappe.has_permission("Expense Claim", "read", throw=True)
		get_query = get_query_for_employee_outstanding_expense
	else:
		frappe.throw(_("Invalid Party Type"))

	company = filters.get("company")

	frappe.has_permission("Company", "read", company, throw=True)

	values = {
		"company": company,
		"from_due_date": filters.get("from_due_date") or None,
		"to_due_date": filters.get("to_due_date") or None,
		"created_by": (filters.get("created_by") or "") + "%",
	}

	query = get_query()
	data = frappe.db.sql(query, values, as_dict=True)

	return data


@frappe.whitelist()
def create_payment_batch(party_entries, data):
	party_entries = json.loads(party_entries)
	data = json.loads(data)

	bank_account = frappe.db.get_value("Bank Account", data["bank_account"], "account")
	if not bank_account:
		frappe.throw(_("Bank Account is not associated with any account"))
	if data.get("mode_of_payment"):
		data["paid_from"] = frappe.db.get_value(
			"Mode of Payment Account",
			{"company": data["company"], "parent": data["mode_of_payment"]},
			"default_account",
		)
	if not data.get("paid_from"):
		data["paid_from"] = bank_account

	payment_batch = frappe.new_doc("Payment Batch")
	payment_batch.update(data)

	for party in party_entries:
		payment_entry = create_payment_entry(party, data)
		payment_batch = update_payment_batch(payment_entry, payment_batch)

	payment_batch.save()

	return payment_batch.name


def create_payment_entry(party, data):
	payment_entry = frappe.new_doc("Payment Entry")
	payment_entry.update(
		{
			**data,
			"payment_type": "Pay",
			"party": party["party"],
			"paid_amount": party["paid_amount"],
			"received_amount": party["paid_amount"],
			"reference_no": party["reference_no"],
			"source_exchange_rate": 1,
		}
	)

	for i in party["entries"]:
		row = frappe.new_doc("Payment Entry Reference")
		row.update(
			{
				"reference_doctype": data["reference_doctype"],
				"reference_name": i["entry_name"],
				"allocated_amount": i["allocated_amount"],
			}
		)
		payment_entry.append("references", row)

	payment_entry.save()

	return payment_entry.name


def get_query_for_supplier_outstanding_entries():
	"""
	Returns the query for getting the Purchase Invoice under some conditions specified as follows.
	"""
	query = """
		WITH
		supplier AS
		(
			SELECT
				name as supplier,
				lodgement_reference,
				case when (NULLIF(bank_account_no,'') IS NOT NULL and NULLIF(branch_code,'') IS NOT NULL) then 1 else 0 end as is_included
			FROM tabSupplier
			WHERE is_allowed_in_pp = 1
		)

		SELECT
			pi.supplier_name as party_name,
			pi.supplier as party,
			s.lodgement_reference,
			SUM(case when s.is_included and per.reference_name IS NULL then pi.outstanding_amount else 0 end) as total_outstanding,
			s.is_included,
			JSON_ARRAYAGG(
				if(
					per.reference_name IS NULL,
					JSON_OBJECT(
						"entry_name", pi.name,
						"due_date", pi.due_date,
						"invoice_amount",if(pi.disable_rounded_total,pi.grand_total,pi.rounded_total),
						"invoice_currency", pi.currency,
						"rounded_total", if(pi.disable_rounded_total,pi.base_grand_total,pi.base_rounded_total),
						"outstanding_amount", pi.outstanding_amount
					),
					JSON_OBJECT())
			) as outstanding_entries,
			JSON_ARRAYAGG(
				if(
					per.reference_name IS NOT NULL,
					JSON_OBJECT(
						"entry_name", per.reference_name,
						"rounded_total", per.total_amount,
						"outstanding_amount", per.outstanding_amount,
						"payment_entry", per.parent,
						"allocated_amount", per.allocated_amount
					),
					JSON_OBJECT())
			) as reference_entries
		FROM supplier as s
		LEFT JOIN `tabPurchase Invoice` as pi
			ON s.supplier = pi.supplier
		LEFT JOIN `tabPayment Entry Reference` as per
			ON per.reference_name = pi.name and per.docstatus = 0
		WHERE
			pi.docstatus = 1
			and pi.outstanding_amount > 0
			and pi.company = %(company)s
			and pi.owner like %(created_by)s
			and (%(from_due_date)s IS NULL or pi.due_date >= %(from_due_date)s)
			and (%(to_due_date)s IS NULL or pi.due_date <= %(to_due_date)s)
		GROUP BY s.supplier
		"""
	return query


def get_query_for_employee_outstanding_expense():
	"""
	Returns the query for getting the Expense Claim under some conditions specified as follows.
	"""
	query = """
	WITH
		employee AS
		(
			SELECT
				name as employee,
				lodgement_reference,
				case when (NULLIF(bank_account_no,'') IS NOT NULL and NULLIF(branch_code,'') IS NOT NULL) then 1 else 0 end as is_included
			FROM tabEmployee
			WHERE company = %(company)s
		)

		SELECT
			ec.employee_name as party_name,
			ec.employee as party,
			e.lodgement_reference,
			SUM(case when e.is_included and per.reference_name IS NULL then ec.grand_total - ec.total_amount_reimbursed else 0 end) as total_outstanding,
			e.is_included,
			JSON_ARRAYAGG(
				if(
					per.reference_name IS NULL,
					JSON_OBJECT(
						"entry_name", ec.name,
						"rounded_total", ec.grand_total,
						"outstanding_amount", ec.grand_total - ec.total_amount_reimbursed
					),
					JSON_OBJECT())
			) as outstanding_entries,
			JSON_ARRAYAGG(
				if(
					per.reference_name IS NOT NULL,
					JSON_OBJECT(
						"entry_name", per.reference_name,
						"rounded_total", per.total_amount,
						"outstanding_amount", per.outstanding_amount,
						"payment_entry", per.parent,
						"allocated_amount", per.allocated_amount
					),
					JSON_OBJECT())
			) as reference_entries
		FROM employee as e
		LEFT JOIN `tabExpense Claim` as ec
			ON e.employee = ec.employee
		LEFT JOIN `tabPayment Entry Reference` as per
			ON per.reference_name = ec.name and per.docstatus = 0
		WHERE
			ec.docstatus = 1
			and ec.status = 'Unpaid'
			and ec.company = %(company)s
			and ec.owner like %(created_by)s
			and (%(from_due_date)s IS NULL or ec.posting_date >= %(from_due_date)s)
			and (%(to_due_date)s IS NULL or ec.posting_date <= %(to_due_date)s)
		GROUP BY e.employee
		"""
	return query
