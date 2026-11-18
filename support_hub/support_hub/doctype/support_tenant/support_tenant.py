import re

import frappe
from frappe import _
from frappe.model.document import Document

TENANT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")


class SupportTenant(Document):
	def validate(self):
		if not TENANT_RE.match(self.tenant_id or ""):
			frappe.throw(_("Tenant ID must be 3-41 lowercase letters, digits or hyphens."))
		if not self.portal_user:
			self.portal_user = self._create_portal_user()
		from support_hub.support_hub.permissions import is_staff

		if is_staff(self.portal_user):
			frappe.throw(_("The portal service user must not hold a support or System Manager role."))
		if len(self.get_password("shared_secret", raise_exception=False) or "") < 32:
			frappe.throw(_("Shared secret must be at least 32 characters."))

	def _create_portal_user(self):
		email = f"portal-{self.tenant_id}@tenant.example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({
				"doctype": "User",
				"email": email,
				"first_name": f"Portal {self.tenant_id}",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}).insert(ignore_permissions=True)
		return email
