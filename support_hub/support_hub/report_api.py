"""Manager report: workload, lateness and speed. Times are plain elapsed time, day and night."""

from statistics import median

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime, nowdate

from support_hub.support_hub import domain as d
from support_hub.support_hub import permissions as perm
from support_hub.support_hub import sla

DONE = (d.RESOLVED, d.CLOSED)


def _seconds(start, end):
	return max(0, (get_datetime(end) - get_datetime(start)).total_seconds())


def _typical(values):
	return int(median(values)) if values else None


def _percent(part, whole):
	return round(100 * part / whole) if whole else None


def _done_on(ticket):
	return getdate(ticket.resolved_on or ticket.closed_on) if ticket.status in DONE and (ticket.resolved_on or ticket.closed_on) else None


def _summary(tickets, since, until):
	"""The same measures for any period, for the whole team or one agent. "open" and "late" are as of now."""
	opened = [t for t in tickets if since <= getdate(t.creation) <= until]
	solved = [t for t in tickets if _done_on(t) and since <= _done_on(t) <= until and t.resolved_on]
	waiting = [t for t in tickets if t.status not in DONE]
	with_target = [t for t in solved if t.resolution_due]
	return {
		"opened": len(opened),
		"solved": len(solved),
		"open": len(waiting),
		"late": sum(1 for t in waiting if t.late),
		"first_response": _typical([_seconds(t.creation, t.first_response_on) for t in opened if t.first_response_on]),
		"resolution": _typical([_seconds(t.creation, t.resolved_on) for t in solved]),
		"sla_met": _percent(sum(1 for t in with_target if get_datetime(t.resolved_on) <= get_datetime(t.resolution_due)), len(with_target)),
		"reopened": sum(1 for t in opened if cint(t.reopen_count)),
	}


def _whose_move(ticket):
	if not ticket.assigned_agent:
		return "Nobody has taken it"
	if ticket.status == d.PENDING_CUSTOMER:
		return "Waiting for the customer"
	if ticket.status in (d.ON_HOLD, d.PENDING_INTERNAL):
		return "On hold or with another team"
	return "Waiting for us"


def _age_group(seconds):
	day = 86400
	return 0 if seconds < day else 1 if seconds < 3 * day else 2 if seconds < 7 * day else 3


def _counts(rows, key):
	totals = {}
	for row in rows:
		label = row.get(key) or "—"
		totals[label] = totals.get(label, 0) + 1
	return sorted(({"label": k, "value": v} for k, v in totals.items()), key=lambda r: (-r["value"], r["label"]))


@frappe.whitelist()
def get_report(days=30):
	if frappe.session.user == "Guest" or not perm.is_manager(frappe.session.user):
		frappe.throw(_("Only a Support Manager can see reports."), frappe.PermissionError)
	days = min(max(cint(days) or 30, 1), 365)
	today = getdate(nowdate())
	since = getdate(add_days(today, 1 - days))
	before = getdate(add_days(since, -days))  # the period just before, for comparison
	tickets = frappe.get_all(
		"Support Ticket",
		or_filters=[["creation", ">=", before], ["resolved_on", ">=", before], ["status", "not in", DONE]],
		fields=["name", "subject", "priority", "category", "assigned_agent", "reopen_count", *sla.ROW_FIELDS],
		order_by="creation asc",
	)
	now = now_datetime()
	for ticket in tickets:
		state = sla.describe(ticket)
		overdue = [-v["seconds_left"] for v in state.values() if v["state"] == "breached"]
		ticket.late = bool(overdue)
		ticket.due_soon = not overdue and any(v["state"] == "due_soon" for v in state.values())
		ticket.late_by = int(max(overdue)) if overdue else 0

	profiles = {
		p.user: p for p in frappe.get_all("Support Agent Profile", fields=["user", "availability", "max_active_tickets"])
	}
	calls = frappe.get_all("Support Call", filters={"creation": [">=", since]}, fields=["agent", "status", "duration"])
	callbacks = set(frappe.get_all("Support Call", filters={"status": "Requested"}, pluck="ticket"))
	names = sorted(set(profiles) | {t.assigned_agent for t in tickets if t.assigned_agent})
	agents = []
	for user in names:
		mine = [t for t in tickets if t.assigned_agent == user]
		talked = [c for c in calls if c.agent == user and c.status in ("Answered", "Completed")]
		profile = profiles.get(user) or {}
		agents.append(dict(
			_summary(mine, since, today), agent=user, availability=profile.get("availability"),
			capacity=profile.get("max_active_tickets"), calls=len(talked),
			call_time=int(sum(c.duration or 0 for c in talked)),
		))

	daily = []
	for i in range(days):
		day = getdate(add_days(since, i))
		daily.append({
			"day": str(day),
			"opened": sum(1 for t in tickets if getdate(t.creation) == day),
			"solved": sum(1 for t in tickets if _done_on(t) == day),
			# Still unsolved at the end of that day.
			"backlog": sum(1 for t in tickets if getdate(t.creation) <= day and not (_done_on(t) and _done_on(t) <= day)),
		})

	waiting = [t for t in tickets if t.status not in DONE]
	ages = [0, 0, 0, 0]
	moves = {}
	for t in waiting:
		ages[_age_group(_seconds(t.creation, now))] += 1
		moves[_whose_move(t)] = moves.get(_whose_move(t), 0) + 1
	previous = _summary(tickets, before, getdate(add_days(since, -1)))
	return {
		"days": days,
		"totals": _summary(tickets, since, today),
		"previous": {k: previous[k] for k in ("opened", "solved", "first_response", "resolution", "sla_met", "reopened")},
		"agents": agents,
		"daily": daily,
		"ages": [{"label": label, "value": value} for label, value in zip(("Under 1 day", "1 to 3 days", "3 to 7 days", "Over 7 days"), ages)],
		"moves": sorted(({"label": k, "value": v} for k, v in moves.items()), key=lambda r: -r["value"]),
		"by_category": _counts([t for t in tickets if since <= getdate(t.creation)], "category"),
		# Most overdue first, then oldest.
		"open_tickets": [
			{
				"name": t.name, "subject": t.subject, "priority": t.priority, "status": t.status,
				"agent": t.assigned_agent, "opened": t.creation, "age": int(_seconds(t.creation, now)),
				"due": t.resolution_due, "late_by": t.late_by,
				"first_response": int(_seconds(t.creation, t.first_response_on)) if t.first_response_on else None,
				"flags": [name for name, on in (
					("late", t.late), ("due_soon", t.due_soon), ("unassigned", not t.assigned_agent),
					("unanswered", not t.first_response_on), ("callback", t.name in callbacks),
				) if on],
			}
			for t in sorted(waiting, key=lambda t: (-t.late_by, t.creation))[:200]
		],
	}
