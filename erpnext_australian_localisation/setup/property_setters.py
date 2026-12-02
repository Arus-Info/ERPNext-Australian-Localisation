PROPERTIES = [
	{
		"doctype": "Supplier",
		"fieldname": "tax_category",
		"property": "mandatory_depends_on",
		"value": "eval: au_localisation_settings.make_tax_category_mandatory",
	},
	{
		"doctype": "Supplier",
		"fieldname": "tax_category",
		"property": "allow_in_quick_entry",
		"value": "1",
	},
	{
		"doctype": "Customer",
		"fieldname": "tax_category",
		"property": "mandatory_depends_on",
		"value": "eval: au_localisation_settings.make_tax_category_mandatory",
	},
	{
		"doctype": "Customer",
		"fieldname": "tax_category",
		"property": "allow_in_quick_entry",
		"value": "1",
	},
	{
		"doctype": "AU BAS Report",
		"property": "default_print_format",
		"property_type": "Data",
		"value": "AU BAS Report Format",
	},
	{
		"doctype": "Payment Entry",
		"fieldname": "paid_from",
		"property": "read_only",
		"value": "1",
	},
]

ABN_PROPERTIES = [
	{
		"doctype": "Supplier",
		"doctype_or_field": "DocType",
		"property": "field_order",
		"property_type": "Data",
		"value": (
			'["overview_tab", "overview_html", "details_tab", "naming_series", '
			'"supplier_name", "supplier_type", "alias", "gender", "column_break0", '
			'"supplier_group", "country", "image", "defaults_section", "default_currency", '
			'"default_bank_account", "column_break_10", "default_price_list", '
			'"section_break_au_localisation", "is_allowed_in_pp", "lodgement_reference", '
			'"column_break_s_au", "branch_code", "bank_account_no", "payment_terms", '
			'"contact_and_address_tab", "address_contacts", "address_html", "column_break1", '
			'"contact_html", "primary_address_and_contact_detail_section", '
			'"supplier_primary_address", "primary_address", "column_break_mglr", '
			'"supplier_primary_contact", "mobile_no", "email_id", "accounting_tab", '
			'"default_accounts_section", "accounts", "internal_supplier_section", '
			'"is_internal_supplier", "represents_company", "column_break_16", '
			'"section_break_pgad", "companies", "tax_tab", "taxation_section", "tax_id", '
			'"is_verify_abn", "entity_name", "abn_status", "abn_effective_from", '
			'"address_postcode", "address_state", "business_name", "tax_category", '
			'"column_break_27", "tax_withholding_category", "tax_withholding_group", '
			'"items_tab", "frequently_bought_html", '
			'"party_specific_items_section", "party_specific_items_html", "settings_tab", '
			'"company_restrictions_section", "restrict_to_companies", "allowed_companies", '
			'"invoice_settings_section", "is_transporter", '
			'"allow_purchase_invoice_creation_without_purchase_order", '
			'"allow_purchase_invoice_creation_without_purchase_receipt", "column_break_54", '
			'"disabled", "is_frozen", "block_supplier_section", "on_hold", "hold_type", '
			'"release_date", "rfq_and_purchase_order_settings_section", "warn_rfqs", '
			'"prevent_rfqs", "column_break_oxjw", "warn_pos", "prevent_pos", '
			'"portal_users_tab", "portal_users", "more_info_tab", "column_break2", '
			'"website", "language", "column_break_30", "supplier_details", '
			'"section_break_jqla", "customer_numbers", "dashboard_tab"]'
		),
	},
	{
		"doctype": "Customer",
		"doctype_or_field": "DocType",
		"property": "field_order",
		"property_type": "Data",
		"value": (
			'["overview_tab", "overview_html", "details_tab", "basic_info", "naming_series", '
			'"customer_name", "customer_type", "alias", "gender", "column_break0", '
			'"customer_group", "territory", "image", "section_break_hwkr", '
			'"default_currency", "default_bank_account", "column_break_yvyu", '
			'"default_price_list", "payment_terms", "loyalty_points_tab", "loyalty_program", '
			'"column_break_54", "loyalty_program_tier", "contact_and_address_tab", '
			'"address_contacts", "address_html", "column_break1", "contact_html", '
			'"primary_address_and_contact_detail", "column_break_26", '
			'"customer_primary_address", "primary_address", "column_break_nwor", '
			'"customer_primary_contact", "mobile_no", "email_id", "first_name", "last_name", '
			'"accounting_tab", "default_receivable_accounts", "default_accounts_column", '
			'"accounts", "credit_limit_section", "credit_limit_column", "credit_limits", '
			'"internal_customer_section", "is_internal_customer", "represents_company", '
			'"section_break_nrvh", "companies", "tax_tab", "taxation_section", "tax_id", '
			'"is_verify_abn", "entity_name", "abn_status", "abn_effective_from", '
			'"address_postcode", "address_state", "business_name", "tax_category", '
			'"column_break_21", "tax_withholding_group", "tax_withholding_category", '
			'"items_tab", '
			'"frequently_bought_html", "party_specific_items_section", '
			'"party_specific_items_html", "settings_tab", "company_restrictions_section", '
			'"restrict_to_companies", "allowed_companies", "section_break_ario", '
			'"so_required", "dn_required", "column_break_53", "disabled", "is_frozen", '
			'"block_customer_section", "on_hold", "release_date", "sales_team_tab", '
			'"account_manager", "sales_team", "sales_team_section", "default_sales_partner", '
			'"column_break_66", "default_commission_rate", "portal_users_tab", '
			'"portal_users", "more_info_tab", "references_section", "lead_name", '
			'"opportunity_name", "column_break_wlbg", "prospect_name", "section_break_objq", '
			'"market_segment", "industry", "website", "language", "customer_pos_id", '
			'"column_break_hdmn", "customer_details", "supplier_numbers_section", '
			'"supplier_numbers_column", "supplier_numbers", "connections_tab"]'
		),
	},
]
