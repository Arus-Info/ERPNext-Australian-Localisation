"""Explicit agency disbursements carried on native invoice charge rows."""

import frappe

OUTSIDE_BAS_CODE = "AUNOSCOPE"


def exclusion_error(row):
	"""Only fixed balance-sheet charges can use the outside-scope classification."""
	account = frappe.get_cached_value(
		"Account", row.get("account_head"), ["root_type", "account_type"], as_dict=True
	)
	if (
		row.get("charge_type") != "Actual"
		or not account
		or account.root_type not in ("Asset", "Liability")
		or account.account_type in ("Tax", "Receivable", "Payable", "Bank", "Cash")
	):
		return "Outside BAS scope requires an Actual charge to a non-tax balance-sheet clearing account."
	return None
