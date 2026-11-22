"""Ticket operations. Every state change goes through here so that validation, locking and audit stay together."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, strip_html

from support_hub.support_hub import attachments
from support_hub.support_hub import domain as d
from support_hub.support_hub import notify
from support_hub.support_hub import permissions as perm
from support_hub.support_hub import sla
from support_hub.support_hub.assignment import assign_next_agent, is_agent_eligible, why_not_eligible
from support_hub.support_hub.audit import record

PRIORITIES = ("Low", "Medium", "High", "Urgent")
SUBJECT_MAX = 200


def _require_login():
    if frappe.session.user in (None, "", "Guest"):
        frappe.throw(_("Please log in to use support."), frappe.PermissionError)
    return frappe.session.user


def _settings():
    return frappe.get_cached_doc("Support Hub Settings")


def _handover(ticket):
    """When a ticket moves to a different agent, earlier messages become private to managers."""
    if not ticket.assigned_agent or ticket.assigned_agent == ticket.last_agent:
        return
    if ticket.last_agent:
        ticket.history_from = now_datetime()
    ticket.last_agent = ticket.assigned_agent


def _save(doc):
    if doc.doctype == "Support Ticket":
        _handover(doc)
    sla.sync(doc)
    doc.flags.support_hub_service = True
    doc.save(ignore_permissions=True)
    return doc


def get_ticket(name, user=None):
    user = user or frappe.session.user
    ticket = frappe.get_doc("Support Ticket", name)
    # Same error for "missing" and "not yours": do not reveal that a ticket exists.
    if not perm.can_view_ticket(ticket, user):
        frappe.throw(_("Ticket not found."), frappe.DoesNotExistError)
    return ticket


def _clean_text(value, label, max_length):
    text = strip_html(value or "").strip()
    if not text:
        frappe.throw(_("{0} cannot be empty.").format(label))
    if len(text) > max_length:
        frappe.throw(_("{0} must be at most {1} characters.").format(label, max_length))
    return text


def resolve_customer(user):
    """Customer identity: Contact.user -> Dynamic Link to Customer."""
    rows = frappe.db.sql(
        """
        SELECT dl.link_name
        FROM `tabContact` c
        INNER JOIN `tabDynamic Link` dl
            ON dl.parent = c.name AND dl.parenttype = 'Contact' AND dl.link_doctype = 'Customer'
        WHERE c.user = %s
        ORDER BY c.modified DESC
        LIMIT 1
        """,
        (user,),
    )
    return rows[0][0] if rows else None


def _insert_message(ticket, message_type, user, content, attachment=None):
    msg = frappe.get_doc({
        "doctype": "Support Message",
        "ticket": ticket.name,
        "message_type": message_type,
        "author": user,
        "posted_on": now_datetime(),
        "content": content,
        "attachment": attachment,
    })
    msg.flags.support_hub_service = True
    msg.insert(ignore_permissions=True)
    if attachment:
        # A file follows its message's permissions, not the whole ticket's.
        frappe.db.set_value(
            "File", attachment, {"attached_to_doctype": "Support Message", "attached_to_name": msg.name},
            update_modified=False,
        )
    return msg


def _change_status(ticket, target, user, kind, reason=None, resolution_summary=None):
    previous = ticket.status
    summary = ticket.resolution_summary
    if resolution_summary is not None:
        summary = resolution_summary.strip()
    try:
        d.check_transition(previous, target, kind, has_resolution_summary=bool((summary or "").strip()))
    except d.TransitionError as e:
        frappe.throw(str(e))

    details = None
    if resolution_summary is not None and ticket.resolution_summary and ticket.resolution_summary != summary:
        details = {"previous_resolution_summary": ticket.resolution_summary}
    if resolution_summary is not None:
        ticket.resolution_summary = summary

    ticket.status = target
    now = now_datetime()
    if target == d.RESOLVED:
        ticket.resolved_on = now
    elif target == d.CLOSED:
        ticket.closed_on = now
    elif target == d.REOPENED:
        ticket.reopen_count = (ticket.reopen_count or 0) + 1
    _save(ticket)

    event = "Reopened" if target == d.REOPENED else "Status Changed"
    record(ticket.name, event, user, previous_value=previous, new_value=target, reason=reason, details=details)
    return ticket


def _reopen_window_open(ticket):
    settings = _settings()
    if not cint(settings.allow_customer_reopen):
        return False
    if not ticket.resolved_on:
        return False
    days = cint(settings.reopen_window_days)
    return get_datetime(ticket.resolved_on) >= now_datetime() - timedelta(days=days)


def create_ticket(subject, description, category, priority="Medium", related_doctype=None, related_name=None,
                  source_channel="Portal", customer=None, tenant=None, external_user=None,
                  customer_name=None, source_site=None, contact=None):
    """customer, tenant, external_user, customer_name and source_site are set only by portal_api after it has verified the tenant."""
    user = _require_login()
    subject = _clean_text(subject, _("Subject"), SUBJECT_MAX)
    description = _clean_text(description, _("Description"), _settings().max_message_length)
    if priority not in PRIORITIES:
        frappe.throw(_("Invalid priority."))

    cat = frappe.get_doc("Support Category", category) if frappe.db.exists("Support Category", category) else None
    if not cat or not cat.is_active:
        frappe.throw(_("Please choose a valid category."))

    customer = customer or resolve_customer(user)
    staff = perm.is_staff(user)
    if not customer and not staff:
        frappe.throw(_("Your login is not linked to a customer account. Please contact support."))

    if related_doctype:
        _validate_related_document(related_doctype, related_name, customer, user, staff)

    ticket = frappe.get_doc({
        "doctype": "Support Ticket",
        "naming_series": "SUP-.YYYY.-.#####",
        "subject": subject,
        "description": description,
        "status": d.NEW,
        "priority": priority,
        "category": cat.name,
        "team": cat.default_team,
        "raised_by": user,
        "customer": customer,
        "source_channel": source_channel if staff else "Portal",
        "related_doctype": related_doctype or None,
        "related_name": related_name if related_doctype else None,
        "tenant": tenant,
        "external_user": external_user,
        "customer_name": customer_name,
        "source_site": source_site,
        **(contact or {}),
    })
    sla.start(ticket)
    ticket.flags.support_hub_service = True
    ticket.insert(ignore_permissions=True)
    record(ticket.name, "Created", user, new_value=f"{cat.name} / {priority}")
    _route_new_ticket(ticket, user)
    return ticket


def _validate_related_document(doctype, name, customer, user, staff):
    allowed = frappe.get_all(
        "Support Linkable DocType",
        filters={"parent": "Support Hub Settings", "parenttype": "Support Hub Settings"},
        pluck="linked_doctype",
    )
    if doctype not in allowed:
        frappe.throw(_("{0} cannot be linked to a support ticket.").format(doctype))
    if not name or not frappe.db.exists(doctype, name):
        frappe.throw(_("The linked document was not found."))
    if not frappe.has_permission(doctype, "read", name, user=user):
        frappe.throw(_("The linked document was not found."))
    if not staff and frappe.get_meta(doctype).has_field("customer"):
        if frappe.db.get_value(doctype, name, "customer") != customer:
            frappe.throw(_("The linked document was not found."))


def _route_new_ticket(ticket, user):
    agent = assign_next_agent(ticket.team, ticket.category) if ticket.team else None
    if agent:
        ticket.assigned_agent = agent
        _change_status(ticket, d.ASSIGNED, user, d.SYSTEM, reason="Round Robin assignment")
        record(ticket.name, "Assigned", user, new_value=agent, details={"method": "round_robin", "team": ticket.team})
        notify.assigned(ticket, agent)
    else:
        _change_status(ticket, d.OPEN, user, d.SYSTEM, reason="No eligible agent; ticket is in the unassigned queue")
        record(ticket.name, "Queued", user, new_value=ticket.team or "No team",
               details={"reason": "no_eligible_agent"})


def assign_waiting(team):
    """Hand queued tickets, oldest first, to whoever is now able to take them."""
    user = frappe.session.user
    waiting = frappe.get_all(
        "Support Ticket", filters={"team": team, "status": d.OPEN, "assigned_agent": ["is", "not set"]},
        pluck="name", order_by="creation asc", limit=50,
    )
    for name in waiting:
        ticket = frappe.get_doc("Support Ticket", name)
        agent = assign_next_agent(team, ticket.category)
        if not agent:
            continue
        ticket.assigned_agent = agent
        _change_status(ticket, d.ASSIGNED, user, d.MANAGER, reason="Assigned from the queue")
        record(ticket.name, "Assigned", user, new_value=agent, details={"method": "round_robin", "team": team})
        notify.assigned(ticket, agent)


def post_reply(name, body, set_status=None, attachment=None):
    user = _require_login()
    ticket = get_ticket(name, user)
    kind = perm.actor_kind(ticket, user)
    if kind is None:
        frappe.throw(_("Ticket not found."), frappe.DoesNotExistError)
    content = _clean_text(body, _("Reply"), _settings().max_message_length)
    now = now_datetime()

    if kind == d.CUSTOMER:
        if ticket.status == d.CLOSED:
            frappe.throw(_("This ticket is closed. Please open a new ticket."))
        if ticket.status == d.RESOLVED and not _reopen_window_open(ticket):
            frappe.throw(_("The reopen window for this ticket has expired. Please open a new ticket."))
        msg = _insert_message(ticket, "Customer Reply", user, content, attachment)
        ticket.last_customer_reply_on = now
        if ticket.status == d.PENDING_CUSTOMER:
            _change_status(ticket, d.IN_PROGRESS, user, d.SYSTEM, reason="Customer replied")
        elif ticket.status == d.RESOLVED:
            _change_status(ticket, d.REOPENED, user, d.SYSTEM, reason="Customer replied within reopen window")
        else:
            _save(ticket)
        record(ticket.name, "Public Reply", user, new_value=msg.name, details={"message_type": "Customer Reply"})
        notify.customer_replied(ticket)
        return msg.name

    if kind == d.AGENT and not perm.can_work_ticket(ticket, user):
        frappe.throw(_("Assign the ticket to yourself before replying."), frappe.PermissionError)
    msg = _insert_message(ticket, "Agent Reply", user, content, attachment)
    ticket.last_agent_reply_on = now
    if not ticket.first_response_on:
        ticket.first_response_on = now
    # Whoever answers an unclaimed ticket takes it; otherwise nobody could claim it later.
    if not ticket.assigned_agent and ticket.status in (d.OPEN, d.REOPENED):
        ticket.assigned_agent = user
        record(ticket.name, "Claimed", user, new_value=user, reason="Replied to an unclaimed ticket")
    _save(ticket)
    if set_status:
        _change_status(ticket, set_status, user, kind)
    elif d.PENDING_CUSTOMER in d.TRANSITIONS.get(ticket.status, ()):
        # Support has answered. On Hold, Escalated and Pending Internal Team stay as they are.
        _change_status(ticket, d.PENDING_CUSTOMER, user, kind, reason="Support replied")
    record(ticket.name, "Public Reply", user, new_value=msg.name, details={"message_type": "Agent Reply"})
    return msg.name


def add_attachment(name, filename, content):
    """A file is a public reply: the same permission and status rules apply."""
    ticket = get_ticket(name)
    stored = attachments.save(ticket.name, filename, content)
    return post_reply(ticket.name, _("Attached file: {0}").format(stored.file_name), attachment=stored.name)


def add_internal_note(name, body):
    user = _require_login()
    ticket = get_ticket(name, user)
    if not perm.is_staff(user):
        frappe.throw(_("Ticket not found."), frappe.DoesNotExistError)
    content = _clean_text(body, _("Note"), _settings().max_message_length)
    msg = _insert_message(ticket, "Internal Note", user, content)
    record(ticket.name, "Internal Note", user, new_value=msg.name)
    return msg.name


def set_status(name, status, resolution_summary=None, reason=None):
    user = _require_login()
    ticket = get_ticket(name, user)
    kind = perm.actor_kind(ticket, user)
    if kind is None:
        frappe.throw(_("Ticket not found."), frappe.DoesNotExistError)
    if kind == d.AGENT and not perm.can_work_ticket(ticket, user):
        frappe.throw(_("Assign the ticket to yourself before changing its status."), frappe.PermissionError)
    if status == d.CLOSED and not (reason or "").strip():
        frappe.throw(_("A reason is required to close a ticket."))
    if kind == d.CUSTOMER:
        if status != d.REOPENED or ticket.status != d.RESOLVED or not _reopen_window_open(ticket):
            frappe.throw(_("You can only reopen a resolved ticket within the reopen window."), frappe.PermissionError)
    if status == d.ON_HOLD:
        frappe.throw(_("Use Place on Hold to put a ticket on hold."))
    summary = None
    if resolution_summary is not None:
        summary = strip_html(resolution_summary).strip()
    return _change_status(ticket, status, user, kind, reason=reason, resolution_summary=summary).name


def place_hold(name, hold_reason, expected_resume_on=None, internal_note=None, notify_customer=None, affects_sla=0):
    user = _require_login()
    ticket = get_ticket(name, user)
    kind = perm.actor_kind(ticket, user)
    if kind is None or not perm.can_work_ticket(ticket, user):
        frappe.throw(_("Assign the ticket to yourself before placing it on hold."), frappe.PermissionError)
    if ticket.active_hold:
        frappe.throw(_("This ticket is already on hold."))
    try:
        d.check_hold(ticket.status, kind)
    except d.TransitionError as e:
        frappe.throw(str(e))

    reason = frappe.get_doc("Support Hold Reason", hold_reason) if frappe.db.exists("Support Hold Reason", hold_reason) else None
    if not reason or not reason.is_active:
        frappe.throw(_("Please choose a valid hold reason."))
    if reason.requires_expected_resume and not expected_resume_on:
        frappe.throw(_("An expected resume date is required for this reason."))
    if expected_resume_on:
        expected_resume_on = get_datetime(expected_resume_on)
        if expected_resume_on <= now_datetime():
            frappe.throw(_("The expected resume date must be in the future."))

    notify = cint(reason.default_notify_customer) if notify_customer is None else cint(notify_customer)
    now = now_datetime()
    previous = ticket.status
    hold = frappe.get_doc({
        "doctype": "Support Hold History",
        "ticket": ticket.name,
        "hold_reason": reason.name,
        "from_status": previous,
        "placed_by": user,
        "placed_on": now,
        "expected_resume_on": expected_resume_on,
        "internal_note": strip_html(internal_note or "").strip() or None,
        "notify_customer": notify,
        "affects_sla": cint(affects_sla),
        "is_active": 1,
    })
    hold.flags.support_hub_service = True
    hold.insert(ignore_permissions=True)

    ticket.status = d.ON_HOLD
    ticket.active_hold = hold.name
    ticket.hold_from_status = previous
    _save(ticket)
    record(ticket.name, "Hold Placed", user, previous_value=previous, new_value=d.ON_HOLD, reason=reason.name,
           details={
               "hold": hold.name,
               "expected_resume_on": str(expected_resume_on) if expected_resume_on else None,
               "notify_customer": notify,
               "affects_sla": cint(affects_sla),
           })
    return hold.name


def resume_hold(name, resume_to=None, note=None):
    user = _require_login()
    ticket = get_ticket(name, user)
    kind = perm.actor_kind(ticket, user)
    if kind is None or not perm.can_work_ticket(ticket, user):
        frappe.throw(_("Assign the ticket to yourself before resuming it."), frappe.PermissionError)
    if ticket.status != d.ON_HOLD or not ticket.active_hold:
        frappe.throw(_("This ticket is not on hold."))

    target = resume_to or ticket.hold_from_status
    try:
        d.check_resume(ticket.hold_from_status, target, kind)
    except d.TransitionError as e:
        frappe.throw(str(e))
    if target == d.ASSIGNED and not ticket.assigned_agent:
        frappe.throw(_("A ticket without an assigned agent cannot resume as Assigned."))

    hold = frappe.get_doc("Support Hold History", ticket.active_hold)
    now = now_datetime()
    duration = d.hold_duration_seconds(get_datetime(hold.placed_on), now)
    hold.resumed_by = user
    hold.resumed_on = now
    hold.duration_seconds = duration
    hold.resume_to_status = target
    hold.is_active = 0
    hold.flags.support_hub_service = True
    hold.save(ignore_permissions=True)

    ticket.status = target
    ticket.active_hold = None
    ticket.hold_from_status = None
    _save(ticket)
    record(ticket.name, "Hold Resumed", user, previous_value=d.ON_HOLD, new_value=target,
           reason=(note or "").strip() or None, details={"hold": hold.name, "duration_seconds": duration})
    return hold.name


def confirm_resolution(name):
    """The requester accepts the resolution, which closes the ticket."""
    user = _require_login()
    ticket = get_ticket(name, user)
    if ticket.raised_by != user or ticket.status != d.RESOLVED:
        frappe.throw(_("Only a resolved request can be confirmed."))
    return _change_status(ticket, d.CLOSED, user, d.SYSTEM, reason="Confirmed by customer").name


def claim_ticket(name):
    user = _require_login()
    ticket = get_ticket(name, user)
    kind = perm.actor_kind(ticket, user)
    if kind not in (d.AGENT, d.MANAGER):
        frappe.throw(_("Ticket not found."), frappe.DoesNotExistError)
    if ticket.assigned_agent:
        frappe.throw(_("This ticket is already assigned."))
    if kind == d.AGENT:
        if ticket.team not in perm.team_names_for(user):
            frappe.throw(_("Only members of the ticket's team can claim it."), frappe.PermissionError)
        if not is_agent_eligible(user, ticket.category):
            frappe.throw(_("You are not available for new tickets right now."), frappe.PermissionError)
    if ticket.status not in (d.OPEN, d.REOPENED):
        frappe.throw(_("This ticket cannot be claimed in status {0}.").format(ticket.status))
    ticket.assigned_agent = user
    _change_status(ticket, d.ASSIGNED, user, kind, reason="Claimed from queue")
    record(ticket.name, "Claimed", user, new_value=user)
    return ticket.name


def release_ticket(name, reason):
    user = _require_login()
    ticket = get_ticket(name, user)
    kind = perm.actor_kind(ticket, user)
    if kind not in (d.AGENT, d.MANAGER) or not perm.can_work_ticket(ticket, user):
        frappe.throw(_("Only the assigned agent or a manager can release this ticket."), frappe.PermissionError)
    reason = strip_html(reason or "").strip()
    if not reason:
        frappe.throw(_("A reason is required to release a ticket."))
    previous_agent = ticket.assigned_agent
    ticket.assigned_agent = None
    _change_status(ticket, d.OPEN, user, kind, reason=reason)
    record(ticket.name, "Released", user, previous_value=previous_agent, reason=reason)
    return ticket.name


def reassign_ticket(name, agent, reason, override=False):
    user = _require_login()
    if not perm.is_manager(user):
        frappe.throw(_("Only a manager can reassign tickets."), frappe.PermissionError)
    ticket = get_ticket(name, user)
    if ticket.status in (d.CLOSED, d.RESOLVED):
        frappe.throw(_("A {0} ticket cannot be reassigned.").format(ticket.status))
    reason = strip_html(reason or "").strip()
    if not reason:
        frappe.throw(_("A reason is required to reassign a ticket."))
    if not frappe.db.exists("User", agent):
        frappe.throw(_("Agent not found."))
    if ticket.team and ticket.team not in perm.team_names_for(agent):
        frappe.throw(_("{0} is not a member of the ticket's team.").format(agent))

    eligible = is_agent_eligible(agent, ticket.category)
    if not eligible:
        works, why = why_not_eligible(agent, ticket.category)
        if not works:
            # No override: they could not open the ticket after receiving it.
            frappe.throw(_("{0} cannot receive tickets: {1}.").format(agent, why))
        if not override:
            frappe.throw(_("{0} is not free right now: {1}. Tick 'Assign even if they are away or full' "
                           "to assign anyway.").format(agent, why))

    previous = ticket.assigned_agent
    ticket.assigned_agent = agent
    if ticket.status == d.OPEN:
        _change_status(ticket, d.ASSIGNED, user, d.MANAGER, reason=reason)
    else:
        _save(ticket)
    event = "Admin Override" if (override and not eligible) else "Reassigned"
    record(ticket.name, event, user, previous_value=previous, new_value=agent, reason=reason,
           is_override=(override and not eligible), details={"eligible": eligible})
    if agent != previous:
        notify.assigned(ticket, agent)
    return ticket.name
