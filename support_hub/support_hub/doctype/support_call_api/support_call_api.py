import json

import frappe
from frappe import _
from frappe.model.document import Document

from support_hub.support_hub.call_api import fill, safe_url


class SupportCallAPI(Document):
	def validate(self):
		if self.call_url and not safe_url(self.call_url):
			frappe.throw(_("The call URL must use HTTPS (plain HTTP is allowed only for this machine)."))
		if self.enabled and not (self.call_url or self.get_password("webhook_secret", raise_exception=False)):
			frappe.throw(_("Set a call URL or a webhook secret before enabling."))
		secret = self.get_password("webhook_secret", raise_exception=False)
		if secret and len(secret) < 24:
			frappe.throw(_("The webhook secret must be at least 24 characters."))
		if self.body_template:
			try:
				json.loads(fill(self.body_template, {"phone": "1", "extension": "1", "call_id": "1"}))
			except ValueError:
				frappe.throw(_("The JSON body is not valid JSON."))
