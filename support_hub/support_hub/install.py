import frappe

from support_hub.support_hub import notify, sla

HOLD_REASONS = [
    ("Waiting for Customer", 1, 1, 10),
    ("Waiting for Internal Department", 0, 0, 20),
    ("Waiting for Third-Party Provider", 1, 0, 30),
    ("Waiting for Developer Fix", 0, 0, 40),
    ("Waiting for Scheduled Maintenance", 1, 0, 50),
    ("Waiting for Approval", 0, 0, 60),
    ("Other", 0, 0, 90),
]


def after_install():
    create_roles()
    ensure_settings()
    seed_hold_reasons()
    sla.seed_defaults()
    notify.seed_defaults()
    frappe.db.commit()


def create_roles():
    for role in ("Support Agent", "Support Manager"):
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def ensure_settings():
    settings = frappe.get_single("Support Hub Settings")
    settings.save(ignore_permissions=True)


def seed_hold_reasons():
    for label, requires_resume, notify, order in HOLD_REASONS:
        if frappe.db.exists("Support Hold Reason", label):
            continue
        frappe.get_doc({
            "doctype": "Support Hold Reason",
            "reason_label": label,
            "requires_expected_resume": requires_resume,
            "default_notify_customer": notify,
            "is_active": 1,
            "sort_order": order,
        }).insert(ignore_permissions=True)
