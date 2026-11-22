"""SLA deadlines. Targets come from Support Hub Settings; time is counted around the clock.

The clock stops while a ticket waits for the customer, is resolved or closed, or is on a
hold that was marked as stopping it. Stopped time is added to the deadlines when it restarts.
"""

import frappe
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime

from support_hub.support_hub import domain as d

PRIORITIES = ("Urgent", "High", "Medium", "Low")
HOUR = 3600
# Starting values: (first response, resolution), in seconds like any Duration field.
DEFAULTS = {
    "Urgent": (HOUR, 4 * HOUR), "High": (4 * HOUR, 8 * HOUR),
    "Medium": (8 * HOUR, 24 * HOUR), "Low": (24 * HOUR, 72 * HOUR),
}
FIELDS = ("first_response_due", "resolution_due", "sla_paused_on")


def fieldnames(priority):
    key = priority.lower()
    return f"sla_{key}_response", f"sla_{key}_resolution"


def targets():
    settings = frappe.get_cached_doc("Support Hub Settings")
    return {p: tuple(flt(settings.get(f)) for f in fieldnames(p)) for p in PRIORITIES}


def start(ticket, at=None):
    """Set deadlines from the priority. A target of 0 means no SLA for it."""
    at = get_datetime(at) if at else now_datetime()
    response, resolution = targets().get(ticket.priority, (0, 0))
    ticket.first_response_due = add_to_date(at, seconds=int(response)) if response else None
    ticket.resolution_due = add_to_date(at, seconds=int(resolution)) if resolution else None


def retarget(old: dict, new: dict) -> int:
    """Move the deadlines of unfinished tickets after targets change. Returns how many moved.

    A deadline shifts by the difference between the old and new target, so time already
    added for pauses is kept. Resolved and closed tickets keep what they were judged by,
    and so does a first response that has already happened.
    """
    changed = [p for p in PRIORITIES if old.get(p) != new.get(p)]
    if not changed:
        return 0
    rows = frappe.get_all(
        "Support Ticket",
        filters={"priority": ["in", changed], "status": ["not in", (d.RESOLVED, d.CLOSED)]},
        fields=["name", "priority", "creation", "first_response_on", "first_response_due", "resolution_due"],
    )
    moved = 0
    for row in rows:
        values = {}
        for index, field in enumerate(("first_response_due", "resolution_due")):
            before, after = old[row.priority][index], new[row.priority][index]
            if before == after or (field == "first_response_due" and row.first_response_on):
                continue
            if not after:
                values[field] = None
            elif row.get(field) and before:
                values[field] = add_to_date(row.get(field), seconds=int(after - before))
            else:
                values[field] = add_to_date(row.creation, seconds=int(after))
        if values:
            frappe.db.set_value("Support Ticket", row.name, values, update_modified=False)
            moved += 1
    return moved


def _stopped(ticket):
    if ticket.status in (d.PENDING_CUSTOMER, d.RESOLVED, d.CLOSED):
        return True
    if ticket.status == d.ON_HOLD and ticket.active_hold:
        return bool(cint(frappe.db.get_value("Support Hold History", ticket.active_hold, "affects_sla")))
    return False


def sync(ticket):
    """Stop or restart the clock to match the ticket's status. Called on every service save."""
    stopped = _stopped(ticket)
    if stopped and not ticket.sla_paused_on:
        ticket.sla_paused_on = now_datetime()
    elif not stopped and ticket.sla_paused_on:
        seconds = int((now_datetime() - get_datetime(ticket.sla_paused_on)).total_seconds())
        if ticket.resolution_due:
            ticket.resolution_due = add_to_date(ticket.resolution_due, seconds=seconds)
        if ticket.first_response_due and not ticket.first_response_on:
            ticket.first_response_due = add_to_date(ticket.first_response_due, seconds=seconds)
        ticket.sla_paused_on = None


def describe(row):
    """What screens show. Durations, not clock times, so server time zones do not matter."""
    now = now_datetime()
    finished = row.get("status") in (d.RESOLVED, d.CLOSED)
    finished_at = (row.get("resolved_on") or row.get("closed_on")) if finished else None
    paused = row.get("sla_paused_on")
    result = {}
    for key, due, done_at in (
        ("first_response", row.get("first_response_due"), row.get("first_response_on") or finished_at),
        ("resolution", row.get("resolution_due"), finished_at),
    ):
        if not due:
            continue
        due = get_datetime(due)
        total = (due - get_datetime(row.get("creation"))).total_seconds()
        state, left = d.sla_state(
            due, get_datetime(done_at) if done_at else None,
            get_datetime(paused) if paused else None, now, total,
        )
        result[key] = {"state": state, "seconds_left": left}
    return result


# Columns describe() needs when rows come from a list query.
ROW_FIELDS = ["status", "creation", "first_response_on", "resolved_on", "closed_on", *FIELDS]


def seed_defaults():
    """Fill targets that were never set."""
    for priority, values in DEFAULTS.items():
        for field, value in zip(fieldnames(priority), values):
            # Check for the row itself: an unset Float reads back as 0, which means "no deadline".
            if not frappe.db.sql("SELECT 1 FROM tabSingles WHERE doctype=%s AND field=%s", ("Support Hub Settings", field)):
                frappe.db.set_single_value("Support Hub Settings", field, value)
    frappe.clear_document_cache("Support Hub Settings", "Support Hub Settings")
