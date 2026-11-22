"""What an open conversation polls for: did anything change, and is the other side typing."""

import frappe

TYPING_SECONDS = 6


def state(ticket, side, typing=False):
	"""side is "agent" or "customer": the one asking."""
	row = frappe.db.get_value("Support Ticket", ticket, ["status", "assigned_agent"], as_dict=True)
	messages = {"ticket": ticket}
	if side == "customer":
		messages["message_type"] = ["in", ["Customer Reply", "Agent Reply"]]
	# Ticks on the asker's own messages turn blue without any new message arriving.
	own, seen_field = ("Agent Reply", "seen_by_customer_on") if side == "agent" else ("Customer Reply", "seen_by_support_on")
	seen = frappe.db.count("Support Message", {"ticket": ticket, "message_type": own, seen_field: ["is", "set"]})
	if typing:
		frappe.cache().set_value(f"sh_typing:{ticket}:{side}", 1, expires_in_sec=TYPING_SECONDS)
	other = "customer" if side == "agent" else "agent"
	return {
		"version": f"{row.status}|{row.assigned_agent or ''}|{frappe.db.count('Support Message', messages)}|{seen}",
		"typing": bool(frappe.cache().get_value(f"sh_typing:{ticket}:{other}", expires=True)),
	}
