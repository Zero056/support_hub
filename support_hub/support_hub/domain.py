"""Pure business rules for Support Hub. No Frappe imports, so these run under plain Python."""

from datetime import datetime

NEW = "New"
OPEN = "Open"
ASSIGNED = "Assigned"
IN_PROGRESS = "In Progress"
PENDING_CUSTOMER = "Pending Customer"
ON_HOLD = "On Hold"
PENDING_INTERNAL = "Pending Internal Team"
ESCALATED = "Escalated"
RESOLVED = "Resolved"
CLOSED = "Closed"
REOPENED = "Reopened"

CUSTOMER = "customer"
AGENT = "agent"
MANAGER = "manager"
SYSTEM = "system"

TRANSITIONS = {
    NEW: {OPEN, ASSIGNED},
    OPEN: {ASSIGNED, IN_PROGRESS, PENDING_CUSTOMER, PENDING_INTERNAL, ESCALATED, RESOLVED},
    ASSIGNED: {OPEN, IN_PROGRESS, PENDING_CUSTOMER, PENDING_INTERNAL, ESCALATED, RESOLVED},
    IN_PROGRESS: {PENDING_CUSTOMER, PENDING_INTERNAL, ESCALATED, RESOLVED},
    PENDING_CUSTOMER: {IN_PROGRESS, RESOLVED},
    PENDING_INTERNAL: {IN_PROGRESS, ESCALATED, RESOLVED},
    ESCALATED: {IN_PROGRESS, PENDING_INTERNAL, ASSIGNED, RESOLVED},
    RESOLVED: {CLOSED, REOPENED},
    CLOSED: {REOPENED},
    REOPENED: {ASSIGNED, OPEN, IN_PROGRESS, PENDING_CUSTOMER, PENDING_INTERNAL, ESCALATED, RESOLVED},
}

# Statuses that count against an agent's capacity. New (unqueued), Pending Customer,
# On Hold, Resolved and Closed do not: the agent is not expected to act on them now.
ACTIVE_WORKLOAD = frozenset({OPEN, ASSIGNED, IN_PROGRESS, PENDING_INTERNAL, ESCALATED, REOPENED})

HOLDABLE = frozenset({OPEN, ASSIGNED, IN_PROGRESS, PENDING_CUSTOMER, PENDING_INTERNAL, ESCALATED, REOPENED})
RESUME_TARGETS = frozenset({OPEN, ASSIGNED, IN_PROGRESS, PENDING_CUSTOMER, PENDING_INTERNAL, ESCALATED, REOPENED})
STAFF_ACTORS = frozenset({AGENT, MANAGER})


class TransitionError(ValueError):
    pass


def allowed_actors(current, target):
    if target == CLOSED:
        return {MANAGER, SYSTEM}
    if current == CLOSED:
        return {MANAGER}
    if target == RESOLVED:
        return {AGENT, MANAGER, SYSTEM}
    if current == RESOLVED and target == REOPENED:
        return {CUSTOMER, AGENT, MANAGER, SYSTEM}
    if current == PENDING_CUSTOMER and target == IN_PROGRESS:
        return {SYSTEM, AGENT, MANAGER}
    if current == NEW:
        return {SYSTEM, AGENT, MANAGER}
    return {AGENT, MANAGER}


def check_transition(current, target, actor, has_resolution_summary=False):
    if target not in TRANSITIONS.get(current, ()):
        raise TransitionError(f"A ticket cannot move from {current} to {target}.")
    if actor not in allowed_actors(current, target):
        raise TransitionError(f"You are not allowed to move this ticket from {current} to {target}.")
    if target == RESOLVED and not has_resolution_summary:
        raise TransitionError("A resolution summary is required before a ticket can be resolved.")


def check_hold(current, actor):
    if current not in HOLDABLE:
        raise TransitionError(f"A ticket in status {current} cannot be placed on hold.")
    if actor not in STAFF_ACTORS:
        raise TransitionError("Only support staff can place a ticket on hold.")


def check_resume(from_status, target, actor):
    if actor not in STAFF_ACTORS:
        raise TransitionError("Only support staff can resume a ticket.")
    if target not in RESUME_TARGETS:
        raise TransitionError(f"A held ticket cannot resume to {target}.")


def sla_state(due, done_at, paused_since, now, total_seconds):
    """Return (state, seconds_left). Negative seconds_left means the deadline has passed."""
    reference = done_at or paused_since or now
    left = int((due - reference).total_seconds())
    if done_at:
        return ("met" if left >= 0 else "missed"), left
    if left < 0:
        return "breached", left
    if paused_since:
        return "paused", left
    return ("due_soon" if left <= total_seconds * 0.25 else "on_track"), left


def is_eligible(profile, category, active_count):
    """profile: dict with enabled, availability, max_active_tickets, skills (list of category names)."""
    if not profile.get("enabled"):
        return False
    if profile.get("availability") != "Available":
        return False
    skills = profile.get("skills") or []
    if skills and category not in skills:
        return False
    return active_count < int(profile.get("max_active_tickets") or 0)


def pick_next(eligible_sorted, last):
    """Round Robin: first eligible agent strictly after `last` in sorted order, wrapping around."""
    if not eligible_sorted:
        return None
    for user in eligible_sorted:
        if last is None or user > last:
            return user
    return eligible_sorted[0]


def hold_duration_seconds(placed_on, resumed_on):
    if not isinstance(placed_on, datetime) or not isinstance(resumed_on, datetime):
        raise ValueError("Both timestamps must be datetime values.")
    return max(0, int((resumed_on - placed_on).total_seconds()))
