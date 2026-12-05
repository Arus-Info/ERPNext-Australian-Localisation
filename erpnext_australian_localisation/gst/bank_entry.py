"""GST preparation for native bulk bank entries; ERPNext owns posting and matching."""

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	create_bank_entry_and_reconcile,
)
from frappe import _

from .journal_entry import calculate_gst


@frappe.whitelist(methods=["POST"])
def create_bulk_bank_entries(bank_transactions, account, au_tax_code=None):
	names = frappe.parse_json(bank_transactions) if isinstance(bank_transactions, str) else bank_transactions
	if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
		frappe.throw(_("Select bank transactions to reconcile."))
	if len(set(names)) != len(names):
		frappe.throw(_("A bank transaction can only be selected once."))
	transactions = {}
	for name in sorted(names):
		transaction = frappe.get_doc("Bank Transaction", name, for_update=True)
		transaction.check_permission("write")
		if transaction.docstatus != 1 or transaction.unallocated_amount <= 0:
			frappe.throw(
				_("{0} is no longer available for reconciliation. Refresh the transaction list.").format(name)
			)
		transactions[name] = transaction
	result = []
	for name in names:
		transaction = transactions[name]
		bank = frappe.get_doc("Bank Account", transaction.bank_account)
		bank.check_permission("read")
		company = frappe.get_cached_value("Account", bank.account, "company")
		value = transaction.unallocated_amount
		withdrawal = transaction.withdrawal > 0
		prepared = calculate_gst(
			dict(
				doctype="Journal Entry",
				company=company,
				posting_date=transaction.date,
				accounts=[
					dict(
						account=bank.account,
						bank_account=bank.name,
						debit=0 if withdrawal else value,
						credit=value if withdrawal else 0,
					),
					dict(
						account=account,
						debit=value if withdrawal else 0,
						credit=0 if withdrawal else value,
						au_tax_code=au_tax_code,
					),
				],
			),
			tax_inclusive=True,
			amounts_in="Company currency",
		)
		result.append(
			create_bank_entry_and_reconcile(
				bank_transaction_name=name,
				cheque_date=transaction.date,
				posting_date=transaction.date,
				cheque_no=(transaction.reference_number or transaction.description or name)[:140],
				user_remark=transaction.description,
				entries=prepared["accounts"],
				voucher_type="Credit Card Entry" if bank.is_credit_card else "Bank Entry",
			)
		)
	return result
