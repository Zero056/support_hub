"""Calls: logging, click-to-call through the phone system's HTTP API, and its webhook.

The provider is configured in Support Call API, so no vendor is built in.
"""

import hmac
import json
import re
from urllib.parse import quote, urlparse

import frappe
import requests
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, now_datetime

from support_hub.support_hub import notify
from support_hub.support_hub import permissions as perm
from support_hub.support_hub import services

EVENT_STATUS = {
	"ringing": "Ringing", "answered": "Answered", "completed": "Completed",
	"missed": "Missed", "no-answer": "Missed", "busy": "Missed", "failed": "Failed", "cancelled": "Cancelled",
}
FINISHED = ("Completed", "Missed", "Failed", "Cancelled")
LIST_FIELDS = ["name", "direction", "status", "agent", "phone", "creation", "duration", "notes", "source", "recording_url"]


def safe_url(url):
	parts = urlparse(url or "")
	if parts.scheme == "https" and parts.hostname:
		return True
	return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")


def fill(template, values, encode=lambda v: json.dumps(str(v))[1:-1]):
	"""Replace {phone}-style placeholders. Values are escaped so they cannot change the request."""
	for key, value in values.items():
		template = template.replace("{" + key + "}", encode(value))
	return template


def clean_phone(value):
	phone = re.sub(r"[\s().-]", "", str(value or ""))
	if not re.fullmatch(r"\+?\d{3,20}", phone):
		frappe.throw(_("Enter a valid phone number."))
	return phone


def _settings():
	return frappe.get_cached_doc("Support Call API")


def _staff_ticket(name):
	user = frappe.session.user
	if not perm.is_staff(user):
		frappe.throw(_("Not permitted."), frappe.PermissionError)
	return services.get_ticket(name, user)


def _new_call(ticket, **values):
	doc = frappe.get_doc(dict(
		{"doctype": "Support Call", "ticket": ticket.name if ticket else None,
		 "customer": ticket.customer if ticket else None,
		 "customer_name": (ticket.sender_name or ticket.customer_name) if ticket else None},
		**values,
	))
	doc.flags.support_hub_service = True
	return doc.insert(ignore_permissions=True)


@frappe.whitelist()
def ticket_calls(name):
	ticket = _staff_ticket(name)
	filters = {"ticket": ticket.name}
	since = perm.history_from(ticket, frappe.session.user)
	if since:
		filters["creation"] = [">=", since]
	return {
		"calls": frappe.get_all("Support Call", filters=filters, fields=LIST_FIELDS, order_by="creation desc", limit=30),
		"click_to_call": bool(cint(_settings().enabled) and _settings().call_url),
		"phone": ticket.sender_phone,
	}


@frappe.whitelist(methods=["POST"])
def log_call(name, direction="Outgoing", status="Completed", minutes=0, phone=None, notes=None):
	"""A call made on an ordinary phone, written down afterwards."""
	ticket = _staff_ticket(name)
	seconds = max(0, int(float(minutes or 0) * 60))
	_new_call(
		ticket, direction=direction, status=status, agent=frappe.session.user,
		phone=(phone or "").strip() or ticket.sender_phone, notes=(notes or "").strip() or None,
		duration=seconds, started_on=add_to_date(now_datetime(), seconds=-seconds), source="Manual",
	)
	# A customer's callback request is answered by this call.
	if status in ("Answered", "Completed"):
		for call in frappe.get_all("Support Call", filters={"ticket": ticket.name, "status": "Requested"}, pluck="name"):
			frappe.db.set_value("Support Call", call, {"status": "Completed", "agent": frappe.session.user})


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60)
def start_call(name, phone=None):
	"""Ask the phone system to ring the agent and connect them to the customer."""
	ticket = _staff_ticket(name)
	settings = _settings()
	if not (cint(settings.enabled) and settings.call_url and safe_url(settings.call_url)):
		frappe.throw(_("Click to call is not set up. Ask a System Manager to open Support Call API."))
	number = clean_phone(phone or ticket.sender_phone)
	extension = frappe.db.get_value("Support Agent Profile", frappe.session.user, "phone_extension") or ""
	call = _new_call(
		ticket, direction="Outgoing", status="Ringing", agent=frappe.session.user,
		phone=number, started_on=now_datetime(), source="Click to Call",
	)
	values = {"phone": number, "extension": extension, "call_id": call.name}
	headers = {}
	token = settings.get_password("auth_token", raise_exception=False)
	if token:
		headers[settings.auth_header or "Authorization"] = token
	body = None
	if settings.method != "GET" and settings.body_template:
		body = fill(settings.body_template, values).encode()
		headers["Content-Type"] = "application/json"
	try:
		response = requests.request(
			settings.method or "POST", fill(settings.call_url, values, lambda v: quote(str(v), safe="")),
			data=body, headers=headers, timeout=15, allow_redirects=False,
		)
		ok = response.status_code < 300
	except requests.RequestException:
		ok = False
	if not ok:
		# Keep the failed attempt on record; do not roll it back by raising.
		call.db_set("status", "Failed")
		return {"ok": False, "message": _("The phone system did not accept the call.")}
	return {"ok": True, "call": call.name}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=600, seconds=60)
def webhook(**event):
	"""Call events from the phone system, authenticated by a shared secret header."""
	settings = _settings()
	secret = settings.get_password("webhook_secret", raise_exception=False)
	given = frappe.get_request_header("X-Webhook-Secret") or ""
	if not (cint(settings.enabled) and secret and hmac.compare_digest(secret.encode(), given.encode())):
		frappe.local.response["http_status_code"] = 401
		return {"ok": False}

	text = lambda key: str(event.get(key) or "").strip()[:140]
	status = EVENT_STATUS.get(text("status").lower())
	external = text("external_id")
	if not status or not (external or text("call_id")):
		frappe.local.response["http_status_code"] = 400
		return {"ok": False, "message": "status and external_id (or call_id) are required"}

	name = None
	if text("call_id") and frappe.db.exists("Support Call", text("call_id")):
		name = text("call_id")
	elif external:
		name = frappe.db.get_value("Support Call", {"external_id": external})
	values = {"status": status}
	if external:
		values["external_id"] = external
	if event.get("duration") not in (None, ""):
		values["duration"] = max(0, cint(event.get("duration")))
	recording = str(event.get("recording_url") or "").strip()
	if recording.startswith("https://") and len(recording) <= 500:
		values["recording_url"] = recording
	if status in FINISHED:
		values["ended_on"] = now_datetime()

	if name:
		frappe.db.set_value("Support Call", name, values)
		return {"ok": True, "call": name}

	incoming = text("direction").lower() == "incoming"
	phone = text("from") if incoming else text("to")
	ticket = _ticket_for_phone(phone)
	call = _new_call(
		ticket, direction="Incoming" if incoming else "Outgoing", phone=phone,
		agent=ticket.assigned_agent if ticket else None, started_on=now_datetime(), source="Phone System", **values,
	)
	if ticket and incoming:
		notify.call(ticket, _("Incoming call on {0}: {1}"))
	return {"ok": True, "call": call.name}


def _ticket_for_phone(phone):
	"""The newest unfinished ticket whose sender has this number."""
	digits = re.sub(r"\D", "", phone or "")
	if len(digits) < 7:
		return None
	# Compare digits only: numbers are saved however the user typed them.
	rows = frappe.db.sql_list(
		"""SELECT name FROM `tabSupport Ticket`
		WHERE REGEXP_REPLACE(IFNULL(sender_phone, ''), '[^0-9]', '') LIKE %s AND status != 'Closed'
		ORDER BY modified DESC LIMIT 1""",
		(f"%{digits[-9:]}",),
	)
	return frappe.get_doc("Support Ticket", rows[0]) if rows else None


def request_callback(ticket, phone, note):
	"""The customer asks to be called. One open request per ticket."""
	number = clean_phone(phone or ticket.sender_phone)
	note = (note or "").strip()[:500] or None
	existing = frappe.db.get_value("Support Call", {"ticket": ticket.name, "status": "Requested"})
	if existing:
		frappe.db.set_value("Support Call", existing, {"phone": number, "notes": note})
		return existing
	call = _new_call(
		ticket, direction="Outgoing", status="Requested", agent=ticket.assigned_agent,
		phone=number, notes=note, source="Customer Request",
	)
	notify.call(ticket, _("The customer asked for a call on {0}: {1}"))
	return call.name
