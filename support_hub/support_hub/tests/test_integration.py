"""Database-backed tests. Run on a test site only: bench --site <test-site> run-tests --app support_hub"""

import frappe
from frappe.tests.utils import FrappeTestCase

from support_hub.support_hub import domain as d
from support_hub.support_hub import services


def _make_user(email, roles):
    if not frappe.db.exists("User", email):
        frappe.get_doc({
            "doctype": "User", "email": email, "first_name": email.split("@")[0],
            "send_welcome_email": 0, "roles": [{"role": r} for r in roles],
        }).insert(ignore_permissions=True)
    return email


class SupportHubIntegrationTests(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        cls.manager = _make_user("sh-manager@example.com", ["Support Manager", "Desk User"])
        cls.agent_a = _make_user("sh-agent-a@example.com", ["Support Agent", "Desk User"])
        cls.agent_b = _make_user("sh-agent-b@example.com", ["Support Agent", "Desk User"])
        cls.customer = _make_user("sh-customer@example.com", ["Customer"])
        cls.other_customer = _make_user("sh-other@example.com", ["Customer"])
        cls.team = frappe.get_doc({
            "doctype": "Support Team", "team_name": "SH Test Team",
            "members": [{"user": cls.agent_a}, {"user": cls.agent_b}],
        }).insert(ignore_if_duplicate=True) if not frappe.db.exists("Support Team", "SH Test Team") else frappe.get_doc("Support Team", "SH Test Team")
        cls.category = "SH Test Category"
        if not frappe.db.exists("Support Category", cls.category):
            frappe.get_doc({"doctype": "Support Category", "category_name": cls.category,
                            "default_team": cls.team.name}).insert(ignore_permissions=True)
        for agent in (cls.agent_a, cls.agent_b):
            if not frappe.db.exists("Support Agent Profile", agent):
                frappe.get_doc({"doctype": "Support Agent Profile", "user": agent,
                                "availability": "Available", "max_active_tickets": 50}).insert(ignore_permissions=True)

    def _ticket(self, user=None):
        frappe.set_user(user or self.customer)
        return services.create_ticket("Test issue", "Something is broken", self.category)

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback()

    def test_customer_cannot_view_another_customers_ticket(self):
        ticket = self._ticket()
        frappe.set_user(self.other_customer)
        with self.assertRaises(frappe.DoesNotExistError):
            services.get_ticket(ticket.name)

    def test_customer_never_sees_internal_notes(self):
        ticket = self._ticket()
        frappe.set_user(self.agent_a)
        services.claim_ticket(ticket.name)
        services.add_internal_note(ticket.name, "secret internal detail")
        frappe.set_user(self.customer)
        from support_hub.support_hub import api
        payload = api.get_ticket(ticket.name)
        self.assertNotIn("secret internal detail", str(payload))

    def test_round_robin_rotates_between_agents(self):
        first = self._ticket()
        second = self._ticket()
        self.assertNotEqual(first.assigned_agent, second.assigned_agent)
        self.assertEqual({first.assigned_agent, second.assigned_agent}, {self.agent_a, self.agent_b})

    def test_desk_insert_of_ticket_is_blocked(self):
        frappe.set_user(self.manager)
        with self.assertRaises(frappe.PermissionError):
            frappe.get_doc({"doctype": "Support Ticket", "subject": "x", "description": "x",
                            "category": self.category, "raised_by": self.manager}).insert()

    def test_direct_status_change_is_blocked(self):
        ticket = self._ticket()
        ticket.reload()
        ticket.status = d.CLOSED
        with self.assertRaises(frappe.PermissionError):
            ticket.save()

    def test_audit_rows_cannot_be_edited_or_deleted(self):
        ticket = self._ticket()
        audit = frappe.get_all("Support Ticket Audit", filters={"ticket": ticket.name}, pluck="name")[0]
        doc = frappe.get_doc("Support Ticket Audit", audit)
        doc.reason = "tampered"
        with self.assertRaises(frappe.PermissionError):
            doc.save()
        with self.assertRaises(frappe.PermissionError):
            frappe.delete_doc("Support Ticket Audit", audit, force=1)

    def test_hold_and_resume_keeps_history(self):
        ticket = self._ticket()
        frappe.set_user(self.manager)
        assignee = frappe.db.get_value("Support Ticket", ticket.name, "assigned_agent")
        frappe.set_user(assignee)
        hold1 = services.place_hold(ticket.name, "Waiting for Customer")
        services.resume_hold(ticket.name)
        hold2 = services.place_hold(ticket.name, "Other")
        services.resume_hold(ticket.name)
        history = frappe.get_all("Support Hold History", filters={"ticket": ticket.name}, pluck="name")
        self.assertCountEqual(history, [hold1, hold2])
        self.assertEqual(frappe.db.get_value("Support Ticket", ticket.name, "assigned_agent"), assignee)

    def test_customer_reply_on_resolved_within_window_reopens(self):
        ticket = self._ticket()
        assignee = frappe.db.get_value("Support Ticket", ticket.name, "assigned_agent")
        frappe.set_user(assignee)
        services.set_status(ticket.name, d.IN_PROGRESS)
        services.set_status(ticket.name, d.RESOLVED, resolution_summary="Fixed")
        frappe.set_user(self.customer)
        services.post_reply(ticket.name, "It still fails")
        self.assertEqual(frappe.db.get_value("Support Ticket", ticket.name, "status"), d.REOPENED)
        self.assertEqual(frappe.db.get_value("Support Ticket", ticket.name, "resolution_summary"), "Fixed")
