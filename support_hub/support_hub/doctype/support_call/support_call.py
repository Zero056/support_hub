import frappe
from frappe import _
from frappe.model.document import Document


class SupportCall(Document):
	def validate(self):
		# Link-based visibility: nobody can attach a call to a ticket they cannot open.
		if self.ticket and not self.flags.support_hub_service:
			from support_hub.support_hub.services import get_ticket

			get_ticket(self.ticket)
		if (self.duration or 0) < 0:
			frappe.throw(_("Duration cannot be negative."))
		if self.recording_url and not self.recording_url.startswith(("https://", "http://")):
			frappe.throw(_("The recording must be a web address."))

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Call records cannot be deleted."), frappe.PermissionError)
