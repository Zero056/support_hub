# Support Hub — Status, Verification and Operations

## Installed state

- Site: `zoma.local` (Frappe 15.121.1, ERPNext 15.124.3).
- Backup taken before install: `sites/zoma.local/private/backups/20261103_150028-zoma_local-*` (database gzip verified with `gunzip -t`; files tar listed).
- App installed with `bench --site zoma.local install-app support_hub`.
- Post-install: `support_hub.support_hub.install.after_install` run explicitly; roles, settings and 7 hold reasons created.
- A first install attempt failed on a controller class-name error. Its leftovers (Module Def "Support Hub", DocType "Support Linkable DocType" and its empty table) were removed. Only `tabSupport Search Source` and ERPNext's `Support` objects remain, untouched.

Changes made on the bench, outside the app folder:

- `sites/apps.txt`: appended `support_hub` (original saved at `/tmp/opencode/apps.txt.bak`).
- Python environment: `pip install -e apps/support_hub`.

## Tests

| Suite | How run | Result |
|---|---|---|
| Pure domain: transitions, actor rules, eligibility, Round Robin, hold duration | `cd apps/support_hub && python3 -m unittest support_hub.support_hub.tests.test_domain` | **25/25 passed** |
| End-to-end smoke on `zoma.local` (30 checks: ownership, desk-save blocking, customer visibility, Round Robin alternation, hold/resume with history, resolve/reopen, audit immutability, empty queue, reassignment) | Temporary script run inside a transaction, then `rollback()`. Rollback confirmed by row counts. | **30/30 passed** |
| Frappe integration tests (`tests/test_integration.py`) | `bench --site <test-site> run-tests --app support_hub` | **Written, not run.** Needs a site with `allow_tests`. `zoma.local` is not a test site and was not modified for tests. |

Not verified:

- **Concurrent assignment.** The cursor lock is in the code, but no concurrent test has run. A test needs two DB connections on a test site.
- **Permission query SQL** with a real agent team. The smoke test ran only the manager and customer paths through the API; agent query conditions are not exercised.
- **Browser-level interaction.** The HTML pages and APIs were smoke-tested over HTTP, but the JavaScript click flows (reply, status change, save) were not exercised in a real browser.

## Update 2026-12-10

- Source files missing after the earlier recovery were restored from opencode history.
- Added: `portal_api.py` (signed portal API), `setup_api.py`, `Support Tenant`, ticket fields `tenant` and `external_user`, and a single workspace at `/support-agent` (tickets, new ticket, setup).
- System Manager now counts as Support Manager.
- `zoma.local`: backup `20261210_101542-*`, then `reload_doc` of `support_tenant` and `support_ticket`.
- Verified: 25 rule tests; a rolled-back end-to-end run of portal and agent flows (22 checks); screens rendered in headless Chrome with a stubbed server.
- Not verified: a logged-in browser session, two separate servers over HTTPS, concurrent assignment, `test_integration.py`.

## Phase report

**Phase 0 (environment and architecture): done.** See `ARCHITECTURE.md`. Helpdesk is not installed and was not adopted.

**Phase 1 (core model and security): done for the core.** DocTypes, controllers with protected-field guards, append-only audit, permission hooks, customer identity mapping, lifecycle validation.

**Phase 2 (ticket operations): done for the core.** Create, public reply, internal note, Round Robin, claim and release, reassign with reason and override, Hold and Resume with Hold History, audit. Rate limits on create and reply.

**Phase 3 (interfaces): partial.** Agent workspace at `/support-agent`, agent settings at `/support-agent/settings`, and an app-launcher tile. The customer portal app provides `/portal` and `/portal/settings`. The signed portal API covers requests; chat, documents, notifications and profile are not implemented.

## UI (development verification)

| Surface | Route | Access |
|---|---|---|
| Agent workspace | `/support-agent` | Support Agent, Support Manager, System Manager |
| Agent settings | `/support-agent/settings` | Support Manager, System Manager |
| Customer portal | `/portal` | Logged-in portal users |
| Customer portal settings | `/portal/settings` | `Customer Portal Admin`, System Manager |

- The support icon is **off by default** (`Customer Portal Settings.widget_enabled = 0`). It is only rendered when the customer administrator enables it in `/portal/settings`.
- `Support Hub Settings.enable_support` is the agent-side master switch. Turning it off closes the workspace and shows a disabled state.
- `customer_portal` was installed on `zoma.local` **for development verification only**. Production deployment should keep it on the customer's server, not on the vendor's Support Hub site. The portal still has no `support_hub` import or install dependency.
- Static checks: JSON validation, `compileall`, `node --check` on all four page scripts, and `customer_portal.tests.test_signing` (**6/6 passed**).
- Page smoke tests used a temporary Support Manager user, then deleted it. Verified: both pages returned 200; the app tile resolved to `/support-agent`; widget hidden with `widget_enabled=0`; widget rendered after enabling; partial remote connection rejected with a validation error; Guest received 403 from the settings API.

**Phases 4–5 (SLA, escalation, automatic closure, notifications, reports, duplicates, knowledge base, satisfaction): not started.**

**Phase 6 (testing and deployment): partial.** See the Tests table above.

## Files

- `support_hub/hooks.py`: permission hooks, `after_install`.
- `support_hub/support_hub/domain.py`: pure rules (no Frappe imports).
- `support_hub/support_hub/services.py`: all ticket actions.
- `support_hub/support_hub/assignment.py`: eligibility, Round Robin with cursor lock.
- `support_hub/support_hub/audit.py`: the only audit writer.
- `support_hub/support_hub/permissions.py`: role and ownership checks, query conditions.
- `support_hub/support_hub/api.py`: whitelisted endpoints (mutations POST-only).
- `support_hub/support_hub/agent_settings.py`: manager-only settings API.
- `support_hub/www/support-agent/`: agent workspace and settings pages.
- `support_hub/public/`: agent CSS, JS and app-launcher logo.
- `support_hub/support_hub/install.py`: roles, settings, hold reasons.
- `support_hub/support_hub/doctype/*`: 13 DocTypes.
- `support_hub/support_hub/tests/`: unit and integration tests.

## API (whitelisted)

| Method | Endpoint | Who |
|---|---|---|
| POST | `create_ticket(subject, description, category, priority, related_doctype, related_name)` | Logged-in user with customer link, or staff. Rate limited 10/h. |
| GET | `get_ticket(name)` | Owner, or staff who can see it. Customers receive public messages only. |
| GET | `list_my_tickets()` | Own tickets |
| GET | `list_queue(status)` | Staff, scoped by permission query |
| POST | `reply(name, body, set_status)` | Owner, assigned agent, manager. Rate limited 60/h. |
| POST | `add_internal_note(name, body)` | Staff who can view |
| POST | `change_status(name, status, resolution_summary, reason)` | Per the permission matrix |
| POST | `place_on_hold(...)` / `resume_hold(...)` | Assigned agent or manager |
| POST | `claim_ticket` / `release_ticket` / `reassign_ticket` | Per matrix |
| GET | `get_audit(name)` | Manager |
| GET | `active_holds()` | Manager. Includes elapsed seconds and overdue flag. |

## Operations

Redeploy after code changes:

```bash
cd /home/hazem/frappe/my-bench
bench --site zoma.local migrate        # only after a verified backup
bench --site zoma.local clear-cache
```

Rollback path: restore the backup listed above with `bench --site zoma.local restore <db.sql.gz>` (confirm the exact file and flags with the team first). Restoring also removes any real data written after the backup.

Known limitations:

- Notifications are not sent. `notify_customer` is stored but nothing acts on it.
- Working hours are not enforced; availability is manual.
- Reassignment does not take the cursor lock.
- Routing is category → team only. No priority-based routing rules.
- Attachments are not implemented.
- Customer reopen window is read from Support Hub Settings; there is no automatic closure.

## Decisions needed before production

1. Confirm `zoma.local` is the intended environment for this app, and whether a dedicated staging site should be created first (requires MariaDB root access).
2. Whether "Waiting for Customer" should require an expected resume date (currently it does).
3. Which ERPNext DocTypes to allowlist in Support Hub Settings (currently none).
4. Whether to continue with phases 3–5 (portal and SLA) next.
