import json

import frappe
from frappe.utils import now_datetime


def _text(value):
    if value is None:
        return None
    return str(value)


def record(ticket, event_type, actor, previous_value=None, new_value=None, reason=None, is_override=False, details=None):
    """Append one immutable audit event. The only supported way to write Support Ticket Audit rows."""
    doc = frappe.get_doc({
        "doctype": "Support Ticket Audit",
        "ticket": ticket,
        "event_type": event_type,
        "event_on": now_datetime(),
        "actor": actor,
        "previous_value": _text(previous_value),
        "new_value": _text(new_value),
        "reason": _text(reason),
        "is_override": 1 if is_override else 0,
        "details": json.dumps(details, default=str, sort_keys=True) if details else None,
    })
    doc.flags.support_hub_audit = True
    doc.insert(ignore_permissions=True)
    return doc.name
