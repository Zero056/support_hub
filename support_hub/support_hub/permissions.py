import frappe

from support_hub.support_hub import domain as d

AGENT_ROLE = "Support Agent"
MANAGER_ROLE = "Support Manager"
GUEST = "Guest"


def roles(user):
    return set(frappe.get_roles(user))


def is_manager(user):
    return bool({MANAGER_ROLE, "System Manager"} & roles(user)) or user == "Administrator"


def is_staff(user):
    return is_manager(user) or AGENT_ROLE in roles(user)


def team_names_for(user):
    return frappe.get_all(
        "Support Team Member", filters={"user": user, "parenttype": "Support Team"}, pluck="parent"
    )


def history_from(ticket, user):
    """Messages older than this are hidden from this user: an agent taking over starts a new chat."""
    if is_manager(user) or ticket.raised_by == user:
        return None
    return ticket.history_from


def can_view_ticket(ticket, user):
    if is_manager(user):
        return True
    if ticket.raised_by == user:
        return True
    if AGENT_ROLE in roles(user):
        # Once a ticket has an agent, only that agent (and managers) can open it.
        if ticket.assigned_agent:
            return ticket.assigned_agent == user
        return ticket.team in team_names_for(user)
    return False


def can_work_ticket(ticket, user):
    return is_manager(user) or (AGENT_ROLE in roles(user) and ticket.assigned_agent == user)


def actor_kind(ticket, user):
    if is_manager(user):
        return d.MANAGER
    if AGENT_ROLE in roles(user):
        return d.AGENT
    if ticket.raised_by == user:
        return d.CUSTOMER
    return None


def ticket_query_conditions(user=None):
    user = user or frappe.session.user
    if is_manager(user):
        return ""
    user_sql = frappe.db.escape(user)
    if AGENT_ROLE in roles(user):
        teams = team_names_for(user)
        team_sql = ", ".join(frappe.db.escape(t) for t in teams) or "''"
        return (
            f"(`tabSupport Ticket`.`assigned_agent` = {user_sql} "
            f"OR (IFNULL(`tabSupport Ticket`.`assigned_agent`, '') = '' "
            f"AND `tabSupport Ticket`.`team` IN ({team_sql})))"
        )
    return f"`tabSupport Ticket`.`raised_by` = {user_sql}"


def ticket_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if ptype == "read":
        return can_view_ticket(doc, user)
    return is_manager(user)


def child_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if ptype != "read":
        return False
    if doc.doctype == "Support Ticket Audit":
        return is_manager(user) or "System Manager" in roles(user)
    if doc.doctype == "Support Hold History" and not is_staff(user):
        return False
    if doc.doctype == "Support Message" and doc.message_type == "Internal Note" and not is_staff(user):
        return False
    ticket = frappe.get_doc("Support Ticket", doc.ticket)
    since = history_from(ticket, user)
    written = doc.get("posted_on") or doc.get("placed_on")
    if since and written and frappe.utils.get_datetime(written) < frappe.utils.get_datetime(since):
        return False
    return can_view_ticket(ticket, user)


def _child_conditions(doctype, user):
    """Rows are visible when their ticket is visible to the user."""
    scope = ticket_query_conditions(user)
    if not scope:
        return ""
    condition = f"`tab{doctype}`.`ticket` IN (SELECT `tabSupport Ticket`.`name` FROM `tabSupport Ticket` WHERE {scope})"
    if is_staff(user):
        dated = "placed_on" if doctype == "Support Hold History" else "posted_on"
        condition += (
            f" AND NOT EXISTS (SELECT 1 FROM `tabSupport Ticket` t WHERE t.name = `tab{doctype}`.`ticket` "
            f"AND t.history_from > `tab{doctype}`.`{dated}`)"
        )
    return condition


def message_query_conditions(user=None):
    user = user or frappe.session.user
    condition = _child_conditions("Support Message", user)
    if condition and not is_staff(user):
        condition += " AND `tabSupport Message`.`message_type` IN ('Customer Reply', 'Agent Reply')"
    return condition


def hold_query_conditions(user=None):
    user = user or frappe.session.user
    if is_manager(user):
        return ""
    return _child_conditions("Support Hold History", user) if is_staff(user) else "1=0"


def audit_query_conditions(user=None):
    user = user or frappe.session.user
    if is_manager(user) or "System Manager" in roles(user):
        return ""
    return "1=0"


def has_app_permission():
    return is_staff(frappe.session.user)


def call_query_conditions(user=None):
    user = user or frappe.session.user
    if is_manager(user):
        return ""
    if not is_staff(user):
        return "1=0"
    # Own calls, plus calls on visible tickets made since the ticket was handed to this agent.
    return (
        f"(`tabSupport Call`.`agent` = {frappe.db.escape(user)} OR EXISTS (SELECT 1 FROM `tabSupport Ticket` "
        f"WHERE `tabSupport Ticket`.`name` = `tabSupport Call`.`ticket` AND ({ticket_query_conditions(user)}) "
        f"AND (`tabSupport Ticket`.`history_from` IS NULL OR `tabSupport Call`.`creation` >= `tabSupport Ticket`.`history_from`)))"
    )


def call_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    if is_manager(user):
        return True
    if not is_staff(user):
        return False
    if doc.agent == user or (ptype == "create" and not doc.ticket):
        return True
    if not doc.ticket:
        return False
    ticket = frappe.get_doc("Support Ticket", doc.ticket)
    since = history_from(ticket, user)
    if since and doc.creation and frappe.utils.get_datetime(doc.creation) < frappe.utils.get_datetime(since):
        return False
    return can_view_ticket(ticket, user)
