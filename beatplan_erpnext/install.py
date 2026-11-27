from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

CUSTOM_FIELDS = {
	"Customer": [
		{"fieldname": "beatplan_section", "fieldtype": "Section Break", "label": "Beatplan",
		 "insert_after": "customer_group", "collapsible": 1},
		{"fieldname": "beatplan_sync", "fieldtype": "Check", "label": "Beatplan dealer",
		 "insert_after": "beatplan_section", "description": "Send this customer to the Beatplan dealer directory."},
		{"fieldname": "beatplan_area", "fieldtype": "Data", "label": "Beatplan area",
		 "insert_after": "beatplan_sync", "depends_on": "beatplan_sync"},
		{"fieldname": "beatplan_id", "fieldtype": "Data", "label": "Beatplan dealer ID",
		 "insert_after": "beatplan_area", "read_only": 1, "no_copy": 1, "unique": 1},
	],
	"Item": [
		{"fieldname": "beatplan_section", "fieldtype": "Section Break", "label": "Beatplan",
		 "insert_after": "description", "collapsible": 1},
		{"fieldname": "beatplan_sync", "fieldtype": "Check", "label": "Sell in Beatplan",
		 "insert_after": "beatplan_section"},
		{"fieldname": "beatplan_pack", "fieldtype": "Data", "label": "Beatplan pack",
		 "insert_after": "beatplan_sync", "depends_on": "beatplan_sync",
		 "description": "Pack size shown to reps, e.g. 50 kg. Empty = stock UOM."},
		{"fieldname": "beatplan_id", "fieldtype": "Data", "label": "Beatplan product ID",
		 "insert_after": "beatplan_pack", "read_only": 1, "no_copy": 1},
	],
	"Sales Order": [
		{"fieldname": "beatplan_order_ref", "fieldtype": "Data", "label": "Beatplan order",
		 "insert_after": "po_no", "read_only": 1, "no_copy": 1, "unique": 1, "in_standard_filter": 1},
		{"fieldname": "beatplan_invoice_pushed", "fieldtype": "Check", "label": "Invoice no. sent to Beatplan",
		 "insert_after": "beatplan_order_ref", "read_only": 1, "no_copy": 1, "hidden": 1},
	],
	"Payment Entry": [
		{"fieldname": "beatplan_payment_id", "fieldtype": "Data", "label": "Beatplan collection",
		 "insert_after": "reference_no", "read_only": 1, "no_copy": 1, "unique": 1},
	],
}


def after_install():
	create_custom_fields(CUSTOM_FIELDS, update=True)
