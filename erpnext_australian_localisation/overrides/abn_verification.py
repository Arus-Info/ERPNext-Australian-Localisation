import json
import re

import frappe
import requests
from frappe import _


@frappe.whitelist()
def fetch_and_update_abn(doctype: str, tax_id: str) -> dict:
	if not frappe.has_permission(doctype, "write"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	tax_id = tax_id.replace(" ", "")
	if not re.fullmatch(r"[0-9]{11}", tax_id):
		# same text as ABR: utils.js matches on it
		return {"success": False, "error": "Search text is not a valid ABN or ACN"}

	# the GUID is saved encrypted: read it on the server, it is never sent to the browser
	settings = frappe.get_cached_doc("AU Localisation Settings")
	guid = settings.get_password("abn_lookup_guid", raise_exception=False)
	if not guid:
		frappe.throw(
			_(
				"Please set ABN Lookup GUID in <a href='/desk/au-localisation-settings/' target='_blank'>AU Localisation Settings</a>"
			)
		)

	try:
		response = requests.get(
			"https://abr.business.gov.au/json/AbnDetails.aspx",
			params={"abn": tax_id, "guid": guid},
			timeout=20,
		)
		response.raise_for_status()
		# JSONP → JSON
		data = json.loads(response.text.strip().removeprefix("callback(").removesuffix(")"))
	except (requests.RequestException, ValueError) as e:
		# log only the error type: the full error can contain the GUID
		frappe.log_error("ABN lookup failed", type(e).__name__)
		return {"success": False, "error": _("ABN lookup service is unavailable, please try again")}

	message = (data.get("Message") or "").strip()

	if message:
		return {"success": False, "error": message}
	return {
		"success": True,
		"entity_name": data.get("EntityName") or "",
		"business_name": ", ".join(data.get("BusinessName") or [])[:140],
		"abn_status": data.get("AbnStatus") or "",
		"abn_effective_from": data.get("AbnStatusEffectiveFrom") or "",
		"address_postcode": data.get("AddressPostcode") or "",
		"address_state": data.get("AddressState") or "",
	}
