const DOCTYPE = window.cur_frm.doctype;

frappe.ui.form.on(DOCTYPE, {
	refresh: toggle_tax_fields,
	company: toggle_tax_fields
});

async function toggle_tax_fields(frm) {
	const show = await au_localisation.form_enabled(frm);
	for (const [table, names] of Object.entries({
		items: ["input_taxed", "private_use", "au_tax_code", "au_tax_description"],
		taxes: ["au_tax_code"]
	})) {
		const grid = frm.fields_dict[table]?.grid;
		for (const field of names) {
			if (grid?.docfields.some((df) => df.fieldname === field))
				grid.toggle_display(field, show);
		}
	}
}

frappe.ui.form.on(DOCTYPE + " Item", {
	async input_taxed(frm, cdt, cdn) {
		if (!(await au_localisation.form_enabled(frm))) return;
		if (cdt.includes("Sales") || cdt.includes("Delivery Note")) {
			update_sales_item_tax_template(frm, cdt, cdn);
		}
		if (cdt.includes("Purchase")) {
			update_purchase_item_tax_template(frm, cdt, cdn);
		}
	},

	async private_use(frm, cdt, cdn) {
		if (!(await au_localisation.form_enabled(frm))) return;
		update_purchase_item_tax_template(frm, cdt, cdn);
	}
});

function get_item_tax_template(frm, cdt, cdn) {
	const company = frm.doc.company;
	let item = locals[cdt][cdn];
	if (item.item_code && item.rate) {
		frappe.call({
			method: "erpnext.stock.get_item_details.get_item_tax_template",
			args: {
				args: {
					item_code: item.item_code,
					company: frm.doc.company,
					base_net_rate: item.base_net_rate,
					tax_category: frm.doc.tax_category,
					item_tax_template: item.item_tax_template,
					posting_date: frm.doc.posting_date,
					bill_date: frm.doc.bill_date,
					transaction_date: frm.doc.transaction_date
				}
			},
			callback: function (r) {
				if (frm.doc.company !== company) return;
				const item_tax_template = r.message;
				frappe.model.set_value(cdt, cdn, "item_tax_template", item_tax_template);
			}
		});
	}
}

function update_sales_item_tax_template(frm, cdt, cdn) {
	const company = frm.doc.company;
	const row = locals[cdt][cdn];
	if (!row.input_taxed) {
		get_item_tax_template(frm, cdt, cdn);
	} else {
		frappe.db
			.get_list("Item Tax Template", {
				filters: { title: "GST Exempt Sales", company: frm.doc.company },
				pluck: "name"
			})
			.then((data) => {
				if (frm.doc.company !== company) return;
				frappe.model.set_value(cdt, cdn, "item_tax_template", data[0]);
			});
	}
}

function update_purchase_item_tax_template(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (row.input_taxed && row.private_use) {
		frappe.model.set_value(cdt, cdn, "input_taxed", 0);
		frappe.model.set_value(cdt, cdn, "private_use", 0);
		frappe.throw(
			__(
				"A {0} cannot be classified as both 'Purchases for private use / not income tax deductible' and 'Purchase for Input-taxed Sales.",
				[cdt]
			)
		);
	}
	// Claim eligibility does not change the GST charged by the supplier.
}
