/* Support Agent workspace. All reads/writes go through support_hub whitelisted APIs. */
(function () {
	"use strict";

	var state = { rows: [], selected: null };

	function byId(id) {
		return document.getElementById(id);
	}

	function setText(id, value) {
		var el = byId(id);
		if (el) el.textContent = value == null ? "" : String(value);
	}

	function show(id) {
		var el = byId(id);
		if (el) el.hidden = false;
	}

	function hide(id) {
		var el = byId(id);
		if (el) el.hidden = true;
	}

	function parseError(xhr) {
		var body = xhr && xhr.responseJSON;
		var message = body && body._error_message;
		if (!message && body && body._server_messages) {
			try {
				var messages = JSON.parse(body._server_messages);
				var first = JSON.parse(messages[0]);
				message = first.message || first;
			} catch (e) {
				message = null;
			}
		}
		return new Error(message || "Request failed");
	}

	function call(method, args, type) {
		return frappe
			.call({ method: method, type: type || "GET", args: args || {} })
			.then(
				function (response) {
					return response && response.message;
				},
				function (xhr) {
					throw parseError(xhr);
				}
			);
	}

	function alertError(err) {
		var box = byId("sa-alert");
		if (!box) return;
		box.textContent = err.message || "Something went wrong.";
		box.hidden = false;
		window.setTimeout(function () {
			box.hidden = true;
		}, 6000);
	}

	function formatDate(value) {
		if (!value) return "";
		var date = new Date(value);
		return isNaN(date.getTime()) ? value : date.toLocaleString();
	}

	function renderRows() {
		var tbody = byId("sa-rows");
		if (!tbody) return;

		var query = (byId("sa-search").value || "").trim().toLowerCase();
		var rows = state.rows.filter(function (row) {
			if (!query) return true;
			return [row.name, row.subject, row.customer, row.assigned_agent]
				.filter(Boolean)
				.some(function (value) {
					return String(value).toLowerCase().indexOf(query) !== -1;
				});
		});

		setText("sa-count", rows.length);
		tbody.textContent = "";

		if (!rows.length) {
			var empty = document.createElement("tr");
			var cell = document.createElement("td");
			cell.colSpan = 3;
			cell.className = "sa-empty";
			cell.textContent = "No tickets in this queue.";
			empty.appendChild(cell);
			tbody.appendChild(empty);
			return;
		}

		rows.forEach(function (row) {
			var tr = document.createElement("tr");
			tr.tabIndex = 0;
			tr.dataset.name = row.name;

			var ticket = document.createElement("td");
			var name = document.createElement("strong");
			name.textContent = row.name;
			var subject = document.createElement("span");
			subject.className = "sa-row-subject";
			subject.textContent = row.subject || "";
			ticket.appendChild(name);
			ticket.appendChild(subject);

			var status = document.createElement("td");
			var pill = document.createElement("span");
			pill.className = "sa-pill";
			pill.textContent = row.status || "";
			status.appendChild(pill);

			var priority = document.createElement("td");
			priority.textContent = row.priority || "";

			tr.appendChild(ticket);
			tr.appendChild(status);
			tr.appendChild(priority);

			tr.addEventListener("click", function () {
				openTicket(row.name);
			});
			tr.addEventListener("keydown", function (event) {
				if (event.key === "Enter" || event.key === " ") {
					event.preventDefault();
					openTicket(row.name);
				}
			});

			tbody.appendChild(tr);
		});
	}

	function loadQueue() {
		var status = byId("sa-status").value;
		var args = status ? { status: status } : {};

		return call("support_hub.support_hub.api.list_queue", args)
			.then(function (rows) {
				state.rows = rows || [];
				renderRows();
			})
			.catch(alertError);
	}

	function addMessage(message) {
		var wrapper = document.createElement("article");
		var type = message.message_type || "";
		wrapper.className = "sa-msg";
		if (type === "Internal Note") wrapper.className += " sa-msg--internal";
		if (type === "System Event") wrapper.className += " sa-msg--system";

		var meta = document.createElement("div");
		meta.className = "sa-msg-meta";
		meta.textContent = [message.author, formatDate(message.posted_on), type]
			.filter(Boolean)
			.join(" · ");

		var body = document.createElement("div");
		body.className = "sa-msg-body";
		body.textContent = message.content || "";

		wrapper.appendChild(meta);
		wrapper.appendChild(body);
		return wrapper;
	}

	function renderDetail(ticket) {
		hide("sa-detail-empty");
		show("sa-detail-body");

		setText("sa-ticket-name", ticket.name);
		setText("sa-ticket-subject", ticket.subject);
		setText("sa-ticket-status", ticket.status);
		setText("sa-ticket-customer", ticket.customer || "—");
		setText("sa-ticket-raised-by", ticket.raised_by || "—");
		setText("sa-ticket-agent", ticket.assigned_agent || "Unassigned");
		setText("sa-ticket-priority", ticket.priority || "—");
		setText("sa-ticket-description", ticket.description || "");

		var messages = byId("sa-messages");
		messages.textContent = "";
		(ticket.messages || []).forEach(function (message) {
			messages.appendChild(addMessage(message));
		});

		var claim = byId("sa-claim");
		var canClaim = !ticket.assigned_agent && ["Open", "Reopened"].indexOf(ticket.status) !== -1;
		claim.hidden = !canClaim;

		byId("sa-reply").value = "";
		byId("sa-note").value = "";
		byId("sa-reason").value = "";
		byId("sa-new-status").value = "";
	}

	function openTicket(name) {
		call("support_hub.support_hub.api.get_ticket", { name: name })
			.then(function (ticket) {
				state.selected = ticket;
				renderDetail(ticket);
			})
			.catch(alertError);
	}

	function refresh() {
		loadQueue();
		if (state.selected) openTicket(state.selected.name);
	}

	function bindActions() {
		byId("sa-status").addEventListener("change", loadQueue);
		byId("sa-search").addEventListener("input", renderRows);

		byId("sa-send-reply").addEventListener("click", function () {
			if (!state.selected) return;
			var body = byId("sa-reply").value.trim();
			if (!body) return;
			call("support_hub.support_hub.api.reply", { name: state.selected.name, body: body }, "POST")
				.then(refresh)
				.catch(alertError);
		});

		byId("sa-send-note").addEventListener("click", function () {
			if (!state.selected) return;
			var body = byId("sa-note").value.trim();
			if (!body) return;
			call("support_hub.support_hub.api.add_internal_note", { name: state.selected.name, body: body }, "POST")
				.then(refresh)
				.catch(alertError);
		});

		byId("sa-claim").addEventListener("click", function () {
			if (!state.selected) return;
			call("support_hub.support_hub.api.claim_ticket", { name: state.selected.name }, "POST")
				.then(refresh)
				.catch(alertError);
		});

		byId("sa-apply-status").addEventListener("click", function () {
			if (!state.selected) return;
			var status = byId("sa-new-status").value;
			if (!status) return;

			var reason = byId("sa-reason").value.trim();
			if (status === "Closed" && !reason) {
				alertError(new Error("A reason is required to close a ticket."));
				return;
			}

			var args = { name: state.selected.name, status: status };
			if (status === "Resolved") {
				args.resolution_summary = reason;
			} else if (reason) {
				args.reason = reason;
			}

			call("support_hub.support_hub.api.change_status", args, "POST")
				.then(refresh)
				.catch(alertError);
		});
	}

	function boot() {
		if (!byId("sa-status")) return;
		bindActions();
		loadQueue();
	}

	if (document.readyState === "loading") {
		document.addEventListener("DOMContentLoaded", boot);
	} else {
		boot();
	}
})();
