import re

import frappe

from support_hub.brand import tab_icon
from frappe import _

STAFF_ROLES = {"Support Agent", "Support Manager", "System Manager"}
MANAGER_ROLES = {"Support Manager", "System Manager"}


def get_context(context):
	context.favicon = tab_icon()
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/support-agent"
		raise frappe.Redirect

	roles = set(frappe.get_roles())
	if not (roles & STAFF_ROLES):
		frappe.throw(_("You are not allowed to open the support workspace."), frappe.PermissionError)

	settings = frappe.get_single("Support Hub Settings")

	context.brand_name = settings.get("brand_name") or "Support Hub"
	color = settings.get("brand_color") or ""
	context.brand_color = color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#4f46e5"
	context.no_cache = 1
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.title = _("Support Agent Workspace")
	context.lang = frappe.local.lang or "en"
	context.is_rtl = context.lang == "ar"
	context.user = frappe.session.user
	enable_support = settings.get("enable_support")
	context.enable_support = True if enable_support is None else bool(enable_support)
	context.is_manager = bool(roles & MANAGER_ROLES)
