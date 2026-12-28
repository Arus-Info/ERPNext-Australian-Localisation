import frappe
from frappe import _

from erpnext_australian_localisation.erpnext_australian_localisation.doctype.payment_batch.payment_batch import (
	_send_remittance_email,
)


@frappe.whitelist()
def check_party_email(docname: str, party_type: str):
	# party, party_name = frappe.db.get_value("Payment Entry", docname, ["party", "party_name"])
	entry = frappe.db.get_value(
		"Payment Entry",
		docname,
		["party", "party_name"],
		as_dict=True,
	)
	email = frappe.db.get_value(
		"Contact",
		{"link_doctype": party_type, "link_name": entry.party, "is_primary_contact": 1},
		"email_id",
	)
	if not email:
		action = _("Remittance Advice") if party_type == "Supplier" else _("Payment Receipt")
		frappe.throw(
			_(
				"Please set a Primary Contact with email address in the {0} master for {1} to send the {2}"
			).format(party_type, entry.party_name, action)
		)
	return True


@frappe.whitelist()
def send_payment_receipt(docname: str):
	doc = frappe.get_doc("Payment Entry", docname)

	template = frappe.get_cached_value(
		"AU Localisation Settings", "AU Localisation Settings", "payment_receipt_template"
	)
	if not template:
		frappe.throw(
			_(
				"Please set a Payment Receipt Template in <a href='/desk/au-localisation-settings/' target='_blank'>AU Localisation Settings</a>"
			)
		)

	email = frappe.db.get_value(
		"Contact",
		{"link_doctype": "Customer", "link_name": doc.party, "is_primary_contact": 1},
		"email_id",
	)

	pe_dict = doc.as_dict()

	template_data = frappe.get_attr("frappe.email.doctype.email_template.email_template.get_email_template")(
		template_name=template,
		doc=frappe.as_json(pe_dict),
	)

	if not template_data:
		frappe.throw(_("Could not render email template"))

	frappe.get_attr("frappe.core.doctype.communication.email.make")(
		doctype="Payment Entry",
		name=docname,
		recipients=email,
		subject=template_data.get("subject"),
		content=template_data.get("message"),
		send_email=1,
		print_format="Payment Receipt",
		print_letterhead=1,
		print_language="en",
		add_css=1,
	)

	return True


@frappe.whitelist()
def send_remittance_email(docname: str):
	template = frappe.get_cached_value(
		"AU Localisation Settings", "AU Localisation Settings", "remittance_advice_template"
	)
	if not template:
		frappe.throw(
			_(
				"Please set a Remittance Advice Template in <a href='/desk/au-localisation-settings/' target='_blank'>AU Localisation Settings</a>"
			)
		)
	party = frappe.db.get_value(
		"Payment Entry",
		docname,
		"party",
	)

	email = frappe.db.get_value(
		"Contact",
		{"link_doctype": "Supplier", "link_name": party, "is_primary_contact": 1},
		"email_id",
	)

	if email:
		_send_remittance_email(
			payment_entry=docname,
			email=email,
			template=template,
		)
	return True
