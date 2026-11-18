import frappe
from frappe import _
from frappe.model.document import Document

PROTECTED_FIELDS = (
    "status", "assigned_agent", "team", "customer", "raised_by", "active_hold", "hold_from_status",
    "reopen_count", "first_response_on", "last_customer_reply_on", "last_agent_reply_on",
    "resolution_summary", "resolved_on", "closed_on", "related_doctype", "related_name", "tenant", "external_user", "last_agent", "history_from", "customer_name", "source_site",
    "sender_name", "sender_email", "sender_phone",
    "first_response_due", "resolution_due", "sla_paused_on",
)


class SupportTicket(Document):
    def before_insert(self):
        if not self.flags.support_hub_service:
            frappe.throw(_("Tickets must be created through Support Hub."), frappe.PermissionError)

    def validate(self):
        if self.is_new() or self.flags.support_hub_service:
            return
        before = self.get_doc_before_save()
        changed = [f for f in PROTECTED_FIELDS if (before.get(f) or None) != (self.get(f) or None)]
        if changed:
            frappe.throw(
                _("These fields are changed only through Support Hub actions: {0}").format(", ".join(changed)),
                frappe.PermissionError,
            )

    def on_trash(self):
        frappe.throw(_("Support tickets cannot be deleted. Close them instead."), frappe.PermissionError)
