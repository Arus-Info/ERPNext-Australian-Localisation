"""Reviewed GST reporting inputs. These documents never post accounting entries."""

from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_last_day, getdate

from erpnext_australian_localisation.overrides.company import require_enabled


class AUGSTReportingEvidence(Document):
	def validate(self):
		require_enabled(self.company)
		self.validate_references()
		self.validate_lines()
		self.validate_opening()
		self.validate_payment_consideration()
		self.validate_period_override()
		self.validate_import()
		self.validate_duplicates()

	def before_submit(self):
		self.require_manager()
		# Serialise evidence submission so concurrent copies cannot claim the same source.
		frappe.db.sql("select name from `tabCompany` where name = %s for update", (self.company,))
		self.validate()

	def before_cancel(self):
		self.require_manager()
		self.check_submitted_reports()

	def on_submit(self):
		self.invalidate_drafts()

	def on_cancel(self):
		self.invalidate_drafts()

	def require_manager(self):
		if frappe.session.user != "Administrator" and "Accounts Manager" not in frappe.get_roles():
			frappe.throw(
				_("An Accounts Manager must submit or cancel GST reporting evidence."), frappe.PermissionError
			)

	def validate_references(self):
		for prefix in ("source", "settlement"):
			doctype, name = self.get(prefix + "_type"), self.get(prefix + "_name")
			if bool(doctype) != bool(name):
				frappe.throw(_("Set both the {0} type and reference.").format(prefix))
			if not name:
				continue
			if doctype not in (
				"Sales Invoice",
				"Purchase Invoice",
				"Payment Entry",
				"Journal Entry",
				"Expense Claim",
			):
				frappe.throw(_("Unsupported accounting reference: {0}").format(doctype))
			source = frappe.get_doc(doctype, name)
			source.check_permission("read")
			if source.company != self.company or source.docstatus != 1:
				frappe.throw(_("References must be submitted documents in the evidence company."))
		if self.event_kind == "Source classification" and not self.source_name:
			frappe.throw(_("Source classification requires an accounting source."))
		if (
			self.event_kind == "Source classification"
			and self.evidence_type != "Opening tax position"
			and self.source_type in ("Sales Invoice", "Purchase Invoice")
		):
			frappe.throw(_("Use native invoice tax rows or opening tax evidence to classify an invoice."))
		if self.source_currency and self.source_currency != "AUD":
			if decimal(self.conversion_rate) <= 0:
				frappe.throw(_("A positive AUD conversion rate is required for foreign-currency evidence."))

	def validate_lines(self):
		from erpnext_australian_localisation.gst.reporting import LABELS

		if not self.lines:
			frappe.throw(
				_("Enter the supported BAS amounts, including explicit zero amounts when appropriate.")
			)
		for line in self.lines:
			if line.bas_label not in LABELS:
				frappe.throw(
					_("BAS label {0} is not an input label supported by this report.").format(line.bas_label)
				)
			amount = decimal(line.amount)
			prior = decimal(line.previously_attributed_amount)
			if self.evidence_type != "Opening tax position" and prior:
				frappe.throw(_("Previously attributed amounts apply only to opening tax positions."))
			if prior and (abs(prior) > abs(amount) or prior * amount < 0):
				frappe.throw(_("Previously attributed amounts must be within the signed opening amount."))
			if line.account and frappe.db.get_value("Account", line.account, "company") != self.company:
				frappe.throw(_("Each evidence account must belong to the evidence company."))

	def validate_opening(self):
		if self.evidence_type != "Opening tax position":
			return
		if self.source_type not in ("Sales Invoice", "Purchase Invoice") or not self.source_name:
			frappe.throw(_("Opening tax evidence requires a submitted opening invoice."))
		source = frappe.get_doc(self.source_type, self.source_name)
		if source.is_opening != "Yes":
			frappe.throw(_("The referenced invoice is not an opening invoice."))
		if self.prior_gst_basis not in ("Cash", "Non-cash"):
			frappe.throw(_("Confirm the GST accounting basis used before the opening date."))
		if getdate(self.effective_date) < getdate(source.posting_date):
			frappe.throw(_("The opening tax position must not predate the opening invoice posting date."))
		self.source_gross_amount = source.base_grand_total
		primary = {"G1"} if self.source_type == "Sales Invoice" else {"G10", "G11"}
		gross = sum((decimal(r.amount) for r in self.lines if r.bas_label in primary), Decimal(0))
		if abs(gross - decimal(self.source_gross_amount)) > Decimal("0.01"):
			frappe.throw(_("The primary BAS amounts must reconcile to the fixed opening invoice balance."))
		tax_label = "1A" if self.source_type == "Sales Invoice" else "1B"
		if not any(r.bas_label == tax_label for r in self.lines):
			frappe.throw(
				_("Opening tax evidence requires an explicit {0} amount, including zero if GST-free.").format(
					tax_label
				)
			)
		tax = sum((decimal(r.amount) for r in self.lines if r.bas_label == tax_label), Decimal(0))
		if abs(tax) > abs(gross) or tax * gross < 0:
			frappe.throw(_("The opening GST amount must be within the signed opening gross balance."))

	def validate_payment_consideration(self):
		if self.event_kind != "Source classification" or self.source_type != "Payment Entry":
			return
		payment = frappe.get_doc(self.source_type, self.source_name)
		if not any(decimal(r.amount) and not r.get("is_exchange_gain_loss") for r in payment.deductions):
			return
		refs = [r for r in payment.references if decimal(r.allocated_amount)]
		if (
			not refs
			or payment.unallocated_amount
			or any(
				r.reference_doctype not in ("Sales Invoice", "Purchase Invoice")
				or decimal(r.allocated_amount) <= 0
				for r in refs
			)
		):
			frappe.throw(
				_("Reviewed payment consideration requires fully allocated, positive invoice references.")
			)
		rate = (
			payment.source_exchange_rate
			if payment.payment_type == "Receive"
			else payment.target_exchange_rate
		)
		allocated = sum((decimal(r.allocated_amount) for r in refs), Decimal(0)) * decimal(rate)
		reviewed = decimal(self.source_gross_amount)
		if reviewed <= 0 or reviewed > allocated + Decimal("0.01"):
			frappe.throw(
				_("Enter positive reviewed AUD consideration no greater than the allocated invoice amount.")
			)

	def validate_import(self):
		if self.evidence_type == "Import GST" and not self.external_reference:
			frappe.throw(_("Import GST evidence requires an import declaration reference."))

	def validate_period_override(self):
		if self.event_kind != "Period override":
			return
		if self.evidence_type != "Tax adjustment" or self.source_type not in (
			"Sales Invoice",
			"Purchase Invoice",
		):
			frappe.throw(
				_("A period override must be a tax adjustment against an original sales or purchase invoice.")
			)
		source = frappe.get_doc(self.source_type, self.source_name)
		if source.get("is_return"):
			frappe.throw(
				_("Select the original invoice; the period override includes its linked credit notes.")
			)
		labels = {r.bas_label for r in self.lines}
		if self.source_type == "Sales Invoice":
			complete = {"G1", "1A"}.issubset(labels)
		else:
			complete = "1B" in labels and bool({"G10", "G11"} & labels)
		if not complete:
			frappe.throw(
				_(
					"A period override requires complete primary sales or purchase totals and explicit GST, including zero."
				)
			)
		self.override_period()

	def override_period(self):
		frequency = frappe.db.get_value(
			"AU BAS Reporting Period", {"company": self.company}, "reporting_period"
		)
		date = getdate(self.effective_date)
		if frequency == "Monthly":
			return date.replace(day=1), get_last_day(date)
		if frequency == "Quarterly":
			start = date.replace(month=((date.month - 1) // 3) * 3 + 1, day=1)
			return start, get_last_day(start.replace(month=start.month + 2))
		frappe.throw(_("Configure Monthly or Quarterly BAS reporting before entering a period override."))

	def validate_duplicates(self):
		checks = []
		if self.evidence_type == "Opening tax position":
			checks.append(
				dict(
					evidence_type=self.evidence_type,
					source_type=self.source_type,
					source_name=self.source_name,
				)
			)
		if self.event_kind == "Source classification":
			checks.append(
				dict(event_kind=self.event_kind, source_type=self.source_type, source_name=self.source_name)
			)
		if self.evidence_type == "Import GST":
			checks.append(dict(evidence_type=self.evidence_type, external_reference=self.external_reference))
		if self.event_kind == "Period override":
			start, end = self.override_period()
			checks.append(
				dict(
					event_kind=self.event_kind,
					source_type=self.source_type,
					source_name=self.source_name,
					effective_date=("between", (start, end)),
				)
			)
		for check in checks:
			filters = {"company": self.company, "docstatus": 1, "name": ("!=", self.name or ""), **check}
			if frappe.db.exists(self.doctype, filters):
				frappe.throw(_("Submitted GST evidence already covers this source or declaration."))

	def check_submitted_reports(self):
		filters = [{"evidence": self.name}]
		if self.get("event_kind") == "Source classification" and self.get("source_name"):
			# Consideration evidence can affect an invoice's settlement without becoming
			# a second report event. Protect that dependency through the native voucher.
			filters.extend(
				[
					{"voucher_type": self.source_type, "voucher_no": self.source_name},
					{"settlement_type": self.source_type, "settlement_name": self.source_name},
				]
			)
		rows = {
			name
			for query in filters
			for name in frappe.get_all("AU BAS Report Entry", filters=query, pluck="parent")
		}
		if rows and frappe.db.exists("AU BAS Report", {"name": ("in", rows), "docstatus": 1}):
			frappe.throw(
				_(
					"This evidence supports a submitted BAS. Record a later adjustment instead of cancelling it."
				)
			)

	def invalidate_drafts(self):
		for name in frappe.get_all(
			"AU BAS Report",
			filters={"company": self.company, "docstatus": 0, "end_date": (">=", self.effective_date)},
			pluck="name",
		):
			frappe.db.set_value(
				"AU BAS Report",
				name,
				{
					"reporting_status": "In Review",
					"source_fingerprint": "",
					"calculation_issues": _("GST evidence changed. Update BAS Data before validation."),
				},
			)


def decimal(value):
	try:
		result = Decimal(str(value or 0))
	except (InvalidOperation, ValueError):
		frappe.throw(_("GST amounts must be valid numbers."))
	if not result.is_finite():
		frappe.throw(_("GST amounts must be finite numbers."))
	return result
