"""Signed API that customer_portal calls from the customer's server.

Guest endpoints: the HMAC signature is the authentication. Every handler is scoped to one
tenant and one portal user, and reads its input only from the signed request body.
The canonical string must stay identical to customer_portal/integrations/signing.py.
"""

import base64
import hashlib
import hmac
import json
import re
import time
from functools import wraps

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, strip_html

from support_hub.support_hub import attachments
from support_hub.support_hub import call_api
from support_hub.support_hub import receipts
from support_hub.support_hub import domain as d
from support_hub.support_hub import live
from support_hub.support_hub import services
from support_hub.support_hub import sla

API_VERSION = "1"
MAX_SKEW_SECONDS = 300
MAX_BODY_BYTES = 256 * 1024
MAX_UPLOAD_BODY_BYTES = attachments.MAX_BYTES * 4 // 3 + 4096  # base64 plus JSON
NONCE_RE = re.compile(r"^[A-Za-z0-9-]{16,64}$")
PUBLIC_TYPES = ("Customer Reply", "Agent Reply")


class AuthError(Exception):
	pass


def _authenticate(method):
	"""Return (tenant, external_user, payload) or raise AuthError."""
	header = frappe.get_request_header
	tenant_id = header("X-CP-Tenant") or ""
	timestamp = header("X-CP-Timestamp") or ""
	nonce = header("X-CP-Nonce") or ""
	user = header("X-CP-User") or ""
	signature = header("X-CP-Signature") or ""
	body = frappe.request.get_data() or b""

	limit = MAX_UPLOAD_BODY_BYTES if method == "upload_file" else MAX_BODY_BYTES
	if header("X-CP-Version") != API_VERSION or len(body) > limit:
		raise AuthError
	if not (tenant_id and user and signature and NONCE_RE.match(nonce) and len(user) <= 140):
		raise AuthError
	if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > MAX_SKEW_SECONDS:
		raise AuthError
	if not frappe.db.exists("Support Tenant", tenant_id):
		raise AuthError
	tenant = frappe.get_doc("Support Tenant", tenant_id)
	if not tenant.enabled:
		raise AuthError
	secret = tenant.get_password("shared_secret", raise_exception=False)
	if not secret:
		raise AuthError

	canonical = "\n".join([tenant_id, timestamp, nonce, method, hashlib.sha256(body).hexdigest(), user])
	expected = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
	if not hmac.compare_digest(expected.encode(), signature.encode()):
		raise AuthError

	# Each signed request is accepted once.
	key = f"{frappe.local.site}:cp_nonce:{tenant_id}:{nonce}"
	if not frappe.cache().set(key, 1, nx=True, ex=MAX_SKEW_SECONDS * 2):
		raise AuthError

	try:
		payload = json.loads(body or b"{}")
	except ValueError:
		raise AuthError
	if not isinstance(payload, dict):
		raise AuthError
	return tenant, user, payload


def _error(code, message, status):
	frappe.local.response["http_status_code"] = status
	return {"ok": False, "error": {"code": code, "message": message, "retryable": False}}


def portal(handler, limit=600):
	@wraps(handler)
	def endpoint(**_unsigned):
		try:
			tenant, external_user, payload = _authenticate(handler.__name__)
		except AuthError:
			return _error("not_authenticated", _("The request could not be verified."), 401)

		previous = frappe.session.user
		try:
			from support_hub.support_hub.permissions import is_staff

			if is_staff(tenant.portal_user):
				return _error("forbidden", _("This portal connection is misconfigured."), 403)
			frappe.set_user(tenant.portal_user)
			return {"ok": True, "data": handler(tenant, external_user, payload)}
		except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError) as e:
			frappe.db.rollback()
			frappe.clear_messages()
			return _error("validation_failed", str(e) or _("The request could not be completed."), 400)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(frappe.get_traceback(), "Support Hub portal API")
			return _error("internal_error", _("The request could not be completed."), 400)
		finally:
			frappe.set_user(previous)

	return frappe.whitelist(allow_guest=True, xss_safe=True, methods=["POST"])(rate_limit(limit=limit, seconds=60)(endpoint))


def _own(tenant, user):
	return {"tenant": tenant.name, "external_user": user}


def _own_ticket(tenant, user, payload):
	name = str(payload.get("name") or "")
	if not name or not frappe.db.exists("Support Ticket", dict(_own(tenant, user), name=name)):
		frappe.throw(_("Request not found."), frappe.DoesNotExistError)
	return frappe.get_doc("Support Ticket", name)


def _settings():
	return frappe.get_cached_doc("Support Hub Settings")


def _require_enabled():
	if not cint(_settings().enable_support):
		frappe.throw(_("Support is currently unavailable."))


@portal
def ping(tenant, user, payload):
	return {"tenant": tenant.name}


@portal
def bootstrap(tenant, user, payload):
	statuses = frappe.get_all("Support Ticket", filters=_own(tenant, user), pluck="status")
	name = frappe.db.get_value("Customer", tenant.customer, "customer_name") or tenant.customer
	return {
		"user": user,
		"organisation": name,
		"customer": {"customer_name": name},
		"counts": {
			"open_requests": sum(1 for s in statuses if s not in (d.RESOLVED, d.CLOSED)),
			"awaiting_customer": sum(1 for s in statuses if s in (d.PENDING_CUSTOMER, d.RESOLVED)),
		},
		# The portal shows only what is listed here.
		"features": ["requests", "attachments", "calls"],
	}


@portal
def list_request_types(tenant, user, payload):
	rows = frappe.get_all(
		"Support Category", filters={"is_active": 1}, fields=["name", "description"], order_by="name"
	)
	return [{"name": r.name, "title": r.name, "description": r.description} for r in rows]


@portal
def get_request_type(tenant, user, payload):
	return {"fields": []}


@portal
def list_requests(tenant, user, payload):
	rows = frappe.get_all(
		"Support Ticket", filters=_own(tenant, user),
		fields=["name", "subject", "priority", "category", "modified", *sla.ROW_FIELDS],
		order_by="modified desc", limit=100,
	)
	return [
		{"name": r.name, "subject": r.subject, "status": r.status, "priority": r.priority, "category": r.category,
		 "modified": r.modified, "sla": sla.describe(r)}
		for r in rows
	]


@portal
def get_request(tenant, user, payload):
	ticket = _own_ticket(tenant, user, payload)
	receipts.mark_seen(ticket, tenant.portal_user)
	show_seen = receipts.enabled("track_support_seen")
	messages = frappe.get_all(
		"Support Message",
		filters={"ticket": ticket.name, "message_type": ["in", list(PUBLIC_TYPES)]},
		fields=["message_type", "posted_on", "content", "attachment", "seen_by_support_on"],
		order_by="posted_on asc, creation asc",
	)
	actions = []
	if ticket.status != d.CLOSED and (ticket.status != d.RESOLVED or services._reopen_window_open(ticket)):
		actions.append("reply")
	if ticket.status == d.RESOLVED:
		actions.append("confirm")
	return {
		"name": ticket.name,
		"subject": ticket.subject,
		"status": ticket.status,
		"priority": ticket.priority,
		"category": ticket.category,
		"description": ticket.description,
		"created": ticket.creation,
		**({"opening_seen": ticket.opening_seen_by_support_on} if show_seen else {}),
		# Agent identities are not sent to the customer's server.
		"messages": [
			{
				"author": _("You") if m.message_type == "Customer Reply" else _("Support"),
				"mine": m.message_type == "Customer Reply",
				**({"seen": m.seen_by_support_on} if show_seen and m.message_type == "Customer Reply" else {}),
				"posted_on": m.posted_on,
				"content": m.content,
				"file": m.attachment,
				"file_name": m.attachment and frappe.db.get_value("File", m.attachment, "file_name"),
			}
			for m in messages
		],
		"actions": actions,
		"sla": sla.describe(ticket),
	}


@portal
def create_request(tenant, user, payload):
	_require_enabled()
	customer_name = str(payload.get("customer_name") or "").strip()
	if not customer_name or len(customer_name) > 140:
		frappe.throw(_("Customer name is required (140 characters at most)."))
	# Information for the agent only; the ticket's customer always comes from the tenant.
	site = str(payload.get("site") or "").strip()[:140]
	if not site.startswith(("http://", "https://")):
		site = None
	sender = payload.get("sender") if isinstance(payload.get("sender"), dict) else {}
	contact = {
		f"sender_{key}": strip_html(str(sender.get(key) or "")).strip()[:140] or None
		for key in ("name", "email", "phone")
	}
	ticket = services.create_ticket(
		payload.get("subject"), payload.get("description"), payload.get("request_type"),
		payload.get("priority") or "Medium",
		customer=tenant.customer, tenant=tenant.name, external_user=user,
		customer_name=strip_html(customer_name), source_site=strip_html(site or "") or None, contact=contact,
	)
	return {"name": ticket.name}


@portal
def reply_to_request(tenant, user, payload):
	_require_enabled()
	services.post_reply(_own_ticket(tenant, user, payload).name, payload.get("body"))


@portal
def confirm_request(tenant, user, payload):
	services.confirm_resolution(_own_ticket(tenant, user, payload).name)


@portal
def upload_file(tenant, user, payload):
	_require_enabled()
	ticket = _own_ticket(tenant, user, payload)
	try:
		content = base64.b64decode(str(payload.get("content") or ""), validate=True)
	except ValueError:
		frappe.throw(_("The file could not be read."))
	services.add_attachment(ticket.name, payload.get("filename"), content)


@portal
def download_file(tenant, user, payload):
	ticket = _own_ticket(tenant, user, payload)
	file = str(payload.get("file") or "")
	# Only files on messages the customer can read.
	if not file or not frappe.db.exists(
		"Support Message",
		{"ticket": ticket.name, "attachment": file, "message_type": ["in", list(PUBLIC_TYPES)]},
	):
		frappe.throw(_("File not found."), frappe.DoesNotExistError)
	doc = frappe.get_doc("File", file)
	with open(doc.get_full_path(), "rb") as handle:
		content = handle.read()
	return {"filename": doc.file_name, "content": base64.b64encode(content).decode()}


def poll_request(tenant, user, payload):
	ticket = _own_ticket(tenant, user, payload)
	return live.state(ticket.name, "customer", bool(payload.get("typing")))


# Asked every few seconds by each open conversation, from one server per customer.
poll_request = portal(poll_request, limit=3000)


@portal
def request_call(tenant, user, payload):
	_require_enabled()
	ticket = _own_ticket(tenant, user, payload)
	if ticket.status == d.CLOSED:
		frappe.throw(_("This request is closed. Please open a new one."))
	call_api.request_callback(ticket, payload.get("phone"), strip_html(str(payload.get("note") or "")))
