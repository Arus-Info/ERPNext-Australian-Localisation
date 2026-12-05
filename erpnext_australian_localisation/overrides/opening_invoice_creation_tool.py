"""Native opening invoices and reviewed GST evidence in one atomic import."""

import frappe
from frappe import _
from frappe.utils import cint, escape_html, getdate

from erpnext_australian_localisation.gst.opening_ledger import add_opening_taxes, verify_opening_posting
from erpnext_australian_localisation.overrides.company import require_enabled


@frappe.whitelist(methods=["POST"])
def create_with_gst(tool, reviews, confirmed=False):
	"""The reviewed action submits both records; no invoice-only partial success."""
	if not cint(confirmed):
		frappe.throw(_("Review and confirm the opening invoices and GST before importing."))
	if frappe.session.user != "Administrator" and "Accounts Manager" not in frappe.get_roles():
		frappe.throw(_("An Accounts Manager must approve the GST import."), frappe.PermissionError)
	importer = OpeningGSTImport(frappe.parse_json(tool), frappe.parse_json(reviews))
	return importer.run()


class OpeningGSTImport:
	def __init__(self, tool, reviews):
		# Accept only real input fields, never caller-supplied flags or document state.
		self.tool = frappe.get_doc(
			{
				"doctype": "Opening Invoice Creation Tool",
				**{
					key: tool.get(key)
					for key in ("company", "invoice_type", "cost_center", "project", "create_missing_party")
				},
			}
		)
		fields = frappe.get_meta("Opening Invoice Creation Tool Item").get_valid_columns()
		for row in tool.get("invoices", []):
			self.tool.append(
				"invoices",
				{
					key: row.get(key)
					for key in fields
					if key
					not in (
						"name",
						"parent",
						"parenttype",
						"parentfield",
						"docstatus",
						"owner",
						"creation",
						"modified",
						"modified_by",
						"idx",
					)
				},
			)
		self.reviews = [frappe._dict(row) for row in reviews]

	def run(self):
		self.check_access()
		# Serialise duplicate-reference checks and invoice creation for this company.
		frappe.db.sql("select name from `tabCompany` where name=%s for update", self.tool.company)
		savepoint = "au_opening_" + frappe.generate_hash(length=10)
		frappe.db.savepoint(savepoint)
		old_import, old_mute = frappe.flags.in_import, frappe.flags.mute_emails
		try:
			frappe.flags.in_import = frappe.flags.mute_emails = True
			invoices = self.tool.get_invoices()
			self.validate_reviews(invoices)
			return [
				self.create_pair(invoice, review)
				for invoice, review in zip(invoices, self.reviews, strict=True)
			]
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			raise
		finally:
			frappe.flags.in_import, frappe.flags.mute_emails = old_import, old_mute

	def check_access(self):
		self.tool.check_permission("write")
		frappe.get_doc("Company", self.tool.company).check_permission("read")
		require_enabled(self.tool.company)
		if self.tool.invoice_type not in ("Sales", "Purchase"):
			frappe.throw(_("Choose Sales or Purchase invoices."))
		for doctype in (self.tool.invoice_type + " Invoice", "AU GST Reporting Evidence"):
			for permission in ("create", "submit"):
				frappe.has_permission(doctype, permission, throw=True)
		if not self.tool.invoices or len(self.tool.invoices) != len(self.reviews):
			frappe.throw(_("Provide one GST review for every opening invoice."))

	def validate_reviews(self, invoices):
		from erpnext_australian_localisation.gst.configuration import get_basis_for_date

		numbers = set()
		for invoice, review in zip(invoices, self.reviews, strict=True):
			number = invoice.invoice_number
			if not number or number != review.get("invoice_number") or number in numbers:
				frappe.throw(_("Each row needs a unique original invoice number matching its GST review."))
			numbers.add(number)
			if frappe.db.exists(invoice.doctype, number) or frappe.db.exists(
				"AU GST Reporting Evidence",
				{
					"company": invoice.company,
					"source_type": invoice.doctype,
					"external_reference": number,
					"docstatus": ["!=", 2],
				},
			):
				frappe.throw(_("Invoice {0} already exists. No duplicate was imported.").format(number))
			if (
				invoice.currency != "AUD"
				or frappe.get_cached_value("Company", invoice.company, "default_currency") != "AUD"
			):
				frappe.throw(
					_(
						"This combined import supports AUD opening invoices. Review foreign-currency openings separately."
					)
				)
			if not review.get("original_date") or getdate(review.original_date) > getdate(
				invoice.posting_date
			):
				frappe.throw(_("Original invoice date must be on or before the opening posting date."))
			get_basis_for_date(invoice.company, invoice.posting_date)
			allowed = (
				{"G1", "G2", "G3", "G4", "1A"}
				if invoice.doctype == "Sales Invoice"
				else {"G10", "G11", "G13", "G14", "G15", "1B"}
			)
			if any(line.get("bas_label") not in allowed for line in review.get("lines", [])):
				frappe.throw(
					_("Use only sales labels for sales openings and purchase labels for purchase openings.")
				)
			file = self.get_attachment(review)
			file.check_permission("read")
			if not file.is_private:
				frappe.throw(_("Upload the original invoice as a private attachment."))

	def get_attachment(self, review):
		name = frappe.db.get_value("File", {"file_url": review.get("attachment")}, "name")
		if not name:
			frappe.throw(_("Upload the original invoice PDF before importing."))
		file = frappe.get_doc("File", name)
		file.check_permission("read")
		if not file.file_name.lower().endswith(".pdf") or not file.get_content().startswith(b"%PDF-"):
			frappe.throw(_("The supporting document must be an invoice PDF."))
		return file

	def create_pair(self, values, review):
		invoice = frappe.get_doc(values)
		gross = add_opening_taxes(invoice, review)
		invoice.posting_time = "00:00:00"
		if invoice.doctype == "Purchase Invoice":
			invoice.bill_date = review.original_date
		invoice.remarks = _("Opening balance for original invoice {0}, dated {1}.").format(
			values.invoice_number, getdate(review.original_date)
		)
		invoice.items[0].description += "<br>" + escape_html(invoice.remarks)
		# Match the native opening importer: historical balances have no price list.
		invoice.flags.ignore_mandatory = True
		invoice.flags.dont_auto_add_taxes = True
		invoice.insert(set_name=values.invoice_number)
		invoice.submit()
		verify_opening_posting(invoice, gross)
		file = self.attach_to_invoice(review, invoice)
		evidence = frappe.get_doc(
			dict(
				doctype="AU GST Reporting Evidence",
				company=invoice.company,
				evidence_type="Opening tax position",
				event_kind="Source classification",
				effective_date=invoice.posting_date,
				source_type=invoice.doctype,
				source_name=invoice.name,
				prior_gst_basis=review.get("prior_gst_basis"),
				external_reference=values.invoice_number,
				source_currency="AUD",
				conversion_rate=1,
				evidence_attachment=file.file_url,
				explanation=invoice.remarks + " " + (review.get("explanation") or ""),
				lines=[
					{
						key: row.get(key)
						for key in ("bas_label", "amount", "previously_attributed_amount", "account")
					}
					for row in review.get("lines", [])
				],
			)
		).insert()
		evidence.submit()
		return dict(
			invoice=invoice.name, doctype=invoice.doctype, evidence=evidence.name, attachment=file.name
		)

	def attach_to_invoice(self, review, invoice):
		file = self.get_attachment(review)
		# Never steal an attachment from another document or user.
		if file.attached_to_name or file.owner != frappe.session.user:
			file = frappe.get_doc(
				dict(doctype="File", file_name=file.file_name, file_url=file.file_url, is_private=1)
			)
		file.attached_to_doctype = invoice.doctype
		file.attached_to_name = invoice.name
		file.attached_to_field = None
		file.save()
		return file
