# Copyright (c) 2025, frappe.dev@arus.co.in and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AUSimplerBASReportSetup(Document):
	def validate(self):
		accounts = [row.account for row in self.accounts_g1] + [
			self.account_1a,
			self.account_1b,
			self.ato_payment_clearing_account,
			self.rounding_off_account,
		]
		for account in filter(None, accounts):
			if frappe.db.get_value("Account", account, "is_group"):
				frappe.throw(_("{0} is a group account. Please select a ledger account.").format(account))

		settlement_accounts = {
			"ato_payment_clearing_account": self.ato_payment_clearing_account,
			"rounding_off_account": self.rounding_off_account,
		}
		for fieldname, account in settlement_accounts.items():
			if not account:
				continue
			label = _(self.meta.get_label(fieldname))
			if frappe.db.get_value("Account", account, "company") != self.company:
				frappe.throw(_("{0} {1} doesn't belong to company {2}").format(label, account, self.company))
			if account in (self.account_1a, self.account_1b):
				frappe.throw(_("{0} can't be the same as the 1A or 1B account").format(label))

		if self.rounding_off_account and frappe.db.get_value(
			"Account", self.rounding_off_account, "root_type"
		) not in ("Expense", "Income"):
			frappe.throw(_("BAS Rounding Off Account must be an Expense or Income account"))

		if (
			self.ato_payment_clearing_account
			and self.ato_payment_clearing_account == self.rounding_off_account
		):
			frappe.throw(_("ATO Payment Clearing Account and BAS Rounding Off Account must be different"))
