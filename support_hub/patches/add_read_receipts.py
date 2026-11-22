import frappe


def execute():
	"""Field defaults do not reach a settings record that already exists."""
	for fieldname in ("track_customer_seen", "track_support_seen"):
		frappe.db.set_single_value("Support Hub Settings", fieldname, 1)
