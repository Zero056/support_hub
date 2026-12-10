import re

import frappe

from support_hub.brand import tab_icon
from frappe import _

from support_hub.support_hub import permissions as perm


def topics(manager):
	items = [
		{"icon": "🌅", "title": _("Start your day"), "intro": _("Be available and see what is waiting."), "steps": [
			_('Set "My availability" to Available. New tickets go only to available agents.'),
			_("The tiles show open, your own, unassigned, late and waiting tickets. Late ones are listed first."),
			_("The bell tells you when a ticket is given to you or the customer replies."),
		]},
		{"icon": "🎫", "title": _("Handle a ticket"), "intro": _("From taking it to solving it."), "steps": [
			_('Open the ticket. If nobody has it, press "Take this ticket".'),
			_('Reply to the customer. The status becomes "Pending Customer" by itself.'),
			_('Use "Internal note" for your team. The customer never sees it.'),
			_('Open "Change status". To resolve, write what fixed it.'),
			_('Use "Put on hold" when you wait for something else, or "Return to the queue" if you cannot work on it.'),
		], "tip": _('Tick "Stop the SLA clock" only when the delay should not count.')},
		{"icon": "📞", "title": _("Calls"), "intro": _("Every call is recorded on its ticket."), "steps": [
			_("Open the Calls panel on a ticket and press the call button."),
			_('Choose the direction and result, add minutes and notes, and press "Save call".'),
		], "tip": _("A completed call also closes the customer's call request.")},
		{"icon": "🔒", "title": _("Who can see a ticket"), "intro": _("Privacy rules."), "terms": [
			(_("Assigned ticket"), _("Only its agent and support managers can open it.")),
			(_("Moved to you"), _("You see the description, but not the earlier chat.")),
			(_("Unassigned"), _("Visible to the whole team.")),
		]},
	]
	if manager:
		who = _("Managers")
		items += [
			{"icon": "⚙️", "title": _("First-time setup"), "who": who, "intro": _('Open "Setup" on the support page.'), "steps": [
				_("Create a team and add its members. Adding someone makes them an agent."),
				_("Add categories, each with a team and a short description the customer sees."),
				_("Set the SLA targets in days, hours and minutes for each priority."),
				_("Create a customer portal connection. Copy the Tenant ID and secret at once; the secret is shown only once."),
				_('On the customer site open /portal/settings, enter the address, ID and secret, then press "Test connection".'),
			], "tip": _("A user with a Role Profile may not get the Support Agent role. Add that role to the profile.")},
			{"icon": "📊", "title": _("Run the team"), "who": who, "intro": _("Keep an overview and act early."), "terms": [
				(_("Reports"), _("What needs attention now, performance, and each agent's work.")),
				(_("Move a ticket"), _('Open it and use "Assign to someone else". A reason is required.')),
				(_("Close a ticket"), _("Only managers can close one.")),
				(_("Settings"), _("Brand, notifications, read receipts and reopening.")),
			]},
			{"icon": "🔌", "title": _("Phone system"), "who": who, "intro": _('A System Manager sets up "Support Call API".'), "terms": [
				(_("Call URL"), _("Used by the call button.")),
				(_("Webhook secret"), _("Lets your phone system record calls by itself.")),
				(_("Phone extension"), _("Set one in each agent's profile.")),
			]},
		]
	return items


def get_context(context):
	context.favicon = tab_icon()
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/support-agent/guide"
		raise frappe.Redirect
	if not perm.is_staff(frappe.session.user):
		frappe.throw(_("You are not allowed to open the support guide."), frappe.PermissionError)
	color = frappe.db.get_single_value("Support Hub Settings", "brand_color") or ""
	context.no_cache = 1
	context.title = _("How to use Support Hub")
	context.subtitle = _("Handle tickets, talk to customers and keep your promises.")
	context.brand_color = color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#4f46e5"
	context.back_url = "/support-agent"
	context.is_rtl = frappe.local.lang == "ar"
	context.topics = topics(perm.is_manager(frappe.session.user))
