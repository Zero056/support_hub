import frappe

from support_hub.support_hub import sla


def execute():
	"""Set default targets and give existing tickets deadlines counted from when they were created."""
	sla.seed_defaults()
	for name in frappe.get_all("Support Ticket", filters={"resolution_due": ["is", "not set"]}, pluck="name"):
		ticket = frappe.get_doc("Support Ticket", name)
		sla.start(ticket, at=ticket.creation)
		sla.sync(ticket)
		ticket.db_set({field: ticket.get(field) for field in sla.FIELDS}, update_modified=False)
