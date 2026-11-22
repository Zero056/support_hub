import frappe
from frappe import _
from frappe.utils import now_datetime

from support_hub.support_hub import domain as d


def _profiles(users):
    """Profile dicts for users that are enabled, have the Support Agent role and a profile row."""
    if not users:
        return {}
    profiles = frappe.get_all(
        "Support Agent Profile",
        filters={"user": ["in", users]},
        fields=["user", "availability", "max_active_tickets"],
    )
    enabled = set(frappe.get_all("User", filters={"name": ["in", users], "enabled": 1}, pluck="name"))
    agent_role = set(
        frappe.get_all(
            "Has Role",
            filters={"parenttype": "User", "parent": ["in", users], "role": "Support Agent"},
            pluck="parent",
        )
    )
    skills = {}
    for row in frappe.get_all(
        "Support Agent Skill",
        filters={"parenttype": "Support Agent Profile", "parent": ["in", users]},
        fields=["parent", "category"],
    ):
        skills.setdefault(row.parent, []).append(row.category)
    result = {}
    for p in profiles:
        if p.user not in enabled or p.user not in agent_role:
            continue
        result[p.user] = {
            "enabled": True,
            "availability": p.availability,
            "max_active_tickets": p.max_active_tickets,
            "skills": skills.get(p.user, []),
        }
    return result


def _active_counts(users):
    if not users:
        return {}
    rows = frappe.db.sql(
        """
        SELECT assigned_agent, COUNT(*)
        FROM `tabSupport Ticket`
        WHERE assigned_agent IN %(users)s AND status IN %(statuses)s
        GROUP BY assigned_agent
        """,
        {"users": tuple(users), "statuses": tuple(sorted(d.ACTIVE_WORKLOAD))},
    )
    return {user: count for user, count in rows}


def eligible_agents(team, category):
    members = frappe.get_all(
        "Support Team Member", filters={"parent": team, "parenttype": "Support Team"}, pluck="user"
    )
    profiles = _profiles(sorted(set(members)))
    counts = _active_counts(list(profiles))
    return sorted(
        user for user, profile in profiles.items()
        if d.is_eligible(profile, category, counts.get(user, 0))
    )


def is_agent_eligible(user, category):
    profiles = _profiles([user])
    if user not in profiles:
        return False
    counts = _active_counts([user])
    return d.is_eligible(profiles[user], category, counts.get(user, 0))


def why_not_eligible(user, category):
    """(is a working agent, plain reason). An override can skip a reason only for a working agent."""
    if not _profiles([user]):
        return False, _("they need an enabled account, the Support Agent role and an agent profile")
    profile = _profiles([user])[user]
    if profile["availability"] != "Available":
        return True, _("their availability is {0}").format(profile["availability"])
    if profile["skills"] and category not in profile["skills"]:
        return True, _("their skills do not include {0}").format(category)
    return True, _("they already have {0} open tickets, which is their limit").format(profile["max_active_tickets"])


def assign_next_agent(team, category):
    """Round Robin. The cursor row lock serialises assignments per team until the caller commits."""
    rows = frappe.db.sql(
        "SELECT last_agent FROM `tabSupport Assignment Cursor` WHERE name = %s FOR UPDATE",
        (team,),
    )
    if not rows:
        frappe.throw(_("Assignment cursor is missing for team {0}.").format(team))
    last = rows[0][0]
    chosen = d.pick_next(eligible_agents(team, category), last)
    if chosen:
        frappe.db.set_value(
            "Support Assignment Cursor", team,
            {"last_agent": chosen, "updated_on": now_datetime()},
            update_modified=False,
        )
    return chosen
