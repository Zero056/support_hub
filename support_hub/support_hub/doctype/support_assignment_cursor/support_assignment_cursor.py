import frappe
from frappe import _
from frappe.model.document import Document


class SupportAssignmentCursor(Document):
    def validate(self):
        if not self.flags.support_hub_service and not self.is_new():
            frappe.throw(_("The assignment cursor is managed by Support Hub."), frappe.PermissionError)

    def on_trash(self):
        frappe.throw(_("The assignment cursor cannot be deleted."), frappe.PermissionError)
