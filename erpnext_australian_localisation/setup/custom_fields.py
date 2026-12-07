CUSTOM_FIELDS = {
	"Account": [
		{
			"fieldname": "au_tax_code",
			"label": "Default AU Tax Treatment",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"insert_after": "tax_rate",
			"module": "ERPNext Australian Localisation",
			"description": "Suggested treatment for new journal rows. Existing postings keep their saved treatment.",
		}
	],
	"Journal Entry Account": [
		{
			"fieldname": "au_tax_code",
			"label": "AU Tax Treatment",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"insert_after": "account",
			"in_list_view": 1,
			"module": "ERPNext Australian Localisation",
			"description": "Classifies this posting for Australian BAS. Calculate GST to prepare tax postings before submission.",
		}
	],
	"Company": [
		{
			"fieldname": "enable_australian_localisation",
			"label": "Enable Australian Localisation",
			"fieldtype": "Check",
			"default": "0",
			"insert_after": "country",
			"module": "ERPNext Australian Localisation",
			"description": "Enable Australian workflows for this accounting book.",
		}
	],
	("Sales Invoice Item", "Purchase Invoice Item"): [
		{
			"fieldname": "au_tax_code",
			"label": "AU Tax Code",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"read_only": 1,
			"insert_after": "item_tax_template",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "au_tax_description",
			"label": "AU Tax Description",
			"fieldtype": "Data",
			"fetch_from": "au_tax_code.tax_description",
			"read_only": 1,
			"insert_after": "au_tax_code",
			"module": "ERPNext Australian Localisation",
		},
	],
	"Sales Invoice Item": [
		{
			"fieldname": "input_taxed",
			"label": "Input-taxed Sales",
			"fieldtype": "Check",
			"insert_after": "au_tax_description",
			"module": "ERPNext Australian Localisation",
		}
	],
	"Purchase Invoice Item": [
		{
			"fieldname": "input_taxed",
			"label": "Purchase for Input-taxed Sales",
			"fieldtype": "Check",
			"insert_after": "au_tax_description",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "private_use",
			"label": " Purchase for private use / not income tax deductible",
			"fieldtype": "Check",
			"insert_after": "input_taxed",
			"module": "ERPNext Australian Localisation",
		},
	],
	"Sales Taxes and Charges": [
		{
			"fieldname": "au_tax_code",
			"label": "AU Tax Code",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"insert_after": "account_head",
			"read_only": 0,
			"description": "Use AUNOSCOPE only for confirmed agency disbursements on Actual clearing-account charges. Other codes follow the tax template.",
			"module": "ERPNext Australian Localisation",
		}
	],
	"Purchase Taxes and Charges": [
		{
			"fieldname": "au_tax_code",
			"label": "AU Tax Code",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"insert_after": "is_tax_withholding_account",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		}
	],
	("Sales Order Item", "Delivery Note Item"): [
		{
			"fieldname": "input_taxed",
			"label": "Input-taxed Sales",
			"fieldtype": "Check",
			"insert_after": "item_tax_template",
			"module": "ERPNext Australian Localisation",
		},
	],
	("Purchase Receipt Item", "Purchase Order Item"): [
		{
			"fieldname": "input_taxed",
			"label": "Purchase for Input-taxed Sales",
			"fieldtype": "Check",
			"insert_after": "item_tax_template",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "private_use",
			"label": " Purchase for private use / not income tax deductible",
			"fieldtype": "Check",
			"insert_after": "input_taxed",
			"module": "ERPNext Australian Localisation",
		},
	],
}

HRMS_CUSTOM_FIELDS = {
	"Expense Claim Detail": [
		{
			"fieldname": "au_tax_code",
			"label": "AU Tax Code",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"insert_after": "expense_date",
			"module": "ERPNext Australian Localisation",
		}
	],
	"Expense Taxes and Charges": [
		{
			"fieldname": "au_tax_code",
			"label": "AU Tax Code",
			"fieldtype": "Link",
			"options": "AU Tax Code",
			"insert_after": "total",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		}
	],
}

CUSTOM_FIELDS_FOR_BANK_FILE = {
	"Supplier": [
		{
			"fieldname": "section_break_au_localisation",
			"label": "AU Localisation",
			"fieldtype": "Section Break",
			"insert_after": "default_price_list",
			"depends_on": "eval: doc.country === 'Australia'",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "is_allowed_in_pp",
			"label": "Is Allowed in Payment Proposal",
			"fieldtype": "Check",
			"default": 1,
			"insert_after": "section_break_au_localisation",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "lodgement_reference",
			"label": "Lodgement Reference",
			"fieldtype": "Data",
			"length": 18,
			"insert_after": "is_allowed_in_pp",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "column_break_s_au",
			"fieldtype": "Column Break",
			"insert_after": "lodgement_reference",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "branch_code",
			"label": "BSB",
			"fieldtype": "Data",
			"length": 7,
			"insert_after": "column_break_s_au",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "bank_account_no",
			"label": "Bank Account Number",
			"fieldtype": "Data",
			"length": 10,
			"insert_after": "branch_code",
			"module": "ERPNext Australian Localisation",
		},
	],
	"Bank Account": [
		{
			"fieldname": "section_break_payment_batch",
			"label": "Payment Batch Info",
			"fieldtype": "Section Break",
			"insert_after": "mask",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "fi_abbr",
			"label": "Financial Institution Abbreviation",
			"fieldtype": "Data",
			"length": 3,
			"insert_after": "section_break_payment_batch",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "apca_number",
			"label": "APCA Number",
			"fieldtype": "Data",
			"length": 6,
			"insert_after": "fi_abbr",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "currency",
			"label": "Currency",
			"fieldtype": "Link",
			"options": "Currency",
			"fetch_from": "account.account_currency",
			"insert_after": "apca_number",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "file_format",
			"label": "Payment File Format",
			"fieldtype": "Select",
			"options": "-None-\nABA",
			"default": "-None-",
			"insert_after": "currency",
			"module": "ERPNext Australian Localisation",
		},
	],
}

EMPLOYEE_BANK_DETAILS = {
	"Employee": [
		{
			"fieldname": "section_break_bank_details",
			"fieldtype": "Section Break",
			"insert_after": "grade",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "lodgement_reference",
			"label": "Lodgement Reference",
			"fieldtype": "Data",
			"length": 18,
			"insert_after": "section_break_bank_details",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "branch_code",
			"label": "BSB",
			"fieldtype": "Data",
			"length": 7,
			"insert_after": "lodgement_reference",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "bank_account_no",
			"label": "Bank Account Number",
			"fieldtype": "Data",
			"length": 10,
			"insert_after": "branch_code",
			"module": "ERPNext Australian Localisation",
		},
	]
}
BAI2_FIELDS = {
	"Bank Account": [
		{
			"fieldname": "bank_file_format_column",
			"fieldtype": "Column Break",
			"label": "Bank Statement Import",
			"insert_after": "file_format",
		},
		{
			"label": "Bank Statement Format",
			"fieldname": "bank_statement_format",
			"fieldtype": "Link",
			"options": "AU Bank Statement Format",
			"insert_after": "bank_file_format_column",
		},
	],
	"Bank Statement Import": [
		{
			"fieldname": "bs_import_file",
			"label": "Import File",
			"fieldtype": "Attach",
			"insert_after": "import_file",
			"hidden": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "bs_download_template",
			"label": "Download Template",
			"fieldtype": "Button",
			"insert_after": "download_template",
			"hidden": 1,
			"no_copy": 1,
		},
	],
}
ABN_GUID_FIELDS = {
	("Supplier", "Customer"): [
		{
			"fieldname": "is_verify_abn",
			"label": "Verify ABN",
			"fieldtype": "Check",
			"insert_after": "tax_id",
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "entity_name",
			"label": "Entity Name",
			"fieldtype": "Data",
			"insert_after": "is_verify_abn",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "abn_status",
			"label": "ABN Status",
			"fieldtype": "Data",
			"insert_after": "entity_name",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "abn_effective_from",
			"label": "ABN Effective From",
			"fieldtype": "Data",
			"insert_after": "abn_status",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "address_postcode",
			"label": "Address Postcode",
			"fieldtype": "Data",
			"insert_after": "abn_effective_from",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "address_state",
			"label": "Address State",
			"fieldtype": "Data",
			"insert_after": "address_postcode",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		},
		{
			"fieldname": "business_name",
			"label": "Business Name",
			"fieldtype": "Data",
			"insert_after": "address_state",
			"read_only": 1,
			"module": "ERPNext Australian Localisation",
		},
	],
}
