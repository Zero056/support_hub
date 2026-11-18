import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


def role_blocked_message(user):
    return frappe._(
        "{0} cannot receive tickets: their Role Profile removes the Support Agent role. "
        "Add that role to the profile, or clear the profile on the user."
    ).format(user)


def on_user_update(user, method=None):
    """Roles are often fixed on the User after joining a team; finish setting that agent up."""
    teams = frappe.get_all(
        "Support Team Member", filters={"user": user.name, "parenttype": "Support Team"}, pluck="parent"
    )
    if (
        not teams or frappe.db.exists("Support Agent Profile", user.name)
        or user.user_type != "System User" or not user.enabled
        or "Support Agent" not in [r.role for r in user.roles]
    ):
        return
    frappe.get_doc({
        "doctype": "Support Agent Profile", "user": user.name, "availability": "Available",
        "max_active_tickets": frappe.db.get_single_value("Support Hub Settings", "default_agent_capacity") or 10,
    }).insert(ignore_permissions=True)


class SupportTeam(Document):
    def after_insert(self):
        if not frappe.db.exists("Support Assignment Cursor", self.name):
            cursor = frappe.get_doc({
                "doctype": "Support Assignment Cursor",
                "team": self.name,
                "updated_on": now_datetime(),
            })
            cursor.flags.support_hub_service = True
            cursor.insert(ignore_permissions=True)

    def on_update(self):
        """Being on a team is what makes someone an agent: add the role and profile if missing."""
        from support_hub.support_hub import services

        for member in self.members:
            self._make_agent(member.user)
        if self.is_active:
            services.assign_waiting(self.name)

    def _make_agent(self, user):
        info = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
        if user in ("Administrator", "Guest") or not info or not info.enabled or info.user_type != "System User":
            return
        if "Support Agent" not in frappe.get_roles(user):
            doc = frappe.get_doc("User", user)
            doc.flags.ignore_permissions = True
            doc.add_roles("Support Agent")
        if "Support Agent" not in frappe.get_roles(user):
            frappe.msgprint(role_blocked_message(user), indicator="orange")
            return
        if frappe.db.exists("Support Agent Profile", user):
            return
        capacity = frappe.db.get_single_value("Support Hub Settings", "default_agent_capacity")
        frappe.get_doc({
            "doctype": "Support Agent Profile", "user": user,
            "availability": "Available", "max_active_tickets": capacity or 10,
        }).insert(ignore_permissions=True)
