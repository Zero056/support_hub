import frappe


def execute():
	frappe.db.sql("UPDATE `tabSupport Ticket` SET last_agent = assigned_agent WHERE assigned_agent IS NOT NULL")
	# Move existing chat files onto their messages, so they follow the same visibility.
	for row in frappe.get_all("Support Message", filters={"attachment": ["is", "set"]}, fields=["name", "attachment"]):
		frappe.db.set_value(
			"File", row.attachment, {"attached_to_doctype": "Support Message", "attached_to_name": row.name},
			update_modified=False,
		)
