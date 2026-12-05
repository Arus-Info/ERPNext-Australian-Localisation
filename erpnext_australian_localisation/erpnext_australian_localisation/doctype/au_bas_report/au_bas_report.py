# Copyright (c) 2025, frappe.dev@arus.co.in and contributors
# For license information, see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from erpnext_australian_localisation.overrides.company import require_enabled


class AUBASReport(Document):
	def validate(self):
		require_enabled(self.company)
		if getdate(self.start_date) > getdate(self.end_date):
			frappe.throw(_("The BAS end date must not precede its start date."))
		if self.docstatus == 0 and self.reporting_status == "Validated":
			from erpnext_australian_localisation.gst.reporting import check_current_calculation

			check_current_calculation(self)

	def before_submit(self):
		from erpnext_australian_localisation.gst.reporting import check_current_calculation

		if self.reporting_status != "Validated":
			frappe.throw(_("Only BAS Report at Validated state can be submitted"))
		check_current_calculation(self)

	def before_insert(self):
		require_enabled(self.company)
		if frappe.db.exists(
			"AU BAS Report",
			{
				"company": self.company,
				"docstatus": ["!=", 2],
				"start_date": ["<=", self.end_date],
				"end_date": [">=", self.start_date],
			},
		):
			frappe.throw(_("BAS Report found for this period"))
		self.reporting_status = "In Review"


@frappe.whitelist()
def get_gst(name):
	"""Replace a draft calculation using its company's dated GST basis."""
	from erpnext_australian_localisation.gst.reporting import update_report

	doc = frappe.get_doc("AU BAS Report", name)
	doc.check_permission("write")
	require_enabled(doc.company)
	if doc.docstatus != 0:
		frappe.throw(_("A submitted or cancelled BAS report cannot be recalculated. Amend it instead."))
	update_report(doc)
	doc.save()
	return {"name": doc.name, "issues": doc.calculation_issues, "gst_basis": doc.gst_basis}


@frappe.whitelist()
def preview_gst(name):
	"""Read-only comparison, including for an already submitted BAS."""
	from erpnext_australian_localisation.gst.reporting import preview_report

	doc = frappe.get_doc("AU BAS Report", name)
	doc.check_permission("read")
	require_enabled(doc.company)
	return preview_report(doc)


@frappe.whitelist()
def get_report_settings(company, start_date):
	from erpnext_australian_localisation.gst.configuration import get_basis_for_date

	frappe.get_doc("Company", company).check_permission("read")
	require_enabled(company)
	settings = frappe.db.get_value(
		"AU BAS Reporting Period",
		{"company": company},
		["reporting_period", "reporting_method"],
		as_dict=True,
	)
	if not settings:
		frappe.throw(_("Configure BAS reporting for this company in AU Localisation Settings."))
	basis = get_basis_for_date(company, start_date)
	settings.update({"gst_basis": basis.basis, "gst_basis_effective_from": basis.date})
	return settings


@frappe.whitelist()
def get_quaterly_start_end_date(start_date):
	from frappe.utils.data import get_quarter_ending, get_quarter_start

	return get_quarter_start(start_date), get_quarter_ending(start_date)
