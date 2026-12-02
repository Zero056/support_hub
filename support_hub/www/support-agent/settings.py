import frappe
from frappe import _

MANAGER_ROLES = {"Support Manager", "System Manager"}


def get_context(context):
	context.favicon = "/assets/support_hub/images/favicon.png?v=3"
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/support-agent/settings"
		raise frappe.Redirect

	if not (set(frappe.get_roles()) & MANAGER_ROLES):
		frappe.throw(_("Only a Support Manager can change support settings."), frappe.PermissionError)

	context.no_cache = 1
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.title = _("Support Settings")
	context.lang = frappe.local.lang or "en"
	context.is_rtl = context.lang == "ar"
