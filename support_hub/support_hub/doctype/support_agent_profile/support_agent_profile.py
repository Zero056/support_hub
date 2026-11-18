import frappe
from frappe import _
from frappe.model.document import Document


class SupportAgentProfile(Document):
    def validate(self):
        if not frappe.db.exists("User", self.user):
            frappe.throw(_("User {0} does not exist.").format(self.user))
        if "Support Agent" not in frappe.get_roles(self.user) and "Support Manager" not in frappe.get_roles(self.user):
            frappe.throw(_("{0} must have the Support Agent role before a profile can be created.").format(self.user))
        if (self.max_active_tickets or 0) < 1:
            frappe.throw(_("Max Active Tickets must be at least 1."))

    def on_update(self):
        if self.availability != "Available":
            return
        from support_hub.support_hub import services

        for team in frappe.get_all(
            "Support Team Member", filters={"user": self.user, "parenttype": "Support Team"}, pluck="parent"
        ):
            services.assign_waiting(team)
