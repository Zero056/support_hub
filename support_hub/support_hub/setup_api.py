"""One-screen setup for support managers: teams, categories, agents, hold reasons, tenants."""

import secrets

import frappe
from frappe import _
from frappe.utils import cint, flt

from support_hub.support_hub import permissions as perm
from support_hub.support_hub import sla

AVAILABILITY = ("Available", "Away", "Offline")


def _require_manager():
	if frappe.session.user == "Guest" or not perm.is_manager(frappe.session.user):
		frappe.throw(_("Only a Support Manager can change setup."), frappe.PermissionError)


def _name(value, label):
	value = (value or "").strip()
	if not value:
		frappe.throw(_("{0} is required.").format(label))
	return value


def _upsert(doctype, name, values):
	doc = frappe.get_doc(doctype, name) if frappe.db.exists(doctype, name) else frappe.new_doc(doctype)
	doc.update(values)
	doc.save(ignore_permissions=True)
	return doc


def _staff_candidates():
	return frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		pluck="name", order_by="name", limit=500,
	)


@frappe.whitelist(methods=["GET"])
def overview():
	_require_manager()
	teams = frappe.get_all("Support Team", fields=["name", "is_active"], order_by="name")
	for team in teams:
		team["members"] = frappe.get_all(
			"Support Team Member", filters={"parent": team.name, "parenttype": "Support Team"}, pluck="user"
		)
	return {
		"teams": teams,
		"categories": frappe.get_all("Support Category", fields=["name", "default_team", "is_active"], order_by="name"),
		"agents": frappe.get_all("Support Agent Profile", fields=["user", "availability", "max_active_tickets"], order_by="user"),
		"hold_reasons": frappe.get_all(
			"Support Hold Reason",
			fields=["name", "requires_expected_resume", "default_notify_customer", "is_active"],
			order_by="sort_order",
		),
		"tenants": frappe.get_all("Support Tenant", fields=["name", "customer", "enabled"], order_by="name"),
		"sla": sla.targets(),
		"users": _staff_candidates(),
		"customers": frappe.get_all("Customer", pluck="name", order_by="name", limit=500),
		"default_capacity": cint(frappe.db.get_single_value("Support Hub Settings", "default_agent_capacity")) or 10,
	}


@frappe.whitelist(methods=["POST"])
def save_agent(user, availability="Available", max_active_tickets=10):
	_require_manager()
	if user not in _staff_candidates():
		frappe.throw(_("Choose an enabled desk user."))
	if availability not in AVAILABILITY:
		frappe.throw(_("Invalid availability."))
	if "Support Agent" not in frappe.get_roles(user):
		doc = frappe.get_doc("User", user)
		doc.flags.ignore_permissions = True
		doc.add_roles("Support Agent")
	if "Support Agent" not in frappe.get_roles(user):
		from support_hub.support_hub.doctype.support_team.support_team import role_blocked_message

		frappe.throw(role_blocked_message(user))
	_upsert("Support Agent Profile", user, {
		"user": user, "availability": availability, "max_active_tickets": cint(max_active_tickets),
	})


@frappe.whitelist(methods=["POST"])
def set_my_availability(availability):
	user = frappe.session.user
	if availability not in AVAILABILITY or not frappe.db.exists("Support Agent Profile", user):
		frappe.throw(_("You do not have an agent profile yet."))
	_upsert("Support Agent Profile", user, {"availability": availability})


@frappe.whitelist(methods=["POST"])
def save_team(team_name, members=None, is_active=1):
	_require_manager()
	name = _name(team_name, _("Team name"))
	members = frappe.parse_json(members or "[]")
	_upsert("Support Team", name, {
		"team_name": name, "is_active": cint(is_active),
		"members": [{"user": u} for u in members],
	})


@frappe.whitelist(methods=["POST"])
def save_category(category_name, default_team, is_active=1, description=None):
	_require_manager()
	name = _name(category_name, _("Category name"))
	_upsert("Support Category", name, {
		"category_name": name, "default_team": _name(default_team, _("Team")), "is_active": cint(is_active),
		"description": (description or "").strip() or None,
	})


@frappe.whitelist(methods=["POST"])
def save_hold_reason(reason_label, requires_expected_resume=0, default_notify_customer=0, is_active=1):
	_require_manager()
	name = _name(reason_label, _("Reason"))
	_upsert("Support Hold Reason", name, {
		"reason_label": name, "requires_expected_resume": cint(requires_expected_resume),
		"default_notify_customer": cint(default_notify_customer), "is_active": cint(is_active),
	})


@frappe.whitelist(methods=["POST"])
def save_sla(**values):
	"""Targets in seconds. Open tickets move to the new targets when the settings save."""
	_require_manager()
	doc = frappe.get_single("Support Hub Settings")
	for priority in sla.PRIORITIES:
		for field in sla.fieldnames(priority):
			if field in values:
				if flt(values[field]) < 0:
					frappe.throw(_("SLA targets cannot be negative."))
				doc.set(field, flt(values[field]))
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def create_tenant(tenant_id, customer):
	"""The secret is returned once, here, and cannot be read again."""
	_require_manager()
	tenant_id = _name(tenant_id, _("Tenant ID")).lower()
	if frappe.db.exists("Support Tenant", tenant_id):
		frappe.throw(_("This tenant already exists."))
	secret = secrets.token_urlsafe(32)
	_upsert("Support Tenant", tenant_id, {
		"tenant_id": tenant_id, "customer": customer, "enabled": 1, "shared_secret": secret,
	})
	return {"tenant_id": tenant_id, "secret": secret}


@frappe.whitelist(methods=["POST"])
def new_tenant_secret(tenant_id):
	_require_manager()
	doc = frappe.get_doc("Support Tenant", tenant_id)
	secret = secrets.token_urlsafe(32)
	doc.shared_secret = secret
	doc.save(ignore_permissions=True)
	return {"tenant_id": doc.name, "secret": secret}


@frappe.whitelist(methods=["POST"])
def set_tenant_enabled(tenant_id, enabled):
	_require_manager()
	doc = frappe.get_doc("Support Tenant", tenant_id)
	doc.enabled = cint(enabled)
	doc.save(ignore_permissions=True)
