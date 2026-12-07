import unittest
from datetime import datetime, timedelta

from support_hub.support_hub import domain as d


class TransitionTests(unittest.TestCase):
    def test_legal_agent_transition(self):
        d.check_transition(d.IN_PROGRESS, d.PENDING_CUSTOMER, d.AGENT)

    def test_illegal_transition_rejected(self):
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.NEW, d.CLOSED, d.MANAGER)

    def test_customer_can_only_reopen_resolved(self):
        d.check_transition(d.RESOLVED, d.REOPENED, d.CUSTOMER)
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.IN_PROGRESS, d.PENDING_CUSTOMER, d.CUSTOMER)
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.RESOLVED, d.CLOSED, d.CUSTOMER)

    def test_only_manager_or_system_closes(self):
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.RESOLVED, d.CLOSED, d.AGENT)
        d.check_transition(d.RESOLVED, d.CLOSED, d.MANAGER)
        d.check_transition(d.RESOLVED, d.CLOSED, d.SYSTEM)

    def test_only_manager_reopens_closed(self):
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.CLOSED, d.REOPENED, d.AGENT)
        d.check_transition(d.CLOSED, d.REOPENED, d.MANAGER)

    def test_resolution_summary_required(self):
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.IN_PROGRESS, d.RESOLVED, d.AGENT, has_resolution_summary=False)
        d.check_transition(d.IN_PROGRESS, d.RESOLVED, d.AGENT, has_resolution_summary=True)

    def test_pending_customer_resumes_on_customer_reply_by_system(self):
        d.check_transition(d.PENDING_CUSTOMER, d.IN_PROGRESS, d.SYSTEM)
        with self.assertRaises(d.TransitionError):
            d.check_transition(d.PENDING_CUSTOMER, d.IN_PROGRESS, d.CUSTOMER)

    def test_distinct_waiting_states_are_separate_targets(self):
        self.assertNotEqual(d.PENDING_CUSTOMER, d.PENDING_INTERNAL)
        self.assertNotIn(d.PENDING_CUSTOMER, d.ACTIVE_WORKLOAD)
        self.assertIn(d.PENDING_INTERNAL, d.HOLDABLE)
        self.assertIn(d.PENDING_CUSTOMER, d.HOLDABLE)

    def test_hold_rules(self):
        d.check_hold(d.IN_PROGRESS, d.AGENT)
        with self.assertRaises(d.TransitionError):
            d.check_hold(d.CLOSED, d.MANAGER)
        with self.assertRaises(d.TransitionError):
            d.check_hold(d.ON_HOLD, d.AGENT)
        with self.assertRaises(d.TransitionError):
            d.check_hold(d.IN_PROGRESS, d.CUSTOMER)

    def test_resume_rules(self):
        d.check_resume(d.IN_PROGRESS, d.IN_PROGRESS, d.AGENT)
        with self.assertRaises(d.TransitionError):
            d.check_resume(d.IN_PROGRESS, d.RESOLVED, d.AGENT)
        with self.assertRaises(d.TransitionError):
            d.check_resume(d.IN_PROGRESS, d.IN_PROGRESS, d.CUSTOMER)


class EligibilityTests(unittest.TestCase):
    def profile(self, **kw):
        base = {"enabled": True, "availability": "Available", "max_active_tickets": 2, "skills": []}
        base.update(kw)
        return base

    def test_available_agent_under_capacity_is_eligible(self):
        self.assertTrue(d.is_eligible(self.profile(), "Billing", 1))

    def test_capacity_limit(self):
        self.assertFalse(d.is_eligible(self.profile(), "Billing", 2))

    def test_unavailable_states_excluded(self):
        for state in ("Away", "Offline"):
            self.assertFalse(d.is_eligible(self.profile(availability=state), "Billing", 0))

    def test_disabled_user_excluded(self):
        self.assertFalse(d.is_eligible(self.profile(enabled=False), "Billing", 0))

    def test_skill_restriction(self):
        p = self.profile(skills=["Invoice or Payment"])
        self.assertTrue(d.is_eligible(p, "Invoice or Payment", 0))
        self.assertFalse(d.is_eligible(p, "Feature Request", 0))

    def test_empty_skills_means_all_categories(self):
        self.assertTrue(d.is_eligible(self.profile(skills=[]), "Anything", 0))


class RoundRobinTests(unittest.TestCase):
    def test_empty_queue_returns_none(self):
        self.assertIsNone(d.pick_next([], "a@x.com"))

    def test_first_assignment_goes_to_first_agent(self):
        self.assertEqual(d.pick_next(["a", "b", "c"], None), "a")

    def test_rotates_in_order_and_wraps(self):
        agents = ["a", "b", "c"]
        last, sequence = None, []
        for _ in range(7):
            last = d.pick_next(agents, last)
            sequence.append(last)
        self.assertEqual(sequence, ["a", "b", "c", "a", "b", "c", "a"])

    def test_skips_agents_removed_from_pool(self):
        self.assertEqual(d.pick_next(["a", "c"], "b"), "c")

    def test_last_agent_no_longer_eligible_wraps(self):
        self.assertEqual(d.pick_next(["a", "b"], "z"), "a")

    def test_fairness_over_many_assignments(self):
        agents = ["a", "b", "c", "d"]
        counts = {a: 0 for a in agents}
        last = None
        for _ in range(400):
            last = d.pick_next(agents, last)
            counts[last] += 1
        self.assertEqual(set(counts.values()), {100})


class SlaStateTests(unittest.TestCase):
    now = datetime(2026, 12, 10, 12, 0, 0)

    def state(self, due_in, done_in=None, paused_in=None, total=8 * 3600):
        at = lambda s: None if s is None else self.now + timedelta(seconds=s)
        return d.sla_state(at(due_in), at(done_in), at(paused_in), self.now, total)

    def test_open_ticket(self):
        self.assertEqual(self.state(7 * 3600), ("on_track", 7 * 3600))
        self.assertEqual(self.state(3600), ("due_soon", 3600))
        self.assertEqual(self.state(-60), ("breached", -60))

    def test_finished_ticket(self):
        self.assertEqual(self.state(100, done_in=0)[0], "met")
        self.assertEqual(self.state(-100, done_in=0)[0], "missed")

    def test_paused_clock_does_not_run_out(self):
        self.assertEqual(self.state(-60, paused_in=-3600)[0], "paused")
        self.assertEqual(self.state(-7200, paused_in=-3600)[0], "breached")


class HoldDurationTests(unittest.TestCase):
    def test_duration(self):
        start = datetime(2026, 11, 3, 10, 0, 0)
        self.assertEqual(d.hold_duration_seconds(start, start + timedelta(hours=2, seconds=5)), 7205)

    def test_never_negative(self):
        start = datetime(2026, 11, 3, 10, 0, 0)
        self.assertEqual(d.hold_duration_seconds(start, start - timedelta(minutes=1)), 0)

    def test_rejects_non_datetimes(self):
        with self.assertRaises(ValueError):
            d.hold_duration_seconds("2026-01-01", datetime.now())


if __name__ == "__main__":
    unittest.main()
