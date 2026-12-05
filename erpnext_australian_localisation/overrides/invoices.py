import frappe
import pandas as pd
from frappe import _

from erpnext_australian_localisation.gst.disbursements import OUTSIDE_BAS_CODE, exclusion_error
from erpnext_australian_localisation.overrides.company import is_enabled


def before_submit(doc, event):
	if not is_enabled(doc.company):
		return
	if doc.doctype == "Purchase Invoice":
		for item in doc.items:
			if item.get("input_taxed"):
				item.au_tax_code = "AUPINPTAX"
			elif item.get("private_use"):
				item.au_tax_code = "AUPPVTUSE"
	if doc.taxes_and_charges:
		result = []
		if doc.doctype in ["Sales Invoice"]:
			tax_allocation = "Collected Sales"
			account_type = "income_account"
			sum_depends_on = ["gst_pay_basis", "gst_pay_amount"]
			tax_template_doctype = "Sales Taxes and Charges Template"
		elif doc.doctype in ["Purchase Invoice"]:
			tax_allocation = "Deductible Purchase"
			account_type = "expense_account"
			sum_depends_on = ["gst_offset_basis", "gst_offset_amount"]
			tax_template_doctype = "Purchase Taxes and Charges Template"

		tax_template = frappe.db.get_value(tax_template_doctype, doc.taxes_and_charges, "title")

		if doc.doctype == "Sales Invoice":
			update_tax_code_for_sales_invoice_item(doc.items, tax_template)
		elif doc.doctype == "Purchase Invoice":
			update_tax_code_for_purchase_invoice_item(doc.items, tax_template)

		for item in doc.items:
			result.extend(
				generate_bas_labels(
					"Subjected",
					tax_allocation,
					item.au_tax_code,
					item.get(account_type),
					round(item.base_net_amount, 2),
					sum_depends_on[0],
				)
			)

		for tax in doc.taxes:
			update_tax_code_for_tax(tax, tax_template)
			tax_management = (
				"Tax Account"
				if frappe.db.get_value("Account", tax.account_head, "account_type") == "Tax"
				else "Subjected"
			)
			amount = round(tax.base_tax_amount_after_discount_amount, 2)
			if doc.doctype == "Purchase Invoice" and tax.get("add_deduct_tax") == "Deduct":
				amount = -amount
			result.extend(
				generate_bas_labels(
					tax_management,
					tax_allocation,
					tax.au_tax_code,
					tax.account_head,
					amount,
					sum_depends_on[1],
				)
			)

		create_au_bas_entries(doc.doctype, doc.name, doc.company, doc.posting_date, result, sum_depends_on)


# Generate BAS Labels for the given tax_allocation, au_tax_code and account
def generate_bas_labels(tax_management, tax_allocation, au_tax_code, account, amount, amount_label):
	res = []
	if au_tax_code == OUTSIDE_BAS_CODE:
		return res
	if amount:
		bas_labels = frappe.get_all(
			"AU BAS Label Setup",
			filters={
				"tax_management": tax_management,
				"tax_allocation": tax_allocation,
				"tax_code": au_tax_code,
			},
			fields=["bas_label"],
		)
		for bas_label in bas_labels:
			temp = {
				"bas_label": bas_label.bas_label,
				"account": account,
				"tax_code": au_tax_code,
				amount_label: amount,
			}
			res.append(temp)
	return res


def create_au_bas_entries(doctype, docname, company, posting_date, result, sum_depends_on):
	"""
	Group all the BAS Labels depending on the account and au_tax_code.
	Then create AU BAS Entries
	"""
	if result:
		result = pd.DataFrame(result)
		cols_to_sum = [c for c in sum_depends_on if c in result.columns]
		result = result.groupby(["bas_label", "account", "tax_code"], as_index=False)[cols_to_sum].sum()
		bas_entries = result.to_dict(orient="records")
		for bas_entry in bas_entries:
			bas_doc = frappe.new_doc("AU BAS Entry")
			bas_doc.update(
				{
					**bas_entry,
					"date": posting_date,
					"voucher_type": doctype,
					"voucher_no": docname,
					"company": company,
				}
			)
			bas_doc.save(ignore_permissions=True)


# update au_tax_code for Sales Invoice Items
def update_tax_code_for_sales_invoice_item(items, tax_template):
	for item in items:
		if item.input_taxed:
			item.au_tax_code = "AUSINPTAX"
		else:
			update_tax_code_for_item(item, tax_template)


# update au_tax_code for Purchase Invoice Items
def update_tax_code_for_purchase_invoice_item(items, tax_template):
	for item in items:
		if item.input_taxed:
			item.au_tax_code = "AUPINPTAX"
		elif item.private_use:
			item.au_tax_code = "AUPPVTUSE"
		else:
			update_tax_code_for_item(item, tax_template)


def update_tax_code_for_item(item, tax_template):
	if item.item_tax_template:
		item_tax_template = frappe.db.get_value("Item Tax Template", item.item_tax_template, "title")
	else:
		item_tax_template = ""

	tax_code = frappe.db.get_value(
		"AU Tax Determination",
		{
			"bp_tax_template": tax_template,
			"item_tax_template": item_tax_template,
		},
		"tax_code",
	)
	item.au_tax_code = tax_code


# update au_tax_code for Taxes and Charges
def update_tax_code_for_tax(tax, tax_template):
	if tax.get("au_tax_code") == OUTSIDE_BAS_CODE:
		if error := exclusion_error(tax):
			frappe.throw(error)
		return
	tax_code = frappe.db.get_value(
		"AU Tax Determination",
		{"bp_tax_template": tax_template, "item_tax_template": ""},
		"tax_code",
	)
	tax.au_tax_code = tax_code


def on_cancel(doc, event):
	frappe.db.delete(
		"AU BAS Entry", {"company": doc.company, "voucher_type": doc.doctype, "voucher_no": doc.name}
	)


def on_save(doc, event):
	if doc.doctype != "Sales Invoice" or not is_enabled(doc.company):
		return
	# Purchase eligibility changes our claim, not the supplier's GST charge.
	for item in doc.items:
		if not item.input_taxed:
			continue
		if not item.item_tax_template:
			frappe.throw(
				_(
					"Item Tax Template is mandatory when 'Input-taxed Sales' is checked, "
					"because GST cannot be charged on these sales. "
					"Please select an Exempt Item Tax Template."
				)
			)
		if frappe.db.exists(
			"Item Tax Template Detail",
			{"parent": item.item_tax_template, "tax_rate": ["!=", 0]},
		):
			frappe.throw(
				_("Item Tax Template must be Exempt only. Other Item Tax Templates are not allowed.")
			)
