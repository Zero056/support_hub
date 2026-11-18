import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from support_hub.support_hub import sla


class SupportHubSettings(Document):
    def validate(self):
        if (self.reopen_window_days or 0) < 0:
            frappe.throw(_("Reopen window cannot be negative."))
        if (self.max_message_length or 0) < 1:
            frappe.throw(_("Max message length must be at least 1."))

    def on_update(self):
        before = self.get_doc_before_save()
        if not before:
            return

        def targets(doc):
            return {p: tuple(flt(doc.get(f)) for f in sla.fieldnames(p)) for p in sla.PRIORITIES}

        moved = sla.retarget(targets(before), targets(self))
        if moved:
            frappe.msgprint(_("Updated the deadlines of {0} open tickets.").format(moved), alert=True)
