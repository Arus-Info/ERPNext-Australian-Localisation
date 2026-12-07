frappe.ui.form.on("Journal Entry", {
	refresh: update_gst_controls,
	company: update_gst_controls,
	is_opening: update_gst_controls,
});

async function update_gst_controls(frm) {
	const company = frm.doc.company;
	for (const label of ["Calculate GST", "Submit for GST review", "Undo GST calculation"]) frm.remove_custom_button(__(label));
	frm._au_gst_setup = null;
	if (!company) return;
	const { message: setup } = await frappe.call({
		method: "erpnext_australian_localisation.gst.journal_entry.get_setup", args: { company },
	});
	if (frm.doc.company !== company) return;
	frm._au_gst_setup = setup;
	frm.fields_dict.accounts.grid.update_docfield_property("au_tax_code", "hidden", !setup.enabled);
	if (!setup.enabled || frm.doc.docstatus !== 0 || frm.doc.is_opening === "Yes") return;
	frm.add_custom_button(__("Calculate GST"), () => show_gst_preview(frm));
	if (!frm.is_new() && frappe.user.has_role("Accounts Manager")) {
		frm.add_custom_button(__("Submit for GST review"), () => show_review_dialog(frm));
	}
}

function show_gst_preview(frm) {
	const tax_accounts = new Set(frm._au_gst_setup.accounts.filter(a => a.account_type === "Tax").map(a => a.name));
	const has_tax = frm.doc.accounts.some(row => tax_accounts.has(row.account) && row.au_tax_code !== "AUNOSCOPE");
	const dialog = new frappe.ui.Dialog({
		title: __("Preview journal GST"),
		fields: [{
			fieldname: "amounts_are", fieldtype: "Select", label: __("Amounts entered on business rows"),
			options: ["Tax inclusive", "Tax exclusive"], default: has_tax ? "Tax exclusive" : "Tax inclusive", reqd: 1,
			description: __("Tax inclusive means the amount includes GST. Existing GST rows mean your business rows already show net amounts; use Tax exclusive. The bank amount stays unchanged."),
		}],
		primary_action_label: __("Preview"),
		async primary_action(values) {
			const input = JSON.stringify(frm.doc.accounts);
			const { message: result } = await frappe.call({
				method: "erpnext_australian_localisation.gst.journal_entry.calculate_gst",
				args: { doc: frm.doc, tax_inclusive: values.amounts_are === "Tax inclusive" }, freeze: true,
			});
			if (JSON.stringify(frm.doc.accounts) !== input) return;
			dialog.hide();
			show_calculated_rows(frm, result, input);
		},
	});
	dialog.show();
}

function show_calculated_rows(frm, result, input) {
	const money = value => format_currency(value, frm.doc.company_currency || "AUD");
	const rows = result.accounts.map(row => `<tr><td>${frappe.utils.escape_html(row.account)}</td><td>${money(row.debit)}</td><td>${money(row.credit)}</td></tr>`).join("");
	const dialog = new frappe.ui.Dialog({
		title: __("Review GST postings"),
		fields: [{ fieldname: "preview", fieldtype: "HTML" }],
		primary_action_label: __("Apply to draft"),
		primary_action() {
			if (JSON.stringify(frm.doc.accounts) !== input) {
				frappe.msgprint(__("The journal changed. Calculate GST again before applying it."));
				return;
			}
			set_rows(frm, result.accounts);
			const applied = JSON.stringify(frm.doc.accounts);
			frm.add_custom_button(__("Undo GST calculation"), () => {
				if (JSON.stringify(frm.doc.accounts) !== applied) {
					frappe.msgprint(__("Rows have changed since calculation. Review the amounts before recalculating; automatic undo would overwrite your changes."));
					return;
				}
				set_rows(frm, JSON.parse(input));
				frm.remove_custom_button(__("Undo GST calculation"));
			});
			dialog.hide();
		},
	});
	dialog.fields_dict.preview.$wrapper.html(`<p>${__("These rows will replace the draft rows. Nothing is submitted yet.")}</p><table class="table"><thead><tr><th>${__("Account")}</th><th>${__("Debit")}</th><th>${__("Credit")}</th></tr></thead><tbody>${rows}</tbody></table>`);
	dialog.show();
}

function set_rows(frm, rows) {
	frm.clear_table("accounts");
	for (const original of rows) {
		const row = { ...original };
		for (const key of ["name", "parent", "parenttype", "parentfield", "idx", "creation", "modified", "owner", "docstatus"]) delete row[key];
		frm.add_child("accounts", row);
	}
	frm.refresh_field("accounts");
	frm.dirty();
}

function show_review_dialog(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save your draft changes before submitting it for GST review."));
		return;
	}
	frappe.prompt({
		fieldname: "reason", fieldtype: "Small Text", label: __("Reason for GST review"), reqd: 1,
		description: __("This posts the saved journal to your ledger. Unresolved GST classification will still prevent BAS completion until reviewed."),
	}, async ({ reason }) => {
		await frappe.call({
			method: "erpnext_australian_localisation.gst.journal_review.submit_for_gst_review",
			args: { name: frm.doc.name, reason, modified: frm.doc.modified }, freeze: true,
		});
		await frm.reload_doc();
	}, __("Submit for GST review"), __("Submit journal"));
}

frappe.ui.form.on("Journal Entry Account", {
	async account(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.account || frm.doc.docstatus !== 0 || !frm._au_gst_setup?.enabled) return;
		const account = frm._au_gst_setup.accounts.find(a => a.name === row.account);
		const code = ["Bank", "Cash", "Tax"].includes(account?.account_type) ? "" : account?.au_tax_code || "";
		await frappe.model.set_value(cdt, cdn, "au_tax_code", code);
	},
});
