"""Agent-side settings API. Managers only."""

import frappe
from frappe import _
from frappe.utils import cint, sbool

MANAGER_ROLES = {"Support Manager", "System Manager"}

FIELDS = (
	"enable_support",
	"reopen_window_days",
	"allow_customer_reopen",
	"default_agent_capacity",
	"max_message_length",
	"brand_name",
	"brand_color",
	"notify_on_assignment", "notify_on_customer_reply", "notify_by_email",
	"track_customer_seen", "track_support_seen",
)

CHECK_FIELDS = {"enable_support", "allow_customer_reopen", "notify_on_assignment", "notify_on_customer_reply", "notify_by_email", "track_customer_seen", "track_support_seen"}
INT_FIELDS = {"reopen_window_days", "default_agent_capacity", "max_message_length"}


def _require_manager():
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Please log in to continue."), frappe.PermissionError)
	if not (set(frappe.get_roles(user)) & MANAGER_ROLES):
		frappe.throw(_("Only a Support Manager can change support settings."), frappe.PermissionError)


def _serialize(doc):
	data = {field: doc.get(field) for field in FIELDS}
	if data.get("enable_support") is None:
		data["enable_support"] = True
	for field in CHECK_FIELDS:
		data[field] = bool(data.get(field))
	for field in INT_FIELDS:
		data[field] = cint(data.get(field))
	return data


@frappe.whitelist(methods=["GET"])
def get_settings():
	_require_manager()
	return _serialize(frappe.get_single("Support Hub Settings"))


@frappe.whitelist(methods=["POST"])
def update_settings(**kwargs):
	_require_manager()
	doc = frappe.get_single("Support Hub Settings")

	for field in FIELDS:
		if field not in kwargs:
			continue
		value = kwargs.get(field)
		if field in CHECK_FIELDS:
			value = sbool(value)
		elif field in INT_FIELDS:
			value = cint(value)
		doc.set(field, value)

	doc.save()
	return _serialize(doc)
