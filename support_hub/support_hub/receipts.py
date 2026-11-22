"""Read receipts. Each direction has its own setting; when it is off, nothing is recorded or shown."""

import frappe
from frappe.utils import cint, now_datetime

from support_hub.support_hub import domain as d
from support_hub.support_hub import permissions as perm


def enabled(fieldname):
	return bool(cint(frappe.db.get_single_value("Support Hub Settings", fieldname)))


def mark_seen(ticket, user):
	"""The caller must already have checked that ``user`` may read the ticket."""
	kind = perm.actor_kind(ticket, user)
	if kind is None:
		return
	if kind == d.CUSTOMER:
		setting, message_type, field = "track_customer_seen", "Agent Reply", "seen_by_customer_on"
	else:
		setting, message_type, field = "track_support_seen", "Customer Reply", "seen_by_support_on"
	if not enabled(setting):
		return
	now = now_datetime()
	filters = {"ticket": ticket.name, "message_type": message_type, field: ["is", "not set"]}
	since = perm.history_from(ticket, user)
	if since:
		filters["posted_on"] = [">=", since]
	unseen = frappe.get_all(
		"Support Message",
		filters=filters,
		pluck="name",
	)
	for name in unseen:
		frappe.db.set_value("Support Message", name, field, now, update_modified=False)
	if kind != d.CUSTOMER and not ticket.opening_seen_by_support_on:
		ticket.db_set("opening_seen_by_support_on", now, update_modified=False)
