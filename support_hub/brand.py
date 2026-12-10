"""The logo is chosen in Support Hub Settings. Screens use the default artwork until it is changed."""

from urllib.parse import quote

import frappe
from frappe import _
from werkzeug.wrappers import Response

SETTINGS = "Support Hub Settings"
HIDE = ".sa-app .sa-logo, .gd-hero::before"
FALLBACK_DARK_FIELD = None


def _public(url):
	# Only public uploads: a private file would not load for the people using the screens.
	if not url or not url.startswith(("/files/", "/assets/")):
		return None
	return quote(url, safe="/%._-")


def _value(fieldname):
	return frappe.db.get_single_value(SETTINGS, fieldname)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def css():
	rules = ""
	if frappe.utils.cint(_value("brand_logo_hidden")):
		rules = HIDE + " { display: none !important; }"
	else:
		light = _public(_value("brand_logo_light"))
		dark = _public(_value("brand_logo_dark")) or (FALLBACK_DARK_FIELD and _public(_value(FALLBACK_DARK_FIELD)))
		values = {"--sh-logo-light-bg": light or dark, "--sh-logo-dark-bg": dark or light}
		declared = "".join(f'{name}: url("{url}"); ' for name, url in values.items() if url)
		if declared:
			rules = ":root { " + declared + "}"
	response = Response(rules, mimetype="text/css")
	# A changed logo must show on the next reload.
	response.headers["Cache-Control"] = "no-cache"
	return response


def tab_icon() -> str:
	"""The browser tab icon for the web screens."""
	return _public(frappe.db.get_single_value(SETTINGS, "brand_tab_icon")) or "/assets/support_hub/images/favicon.png?v=3"


def check_logo_files(doc, method=None):
	for fieldname in ("brand_logo_light", "brand_logo_dark", "brand_tab_icon"):
		url = doc.get(fieldname)
		if url and url.startswith("/private/"):
			frappe.throw(_("Upload the logo as a public file (untick Private), or the screens cannot show it."))
