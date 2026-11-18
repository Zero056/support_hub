import frappe
from frappe import _
from frappe.model.document import Document


class SupportMessage(Document):
    def before_insert(self):
        if not self.flags.support_hub_service:
            frappe.throw(_("Messages must be posted through Support Hub actions."), frappe.PermissionError)

    def validate(self):
        if not self.is_new():
            frappe.throw(_("Messages cannot be edited."), frappe.PermissionError)

    def on_trash(self):
        frappe.throw(_("Messages cannot be deleted."), frappe.PermissionError)
