// Review GST once while using ERPNext's existing opening-invoice staging table.
frappe.ui.form.on("Opening Invoice Creation Tool", {
	refresh: setup_gst_import,
	company: setup_gst_import
});

async function setup_gst_import(frm) {
	const label = __("Create Invoices with GST");
	frm.remove_custom_button(label);
	const company = frm.doc.company;
	if (!company) return;
	const { message } = await frappe.db.get_value(
		"Company",
		company,
		"enable_australian_localisation"
	);
	if (company === frm.doc.company && message?.enable_australian_localisation) {
		frm.add_custom_button(label, () => review_gst_import(frm));
	}
}

async function review_gst_import(frm) {
	const tool = JSON.parse(JSON.stringify(frm.doc));
	if (!tool.invoices?.length) {
		frappe.msgprint(__("Add the opening invoices to the table first."));
		return;
	}
	const { message: setup } = await frappe.db.get_value(
		"AU Simpler BAS Report Setup",
		{ company: tool.company },
		["account_1a", "account_1b"]
	);
	const fields = [
		{
			fieldtype: "HTML",
			options: `<p>${__(
				"This action posts unreported GST to the selected ledger accounts, keeps the invoice total unchanged and submits the GST evidence. GST must not also be included in an opening journal. For previously reported GST or a complete opening trial balance, use the native opening importer and reconcile the existing GST balances. No migration emails are sent."
			)}</p>`
		}
	];
	tool.invoices.forEach((row, index) => {
		const prefix = `row_${index}_`;
		fields.push(
			{
				fieldtype: "Section Break",
				label: `${row.invoice_number || __("Missing invoice number")} — ${
					row.party || row.party_name || ""
				}`
			},
			{
				fieldtype: "Date",
				fieldname: prefix + "original_date",
				label: __("Original Invoice Date"),
				reqd: 1
			},
			{
				fieldtype: "Select",
				fieldname: prefix + "prior_gst_basis",
				label: __("GST Basis Before Opening"),
				options: "\nCash\nNon-cash",
				reqd: 1
			},
			{
				fieldtype: "Attach",
				fieldname: prefix + "attachment",
				label: __("Original Invoice PDF"),
				reqd: 1,
				options: {
					make_attachments_public: false,
					allow_toggle_private: false,
					restrictions: { allowed_file_types: [".pdf"] }
				}
			},
			{
				fieldtype: "Small Text",
				fieldname: prefix + "explanation",
				label: __("Review Notes"),
				description: __(
					"Explain any prior reporting, partial settlement, or unusual tax classification."
				)
			},
			{
				fieldtype: "Table",
				fieldname: prefix + "lines",
				label: __("GST Breakdown (AUD)"),
				reqd: 1,
				in_place_edit: true,
				data: [
					{
						bas_label: tool.invoice_type === "Sales" ? "G1" : "G11",
						amount: row.outstanding_amount,
						previously_attributed_amount: 0
					},
					{
						bas_label: tool.invoice_type === "Sales" ? "1A" : "1B",
						amount: 0,
						account:
							setup?.[tool.invoice_type === "Sales" ? "account_1a" : "account_1b"],
						previously_attributed_amount: 0
					}
				],
				fields: [
					{
						fieldname: "bas_label",
						label: __("BAS Label"),
						fieldtype: "Select",
						options: "G1\nG2\nG3\nG4\nG10\nG11\nG13\nG14\nG15\n1A\n1B",
						in_list_view: 1,
						reqd: 1,
						columns: 2
					},
					{
						fieldname: "amount",
						label: __("Amount AUD"),
						fieldtype: "Currency",
						options: "AUD",
						in_list_view: 1,
						columns: 2
					},
					{
						fieldname: "previously_attributed_amount",
						label: __("Previously Reported AUD"),
						fieldtype: "Currency",
						options: "AUD",
						in_list_view: 1,
						columns: 2
					},
					{
						fieldname: "account",
						label: __("GST Ledger Account"),
						fieldtype: "Link",
						options: "Account",
						in_list_view: 1,
						columns: 4,
						get_query: () => ({
							filters: {
								company: tool.company,
								account_type: "Tax",
								is_group: 0,
								disabled: 0,
								report_type: "Balance Sheet"
							}
						})
					}
				]
			}
		);
	});
	fields.push({
		fieldname: "confirmed",
		fieldtype: "Check",
		label: __(
			"I reviewed the amounts and accounts, and this GST is not already included in opening balances."
		),
		reqd: 1
	});
	const dialog = new frappe.ui.Dialog({
		title: __("Review Opening Invoices and GST"),
		size: "extra-large",
		fields,
		primary_action_label: __("Create and Submit"),
		async primary_action(values) {
			if (!values.confirmed) return;
			const reviews = tool.invoices.map((row, index) => {
				const prefix = `row_${index}_`;
				return {
					invoice_number: row.invoice_number,
					original_date: values[prefix + "original_date"],
					prior_gst_basis: values[prefix + "prior_gst_basis"],
					attachment: values[prefix + "attachment"],
					explanation: values[prefix + "explanation"],
					lines: values[prefix + "lines"]
				};
			});
			dialog.disable_primary_action();
			try {
				const { message } = await frappe.call({
					method: "erpnext_australian_localisation.overrides.opening_invoice_creation_tool.create_with_gst",
					args: { tool, reviews, confirmed: 1 },
					freeze: true,
					freeze_message: __("Creating opening invoices and GST evidence…")
				});
				dialog.hide();
				frm.clear_table("invoices");
				frm.refresh_field("invoices");
				frappe.msgprint({
					title: __("Opening Invoices Submitted"),
					indicator: "green",
					message: message
						.map(
							(row) =>
								`${frappe.utils.get_form_link(
									row.doctype,
									row.invoice,
									true
								)} — ${frappe.utils.get_form_link(
									"AU GST Reporting Evidence",
									row.evidence,
									true
								)}`
						)
						.join("<br>")
				});
			} finally {
				dialog.enable_primary_action();
			}
		}
	});
	dialog.show();
}
