"""Tell agents about their tickets: always in-app, by email if switched on.

A notification must never stop the ticket action that caused it.
"""

import frappe
from frappe import _
from frappe.utils import cint, escape_html, get_url

SETTINGS = ("notify_on_assignment", "notify_on_customer_reply", "notify_by_email")
DEFAULTS = {"notify_on_assignment": 1, "notify_on_customer_reply": 1, "notify_by_email": 0}


def _enabled(setting):
	return bool(cint(frappe.db.get_single_value("Support Hub Settings", setting)))


def assigned(ticket, agent):
	if _enabled("notify_on_assignment"):
		_send(agent, ticket, _("{0} was assigned to you: {1}"))


def customer_replied(ticket):
	if _enabled("notify_on_customer_reply"):
		_send(ticket.assigned_agent, ticket, _("The customer replied on {0}: {1}"))


def call(ticket, template):
	_send(ticket.assigned_agent, ticket, template)


def _send(user, ticket, template):
	if not user or user == frappe.session.user:
		return
	try:
		subject = template.format(ticket.name, (ticket.subject or "").replace("<", "(").replace(">", ")"))
		link = f"/support-agent#/tickets/{ticket.name}"
		frappe.get_doc({
			"doctype": "Notification Log",
			"type": "Alert",
			"subject": subject,
			"for_user": user,
			"from_user": frappe.session.user,
			"document_type": "Support Ticket",
			"document_name": ticket.name,
			"link": link,
		}).insert(ignore_permissions=True)
		if _enabled("notify_by_email"):
			frappe.sendmail(
				recipients=[user],
				subject=subject,
				message=f'<p>{escape_html(subject)}</p><p><a href="{get_url(link)}">{_("Open ticket")}</a></p>',
				reference_doctype="Support Ticket",
				reference_name=ticket.name,
			)
	except Exception:
		frappe.clear_last_message()
		frappe.log_error(frappe.get_traceback(), "Support Hub notification")


def seed_defaults():
	for field, value in DEFAULTS.items():
		if not frappe.db.sql("SELECT 1 FROM tabSingles WHERE doctype=%s AND field=%s", ("Support Hub Settings", field)):
			frappe.db.set_single_value("Support Hub Settings", field, value)
	frappe.clear_document_cache("Support Hub Settings", "Support Hub Settings")
