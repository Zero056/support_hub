# Support Hub — Architecture Decision and Design

## 1. Environment (verified 2026-11-03)

| Item | Finding |
|---|---|
| Frappe | 15.121.1 (`version-15`) |
| ERPNext | 15.87.2 (`version-15`) |
| Frappe Helpdesk | Not installed on any site; not in `apps/`. Upstream README lists `main` for version-15. |
| Existing `tst` app | Heavily customises ERPNext `Issue` (vehicle maintenance, Arabic web form). Not a general helpdesk. |
| `zoma.local` | Had ERPNext's `Support Settings` DocType and `Support` module. Our DocType is therefore named `Support Hub Settings`. |
| Customer identity | `Contact.user` → Dynamic Link (`link_doctype = Customer`) → `Customer`. |

## 2. Option A (Customise Helpdesk) vs Option B (Independent app)

| Criterion | A: Helpdesk | B: `support_hub` (chosen) |
|---|---|---|
| Reuse of tickets, portal, SLA, teams | Yes, if installed | Built here: tickets, teams, portal API (portal UI pending) |
| Hold history with per-hold rows | Needs extension | Native here |
| Round Robin with cursor lock | Helpdesk assignment rules are rule-based, not a locked cursor | Native here |
| Append-only audit | Needs extension | Native here |
| Upgrade risk | Depends on Helpdesk release train; not installed on this bench | Tied to Frappe v15 APIs only |
| Coexistence with `tst` Issue flow | Would sit beside it | Separate DocTypes, no changes to `Issue` |
| Effort | Install + extensions for 4 gaps | ~13 DocTypes + services; built and tested here |

**Recommendation:** Option B. Helpdesk is not installed and the gaps (hold history, locked Round Robin, append-only audit, manager override) are core requirements. Revisit if the business later wants Helpdesk's agent UI; the data model here is independent enough to coexist.

## 3. Data model (implemented)

| DocType | Purpose | Key constraints |
|---|---|---|
| Support Hub Settings (single) | Reopen window, capacity default, message length, allowlist of linkable ERPNext DocTypes | |
| Support Linkable DocType (child) | Allowlist entries | |
| Support Category | Classification; `default_team` routes tickets | |
| Support Hold Reason | Configurable hold reasons; flags for required resume date and default customer notification | Seeded with 7 reasons |
| Support Team / Support Team Member | Team and membership | Creating a team creates its assignment cursor |
| Support Agent Profile | Availability (`Available`/`Away`/`Offline`, default `Offline`), `max_active_tickets`, skills | One per user; user must hold Support Agent role |
| Support Agent Skill (child) | Eligible categories; empty = all | |
| Support Assignment Cursor | One row per team; `last_agent` | Row is locked `FOR UPDATE` during assignment |
| Support Ticket | Core record | Naming `SUP-.YYYY.-.#####`; delete blocked; protected fields only changed through services |
| Support Message | Conversation: Customer Reply, Agent Reply, Internal Note, System Event | Insert only through services; no edit or delete |
| Support Hold History | One row per hold; resume fills in actor, time, duration | Rows are never deleted |
| Support Ticket Audit | Append-only event log | Insert only via `audit.record`; no edit or delete |

## 4. Lifecycle

States: New, Open, Assigned, In Progress, Pending Customer, On Hold, Pending Internal Team, Escalated, Resolved, Closed, Reopened.

Transitions and actor rules live in `support_hub/support_hub/domain.py` (pure Python, unit tested). Summary:

- **Pending Customer**: waiting on the customer. Not counted as workload. Customer reply returns it to In Progress.
- **On Hold**: work suspended with a Hold History row. Assignee preserved. Resume restores the status before the hold, or a chosen target.
- **Pending Internal Team** and **Escalated**: counted as workload; different owners (internal team vs. higher-level attention).
- **Resolved**: requires a resolution summary. Customer reply within the reopen window moves it to Reopened.
- **Closed**: manager or system only. Reopening a Closed ticket is manager-only.

Active workload (counts against capacity): Open, Assigned, In Progress, Pending Internal Team, Escalated, Reopened.

## 5. Permission matrix

| Action | Customer (own ticket) | Agent (assigned) | Agent (team, unassigned) | Manager |
|---|---|---|---|---|
| Create ticket | ✔ (needs customer link) | ✔ via API | ✔ | ✔ |
| View ticket | ✔ | ✔ | ✔ (read, cannot change) | ✔ |
| View internal notes | ✘ | ✔ | ✔ | ✔ |
| Public reply | ✔ | ✔ | Claim first | ✔ |
| Internal note | ✘ | ✔ | ✔ | ✔ |
| Change status | Reopen Resolved (window) only | ✔ (non-Close) | Claim first | ✔ incl. Close and reopen Closed |
| Place / resume hold | ✘ | ✔ | Claim first | ✔ |
| Claim / release | ✘ | Release own | Claim (if eligible) | ✔ |
| Reassign | ✘ | ✘ | ✘ | ✔ (reason required; override recorded) |
| Read audit | ✘ | ✘ | ✘ | ✔ |
| Delete ticket, message, hold, audit | ✘ | ✘ | ✘ | ✘ (blocked in controllers) |

Enforcement is server-side: `permissions.py` (query conditions and `has_permission` hooks), `services.py` (every action), and controllers (protected fields). Missing and forbidden tickets return the same "not found" error.

## 6. Round Robin

1. Ticket is created in the team given by its category's `default_team`.
2. `assign_next_agent` runs `SELECT last_agent FROM tabSupport Assignment Cursor WHERE name = team FOR UPDATE`. The lock is held until the request commits.
3. Eligible agents are computed in sorted order: team member, enabled user, Support Agent role, profile `Available`, skill matches (or none set), active count below capacity.
4. `pick_next` returns the first eligible agent strictly after `last_agent`, wrapping around.
5. Assignment and cursor update are in the same transaction. No eligible agent → ticket goes to the unassigned queue (status Open) and an audit event is written.

Limitation: capacity counts are read inside the lock but manual reassignment does not take the cursor lock, so a manual reassign can briefly exceed capacity. Working-hours restrictions are not implemented.

## 7. Hold and resume

- Place: reason required; expected resume date required for reasons flagged so, and must be in the future; one active hold per ticket; status must be holdable.
- Resume: actor is staff; target must be a resume state; computes `duration_seconds`; marks the hold inactive; writes a Hold Resumed audit event.
- Overdue detection: `active_holds()` returns elapsed time and an `overdue` flag. Automatic reminders are not implemented.

## 8. Audit trail

Events: Created, Queued, Assigned, Reassigned, Claimed, Released, Status Changed, Reopened, Public Reply, Internal Note, Hold Placed, Hold Resumed, Admin Override.

Each event stores ticket, actor, timestamp, previous and new value, reason, override flag, and JSON details. Message content is not copied into the audit; the event references the message by name. Edits and deletes are rejected by the controller. Direct SQL is not blocked; database-level protection (role grants) is a deployment task.

## 9. Not yet implemented (see STATUS.md)

SLA policies and business hours, escalation rules, automatic closure, notifications (in-app and email), manager dashboards, customer portal UI and floating icon, attachments, duplicate detection, knowledge base, customer satisfaction, and routing rules beyond category → team.
