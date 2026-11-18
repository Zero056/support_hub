import frappe
from frappe import _
from frappe.model.document import Document


class SupportHoldHistory(Document):
    def before_insert(self):
        if not self.flags.support_hub_service:
            frappe.throw(_("Holds must be placed through Support Hub actions."), frappe.PermissionError)

    def validate(self):
        if not self.is_new() and not self.flags.support_hub_service:
            frappe.throw(_("Hold history can only be changed through Support Hub actions."), frappe.PermissionError)

    def on_trash(self):
        frappe.throw(_("Hold history cannot be deleted."), frappe.PermissionError)
