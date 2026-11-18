import frappe
from frappe import _
from frappe.model.document import Document


class SupportCategory(Document):
    def validate(self):
        if self.parent_category == self.name:
            frappe.throw(_("A category cannot be its own parent."))
