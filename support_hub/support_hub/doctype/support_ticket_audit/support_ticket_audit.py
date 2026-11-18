import frappe
from frappe import _
from frappe.model.document import Document


class SupportTicketAudit(Document):
    def before_insert(self):
        if not self.flags.support_hub_audit:
            frappe.throw(_("Audit events can only be written by Support Hub."), frappe.PermissionError)

    def validate(self):
        if not self.is_new():
            frappe.throw(_("Audit events are immutable."), frappe.PermissionError)

    def on_trash(self):
        frappe.throw(_("Audit events cannot be deleted."), frappe.PermissionError)
