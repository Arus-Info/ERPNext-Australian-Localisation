// Copyright (c) 2025, frappe.dev@arus.co.in and contributors
// For license information, see license.txt

const bas_controller =
	"erpnext_australian_localisation.erpnext_australian_localisation.doctype.au_bas_report.au_bas_report";

frappe.ui.form.on("AU BAS Report", {
	refresh(frm) {
		frm.set_query("company", () => ({
			filters: { country: "Australia", enable_australian_localisation: 1 }
		}));
		frm.set_df_property("net_gst", "label", __("Net GST: positive payable, negative refund"));
		frm.set_df_property("reporting_status", "read_only", !frm.doc.calculation_version);
		frm.set_df_property("_1a_warning", "options", "");
		frm.set_df_property("_1b_warning", "options", "");
		if (frm.doc.calculation_issues) {
			frm.set_intro(
				__("Resolve the listed GST evidence issues before validating this BAS."),
				"orange"
			);
		} else if (frm.doc.gst_basis) {
			frm.set_intro(__("GST accounting basis: {0}", [frm.doc.gst_basis]), "blue");
		} else {
			frm.set_intro(
				__(
					"Select the company's GST basis in AU Localisation Settings before calculating."
				),
				"orange"
			);
		}
		if (!frm.is_new() && frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Update BAS Data"), async () => {
				if (frm.is_dirty()) await frm.save();
				await frappe.call({
					method: `${bas_controller}.get_gst`,
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Calculating GST from source transactions")
				});
				await frm.reload_doc();
			});
		}
		if (!frm.is_new() && frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Check Source Changes"), async () => {
				const response = await frappe.call({
					method: `${bas_controller}.preview_gst`,
					args: { name: frm.doc.name },
					freeze: true
				});
				const result = response.message;
				const messages = result.issues.map((issue) =>
					frappe.utils.escape_html(`${issue.doctype} ${issue.name}: ${issue.message}`)
				);
				frappe.msgprint({
					title: __("GST source review"),
					indicator: result.changed || !result.valid ? "orange" : "green",
					message: [
						result.changed
							? __(
									"Source data changed. Review an amendment; this submitted report was not changed."
							  )
							: __("The stored calculation matches the current source data."),
						...messages
					].join("<br>")
				});
			});
		}
	},

	async company(frm) {
		await frm.trigger("update_report_settings");
	},

	async start_date(frm) {
		await frm.trigger("update_report_settings");
	},

	async update_report_settings(frm) {
		if (
			frm.doc.docstatus !== 0 ||
			!frm.doc.company ||
			!frm.doc.start_date ||
			frm.__setting_bas_period
		)
			return;
		frm.__setting_bas_period = true;
		try {
			const response = await frappe.call({
				method: `${bas_controller}.get_report_settings`,
				args: { company: frm.doc.company, start_date: frm.doc.start_date }
			});
			const settings = response.message;
			const unit = settings.reporting_period === "Monthly" ? "month" : "quarter";
			await frm.set_value({
				start_date: moment(frm.doc.start_date).startOf(unit).format("YYYY-MM-DD"),
				end_date: moment(frm.doc.start_date).endOf(unit).format("YYYY-MM-DD"),
				reporting_method: settings.reporting_method,
				gst_basis: settings.gst_basis,
				gst_basis_effective_from: settings.gst_basis_effective_from,
				reporting_status: "In Review"
			});
		} finally {
			frm.__setting_bas_period = false;
		}
	}
});
