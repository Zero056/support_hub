"""HTTP entry points. Mutations are POST-only. Every handler delegates authorization to services/permissions."""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_datetime, now_datetime

from support_hub.support_hub import domain as d
from support_hub.support_hub import live
from support_hub.support_hub import receipts
from support_hub.support_hub import permissions as perm
from support_hub.support_hub import services
from support_hub.support_hub import sla

CUSTOMER_FIELDS = (
    "name", "subject", "description", "status", "priority", "category", "creation", "modified",
    "reopen_count", "first_response_on", "resolution_summary", "resolved_on", "closed_on",
)
STAFF_FIELDS = CUSTOMER_FIELDS + (
    "team", "assigned_agent", "raised_by", "customer", "source_channel", "related_doctype",
    "related_name", "customer_name", "source_site", "sender_name", "sender_email", "sender_phone", "active_hold", "hold_from_status", "last_customer_reply_on", "last_agent_reply_on",
)
CUSTOMER_MESSAGE_TYPES = ("Customer Reply", "Agent Reply")


def _ticket_payload(ticket, user):
    staff = perm.is_manager(user) or (
        perm.is_staff(user)
        and (ticket.assigned_agent == user or ticket.team in perm.team_names_for(user))
    )
    fields = STAFF_FIELDS if staff else CUSTOMER_FIELDS
    data = {f: ticket.get(f) for f in fields}
    since = perm.history_from(ticket, user) if staff else None
    data["messages"] = _messages(ticket.name, staff, since)
    data["history_hidden"] = bool(since)
    data["sla"] = sla.describe(ticket)
    data["creation"] = ticket.creation
    if not staff and receipts.enabled("track_support_seen"):
        data["opening_seen"] = ticket.opening_seen_by_support_on
    if staff:
        data["external_user"] = ticket.external_user
        data["allowed"] = _allowed(ticket, user)
        data["hold_history"] = frappe.get_all(
            "Support Hold History",
            filters={"ticket": ticket.name, **({"placed_on": [">=", since]} if since else {})},
            fields=["name", "hold_reason", "from_status", "placed_by", "placed_on", "expected_resume_on",
                    "notify_customer", "affects_sla", "is_active", "resumed_by", "resumed_on",
                    "duration_seconds", "resume_to_status"],
            order_by="placed_on asc",
        )
    return data


def _allowed(ticket, user):
    kind = perm.actor_kind(ticket, user)
    work = perm.can_work_ticket(ticket, user)
    status = ticket.status
    statuses = []
    if work and status != d.ON_HOLD:
        statuses = sorted(
            target for target in d.TRANSITIONS.get(status, ())
            if target != d.ASSIGNED and kind in d.allowed_actors(status, target)
        )
    manager = perm.is_manager(user)
    team_members = frappe.get_all(
        "Support Team Member", filters={"parent": ticket.team, "parenttype": "Support Team"}, pluck="user"
    ) if manager and ticket.team else []
    return {
        "work": work,
        "claim": not ticket.assigned_agent and status in (d.OPEN, d.REOPENED),
        "release": bool(ticket.assigned_agent) and work and d.OPEN in d.TRANSITIONS.get(status, ()),
        "reassign": manager and status not in (d.CLOSED, d.RESOLVED),
        "hold": work and not ticket.active_hold and status in d.HOLDABLE,
        "resume": work and status == d.ON_HOLD,
        "audit": manager,
        "statuses": statuses,
        "team_members": sorted(
            m for m in team_members if frappe.db.exists("Support Agent Profile", m)
        ),
    }


@frappe.whitelist()
def form_options():
    """Choices for the new-ticket and hold forms."""
    if frappe.session.user == "Guest":
        frappe.throw(frappe._("Please log in to use support."), frappe.PermissionError)
    return {
        "categories": frappe.get_all("Support Category", filters={"is_active": 1}, pluck="name", order_by="name"),
        "hold_reasons": frappe.get_all(
            "Support Hold Reason", filters={"is_active": 1},
            fields=["name", "requires_expected_resume"], order_by="sort_order",
        ),
    }


def _messages(ticket_name, staff, since=None):
    own_type, field, setting = (
        ("Agent Reply", "seen_by_customer_on", "track_customer_seen") if staff
        else ("Customer Reply", "seen_by_support_on", "track_support_seen")
    )
    tracked = receipts.enabled(setting)
    filters = {"ticket": ticket_name}
    if not staff:
        filters["message_type"] = ["in", list(CUSTOMER_MESSAGE_TYPES)]
    if since:
        filters["posted_on"] = [">=", since]
    messages = frappe.get_all(
        "Support Message",
        filters=filters,
        fields=["name", "message_type", "author", "posted_on", "content", "attachment", field],
        order_by="posted_on asc, creation asc",
    )
    for message in messages:
        seen = message.pop(field)
        if tracked and message.message_type == own_type:
            message["seen"] = seen
    return _with_files(messages)


def _with_files(messages):
    for message in messages:
        if message.attachment:
            message["file_name"], message["file_url"] = frappe.db.get_value(
                "File", message.attachment, ["file_name", "file_url"]
            ) or (None, None)
    return messages


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60)
def upload_attachment(name):
    upload = frappe.request.files.get("file")
    if not upload:
        frappe.throw(frappe._("Choose a file."))
    return {"message": services.add_attachment(name, upload.filename, upload.stream.read())}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def create_ticket(subject, description, category, priority="Medium", related_doctype=None, related_name=None):
    ticket = services.create_ticket(subject, description, category, priority, related_doctype, related_name)
    return _ticket_payload(ticket, frappe.session.user)


@frappe.whitelist(methods=["POST"])
def mark_seen(name):
    """Called by the screen once the conversation is actually shown."""
    user = frappe.session.user
    receipts.mark_seen(services.get_ticket(name, user), user)


@frappe.whitelist()
def get_ticket(name):
    user = frappe.session.user
    ticket = services.get_ticket(name, user)
    return _ticket_payload(ticket, user)


@frappe.whitelist()
def list_my_tickets(limit=50):
    user = frappe.session.user
    if user in (None, "", "Guest"):
        frappe.throw(frappe._("Please log in to use support."), frappe.PermissionError)
    rows = frappe.get_all(
        "Support Ticket",
        filters={"raised_by": user},
        fields=["name", "subject", "priority", "category", "modified", "reopen_count", *sla.ROW_FIELDS],
        order_by="modified desc",
        limit=min(int(limit), 100),
    )
    return [dict(row, sla=sla.describe(row)) for row in rows]


@frappe.whitelist()
def list_queue(status=None, limit=100):
    user = frappe.session.user
    if not perm.is_staff(user):
        frappe.throw(frappe._("Not permitted."), frappe.PermissionError)
    filters = {}
    if status:
        filters["status"] = status
    rows = frappe.get_list(
        "Support Ticket",
        filters=filters,
        fields=["name", "subject", "priority", "category", "team", "assigned_agent", "customer_name", "modified", *sla.ROW_FIELDS],
        order_by="modified desc",
        limit=min(int(limit), 200),
    )
    return [dict(row, sla=sla.describe(row)) for row in rows]


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60)
def reply(name, body, set_status=None):
    message = services.post_reply(name, body, set_status=set_status)
    return {"message": message}


@frappe.whitelist(methods=["POST"])
def add_internal_note(name, body):
    return {"message": services.add_internal_note(name, body)}


@frappe.whitelist(methods=["POST"])
def change_status(name, status, resolution_summary=None, reason=None):
    return {"ticket": services.set_status(name, status, resolution_summary=resolution_summary, reason=reason)}


@frappe.whitelist(methods=["POST"])
def place_on_hold(name, hold_reason, expected_resume_on=None, internal_note=None, notify_customer=None, affects_sla=0):
    return {"hold": services.place_hold(name, hold_reason, expected_resume_on, internal_note,
                                        notify_customer, affects_sla)}


@frappe.whitelist(methods=["POST"])
def resume_hold(name, resume_to=None, note=None):
    return {"hold": services.resume_hold(name, resume_to, note)}


@frappe.whitelist(methods=["POST"])
def claim_ticket(name):
    return {"ticket": services.claim_ticket(name)}


@frappe.whitelist(methods=["POST"])
def release_ticket(name, reason):
    return {"ticket": services.release_ticket(name, reason)}


@frappe.whitelist(methods=["POST"])
def reassign_ticket(name, agent, reason, override=0):
    return {"ticket": services.reassign_ticket(name, agent, reason, override=bool(int(override)))}


@frappe.whitelist()
def get_audit(name):
    user = frappe.session.user
    if not (perm.is_manager(user) or "System Manager" in perm.roles(user)):
        frappe.throw(frappe._("Not permitted."), frappe.PermissionError)
    services.get_ticket(name, user)
    return frappe.get_all(
        "Support Ticket Audit",
        filters={"ticket": name},
        fields=["name", "event_type", "event_on", "actor", "previous_value", "new_value",
                "reason", "is_override", "details"],
        order_by="event_on asc, creation asc",
        limit=1000,
    )


@frappe.whitelist()
def active_holds():
    user = frappe.session.user
    if not perm.is_manager(user):
        frappe.throw(frappe._("Not permitted."), frappe.PermissionError)
    now = now_datetime()
    rows = frappe.get_all(
        "Support Hold History",
        filters={"is_active": 1},
        fields=["name", "ticket", "hold_reason", "from_status", "placed_by", "placed_on",
                "expected_resume_on", "affects_sla"],
        order_by="placed_on asc",
        limit=500,
    )
    for row in rows:
        row["elapsed_seconds"] = d.hold_duration_seconds(get_datetime(row.placed_on), now)
        row["overdue"] = bool(row.expected_resume_on and get_datetime(row.expected_resume_on) < now)
    return rows


@frappe.whitelist()
def my_notifications():
    user = frappe.session.user
    if not perm.is_staff(user):
        frappe.throw(frappe._("Not permitted."), frappe.PermissionError)
    mine = {"for_user": user, "document_type": "Support Ticket"}
    return {
        "items": frappe.get_all("Notification Log", filters=mine, limit=15, order_by="creation desc",
                                fields=["name", "subject", "document_name", "read", "creation"]),
        "unread": frappe.db.count("Notification Log", dict(mine, read=0)),
    }


@frappe.whitelist(methods=["POST"])
def mark_notifications_read(ticket=None):
    """Only ever touches the caller's own notifications."""
    filters = {"for_user": frappe.session.user, "document_type": "Support Ticket", "read": 0}
    if ticket:
        filters["document_name"] = ticket
    for name in frappe.get_all("Notification Log", filters=filters, pluck="name"):
        frappe.db.set_value("Notification Log", name, "read", 1, update_modified=False)


@frappe.whitelist()
def poll(name, typing=0):
    user = frappe.session.user
    ticket = services.get_ticket(name, user)
    side = "agent" if perm.is_staff(user) else "customer"
    return live.state(ticket.name, side, bool(frappe.utils.cint(typing)))
