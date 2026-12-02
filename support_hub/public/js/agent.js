/* Support Hub workspace. All reads and writes go through whitelisted APIs; the server re-checks every one.
 * All data is written with textContent, never as HTML. */
(function () {
	"use strict";

	var config = window.sa_config || {};
	var API = "support_hub.support_hub.api.";
	var SETUP = "support_hub.support_hub.setup_api.";
	var PRIORITIES = ["Low", "Medium", "High", "Urgent"];
	var AVAILABILITY = ["Available", "Away", "Offline"];
	var filters = { view: "open", search: "" };
	var seq = 0;
	var secretShown = null;

	/* ---------- transport and DOM ---------- */

	function serverError(xhr) {
		var body = xhr && xhr.responseJSON;
		var message = body && body._error_message;
		if (!message && body && body._server_messages) {
			try {
				message = JSON.parse(JSON.parse(body._server_messages)[0]).message;
			} catch (e) {
				message = null;
			}
		}
		// Server messages may carry markup; show them as plain text.
		return new Error(String(message || "Request failed").replace(/<[^>]*>/g, ""));
	}

	function call(method, args, type) {
		var data = {};
		Object.keys(args || {}).forEach(function (k) { data[k] = args[k]; });
		return new Promise(function (resolve, reject) {
			frappe.call({ method: method, type: type || "GET", args: data }).then(
				function (r) { resolve(r && r.message); },
				function (xhr) { reject(serverError(xhr)); }
			);
		});
	}

	function byId(id) {
		return document.getElementById(id);
	}

	function el(tag, attrs, children) {
		var node = document.createElement(tag);
		Object.keys(attrs || {}).forEach(function (key) {
			var value = attrs[key];
			if (value == null || value === false) return;
			if (key === "text") node.textContent = String(value);
			else if (key === "class") node.className = value;
			else if (key.indexOf("on") === 0) node.addEventListener(key.slice(2), value);
			else node.setAttribute(key, value === true ? "" : value);
		});
		(children || []).forEach(function (child) { if (child) node.appendChild(child); });
		return node;
	}

	function flash(id, message) {
		var box = byId(id);
		box.textContent = message || "";
		box.hidden = !message;
		if (message) box.scrollIntoView({ block: "nearest" });
	}

	function fail(err) {
		flash("sa-alert", err.message);
	}

	function formatDate(value) {
		if (!value) return "";
		var date = new Date(String(value).replace(" ", "T"));
		return isNaN(date.getTime()) ? String(value) : date.toLocaleString();
	}

	var SLA_TEXT = { on_track: "on track", due_soon: "due soon", breached: "LATE", paused: "paused", met: "met", missed: "missed" };

	function duration(seconds) {
		var s = Math.abs(seconds);
		if (s >= 86400) return Math.floor(s / 86400) + "d " + Math.floor((s % 86400) / 3600) + "h";
		if (s >= 3600) return Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m";
		return Math.max(1, Math.floor(s / 60)) + "m";
	}

	function slaBadges(sla) {
		var items = [["first_response", "Response"], ["resolution", "Resolution"]].filter(function (k) { return sla && sla[k[0]]; });
		return el("span", { class: "sa-slas" }, items.map(function (k) {
			var info = sla[k[0]];
			var time = "";
			if (info.state === "on_track" || info.state === "due_soon" || info.state === "paused") time = " · " + duration(info.seconds_left) + " left";
			else if (info.state === "breached") time = " by " + duration(info.seconds_left);
			return el("span", { class: "sa-sla sa-sla--" + info.state, text: k[1] + ": " + SLA_TEXT[info.state] + time });
		}));
	}

	/* Lower comes first: late, then due soon, then the nearest deadline; stopped or finished last. */
	function urgency(row) {
		var rank = { breached: 0, due_soon: 1, on_track: 2, paused: 3, missed: 4, met: 4 };
		var best = [5, 0];
		Object.keys(row.sla || {}).forEach(function (key) {
			var info = row.sla[key];
			var score = [rank[info.state], info.seconds_left];
			if (score[0] < best[0] || (score[0] === best[0] && score[1] < best[1])) best = score;
		});
		return best;
	}

	function field(label, name, type, value, options) {
		var input;
		if (type === "textarea") input = el("textarea", { name: name, rows: 3 });
		else if (type === "select" || type === "multiple") {
			input = el("select", { name: name, multiple: type === "multiple" }, (options || []).map(function (o) {
				return el("option", { value: o, text: o });
			}));
		} else input = el("input", { name: name, type: type || "text" });
		if (type === "checkbox") {
			input.checked = !!value;
			return el("label", { class: "sa-switch" }, [input, el("span", { text: label })]);
		}
		if (type === "multiple") {
			Array.prototype.forEach.call(input.options, function (o) { o.selected = (value || []).indexOf(o.value) !== -1; });
		} else if (value != null) input.value = value;
		return el("label", { class: "sa-field" }, [el("span", { text: label }), input]);
	}

	function required(node) {
		node.querySelector("input, select, textarea").required = true;
		return node;
	}

	function values(form) {
		var data = {};
		Array.prototype.forEach.call(form.elements, function (input) {
			if (!input.name) return;
			if (input.type === "checkbox") data[input.name] = input.checked ? 1 : 0;
			else if (input.multiple) {
				data[input.name] = JSON.stringify(Array.prototype.filter.call(input.options, function (o) { return o.selected; }).map(function (o) { return o.value; }));
			} else data[input.name] = input.value.trim();
		});
		return data;
	}

	/* Disable the button while writing so nothing is sent twice. */
	function run(button, promise, done) {
		flash("sa-alert", "");
		flash("sa-notice", "");
		button.disabled = true;
		promise.then(
			function (data) { button.disabled = false; (done || render)(data); },
			function (err) { button.disabled = false; fail(err); }
		);
	}

	function form(fields, label, onSubmit) {
		var button = el("button", { type: "submit", class: "sa-btn sa-btn--primary", text: label });
		var node = el("form", { class: "sa-form" }, fields.concat([el("div", {}, [button])]));
		node.addEventListener("submit", function (event) {
			event.preventDefault();
			onSubmit(values(node), button);
		});
		return node;
	}

	function post(method, fields, label, extra, done) {
		return form(fields, label, function (input, button) {
			Object.keys(extra || {}).forEach(function (k) { input[k] = extra[k]; });
			run(button, call(method, input, "POST"), done);
		});
	}

	function section(title, children, open) {
		return el("details", { class: "sa-card", open: !!open }, [el("summary", { text: title })].concat(children));
	}

	/* ---------- tickets ---------- */

	function finished(row) {
		return row.status === "Resolved" || row.status === "Closed";
	}

	var VIEWS = [
		["open", "Open", function (r) { return !finished(r); }],
		["mine", "My tickets", function (r) { return !finished(r) && r.assigned_agent === config.user; }],
		["unassigned", "Unassigned", function (r) { return !finished(r) && !r.assigned_agent; }],
		["late", "Late or due soon", function (r) { return !finished(r) && urgency(r)[0] <= 1; }],
		["waiting", "Waiting for customer", function (r) { return r.status === "Pending Customer"; }],
		["done", "Solved", finished],
		["all", "All", function () { return true; }]
	];

	function tone(status) {
		if (status === "Resolved" || status === "Closed") return "green";
		if (status === "Pending Customer" || status === "On Hold") return "amber";
		if (status === "Escalated") return "red";
		return "blue";
	}

	function chip(text, color) {
		return el("span", { class: "sa-chip sa-chip--" + color, text: text });
	}

	function ticketsView(selected) {
		if (selected) {
			call(API + "mark_notifications_read", { ticket: selected }, "POST").then(loadNotifications, function () {});
			return Promise.all([call(API + "get_ticket", { name: selected }), call(API + "form_options")]).then(function (r) {
				// Only a visible screen counts as seen. A failure here must not hide the ticket.
				if (!document.hidden) call(API + "mark_seen", { name: selected }, "POST").catch(function () {});
				return detail(r[0], r[1]);
			});
		}
		return call(API + "list_queue", { limit: 200 }).then(function (rows) {
			rows = rows || [];
			rows.sort(function (a, b) {
				var x = urgency(a);
				var y = urgency(b);
				return x[0] - y[0] || x[1] - y[1];
			});
			var list = el("ul", { class: "sa-list" });
			var tiles = el("div", { class: "sa-tiles" });
			var search = el("input", { type: "search", class: "sa-search", value: filters.search, placeholder: "Search by number, subject, customer or agent", "aria-label": "Search tickets" });

			function paint() {
				var test = (VIEWS.filter(function (v) { return v[0] === filters.view; })[0] || VIEWS[0])[2];
				var query = filters.search.trim().toLowerCase();
				tiles.textContent = "";
				VIEWS.forEach(function (view) {
					var count = rows.filter(view[2]).length;
					tiles.appendChild(el("button", {
						type: "button", "aria-pressed": filters.view === view[0] ? "true" : "false",
						class: "sa-tile" + (view[0] === "late" && count ? " sa-tile--alert" : ""),
						onclick: function () { filters.view = view[0]; paint(); }
					}, [el("strong", { text: count }), el("span", { text: view[1] })]));
				});
				list.textContent = "";
				var shown = rows.filter(function (row) {
					return test(row) && (!query || [row.name, row.subject, row.assigned_agent, row.customer_name, row.category].join(" ").toLowerCase().indexOf(query) !== -1);
				});
				if (!shown.length) list.appendChild(el("li", { class: "sa-empty", text: "No tickets here." }));
				shown.forEach(function (row) {
					list.appendChild(el("li", {}, [
						el("a", { class: "sa-item sa-item--" + String(row.priority).toLowerCase(), href: "#/tickets/" + encodeURIComponent(row.name) }, [
							el("strong", { text: row.subject }),
							el("span", { class: "sa-muted", text: [row.name, row.category, row.customer_name, row.priority, row.assigned_agent || "Unassigned"].filter(Boolean).join(" · ") }),
							slaBadges(row.sla),
							chip(row.status, tone(row.status))
						])
					]));
				});
			}

			search.addEventListener("input", function () { filters.search = search.value; paint(); });
			paint();
			every(list, 10000, function () {
				return call(API + "list_queue", { limit: 200 }).then(function (fresh) {
					rows = (fresh || []).sort(function (a, b) {
						var x = urgency(a);
						var y = urgency(b);
						return x[0] - y[0] || x[1] - y[1];
					});
					paint();
				});
			});
			return el("section", { class: "sa-panel", "aria-label": "Ticket queue" }, [tiles, search, list]);
		});
	}

	function facts(pairs) {
		var items = [];
		pairs.forEach(function (pair) {
			if (!pair[1]) return;
			items.push(el("dt", { text: pair[0] }));
			items.push(el("dd", {}, [pair[2] ? el("a", { href: pair[2] + pair[1], text: pair[1] }) : el("span", { text: pair[1] })]));
		});
		return el("dl", { class: "sa-facts" }, items);
	}

	/* Conversation on the left; the ticket's details and actions on the right. */
	function detail(ticket, options) {
		var allowed = ticket.allowed || {};
		var name = { name: ticket.name };
		var main = [
			el("div", { class: "sa-box" }, [
				el("div", { class: "sa-head" }, [el("h2", { text: ticket.subject }), chip(ticket.status, tone(ticket.status))]),
				el("p", { class: "sa-muted", text: [ticket.name, ticket.category, ticket.priority + " priority"].join(" · ") }),
				slaBadges(ticket.sla),
				ticket.resolution_summary ? el("p", { class: "sa-msg-body", text: "Resolution: " + ticket.resolution_summary }) : null
			])
		];
		main.push(chatView(ticket, !!(allowed.work && ticket.status !== "Closed")));
		if (!allowed.work && !allowed.claim) {
			main.push(el("p", { class: "sa-muted", text: "Only the assigned agent or a manager can reply. You can still add an internal note." }));
		}

		var side = [];
		if (allowed.claim) {
			side.push(el("button", { type: "button", class: "sa-btn sa-btn--primary", text: "Take this ticket", onclick: function (e) { run(e.target, call(API + "claim_ticket", name, "POST")); } }));
		}
		side.push(el("div", { class: "sa-box" }, [el("h3", { text: "Details" }), facts([
			["Agent", ticket.assigned_agent || "Unassigned"],
			["Customer", ticket.customer],
			["Customer name", ticket.customer_name],
			["Sender", ticket.sender_name],
			["Email", ticket.sender_email, "mailto:"],
			["Phone", ticket.sender_phone, "tel:"],
			["Site", ticket.source_site],
			["From", ticket.external_user || ticket.raised_by]
		])]));
		if ((allowed.statuses || []).length) {
			side.push(section("Change status", [form([
				field("New status", "status", "select", null, allowed.statuses),
				field("Reason, or what fixed it (needed to resolve or close)", "text", "textarea")
			], "Change status", function (input, button) {
				var args = { name: ticket.name, status: input.status };
				args[input.status === "Resolved" ? "resolution_summary" : "reason"] = input.text;
				run(button, call(API + "change_status", args, "POST"));
			})]));
		}
		if (allowed.reassign && (allowed.team_members || []).length) {
			side.push(section("Assign to someone else", [post(API + "reassign_ticket", [
				field("Agent", "agent", "select", ticket.assigned_agent, allowed.team_members),
				required(field("Reason", "reason", "text")),
				field("Assign even if they are away or full", "override", "checkbox")
			], "Assign", name)]));
		}
		if (allowed.hold) {
			var reasons = (options.hold_reasons || []).map(function (h) { return h.name; });
			side.push(section("Put on hold", [post(API + "place_on_hold", [
				field("Why", "hold_reason", "select", null, reasons),
				field("Expected back (needed for some reasons)", "expected_resume_on", "datetime-local"),
				field("Internal note", "internal_note", "textarea"),
				field("Stop the SLA clock while on hold", "affects_sla", "checkbox")
			], "Put on hold", name)]));
		}
		if (allowed.resume) {
			side.push(section("Resume from hold", [post(API + "resume_hold", [field("Note", "note", "textarea")], "Resume work", name)], true));
		}
		if (allowed.release) {
			side.push(section("Return to the queue", [post(API + "release_ticket", [required(field("Reason", "reason", "text"))], "Release ticket", name)]));
		}
		side.push(callsPanel(ticket));
		if (allowed.audit) {
			var log = el("ul", { class: "sa-list" });
			var history = section("History", [log]);
			history.addEventListener("toggle", function () {
				if (!history.open) return;
				call(API + "get_audit", name).then(function (events) {
					log.textContent = "";
					(events || []).forEach(function (ev) {
						log.appendChild(el("li", { class: "sa-muted", text: [formatDate(ev.event_on), ev.actor, ev.event_type, ev.new_value, ev.reason].filter(Boolean).join(" · ") }));
					});
				}, fail);
			});
			side.push(history);
		}
		return el("div", { class: "sa-panel" }, [
			el("a", { href: "#/tickets", text: "← All tickets" }),
			el("div", { class: "sa-ticket" }, [el("div", { class: "sa-panel" }, main), el("aside", { class: "sa-panel" }, side)])
		]);
	}

	/* ---------- notifications ---------- */

	var unreadSeen = null;

	function loadNotifications() {
		return call(API + "my_notifications").then(function (data) {
			var items = (data && data.items) || [];
			var unread = (data && data.unread) || 0;
			var badge = byId("sa-bell-count");
			badge.textContent = unread;
			badge.hidden = !unread;
			var box = byId("sa-notes");
			box.textContent = "";
			if (!items.length) box.appendChild(el("p", { class: "sa-muted", text: "No notifications yet." }));
			items.forEach(function (item) {
				box.appendChild(el("a", {
					class: "sa-note" + (item.read ? "" : " is-new"),
					href: "#/tickets/" + encodeURIComponent(item.document_name),
					onclick: function () { byId("sa-notes-panel").hidden = true; }
				}, [el("span", { text: item.subject }), el("span", { class: "sa-muted", text: formatDate(item.creation) })]));
			});
			if (unreadSeen !== null && unread > unreadSeen && items[0]) {
				flash("sa-notice", items[0].subject);
				if (window.Notification && Notification.permission === "granted") new Notification("Support Hub", { body: items[0].subject });
			}
			unreadSeen = unread;
		}, function () {});
	}

	function setupNotifications() {
		var panel = byId("sa-notes-panel");
		byId("sa-bell").addEventListener("click", function () {
			panel.hidden = !panel.hidden;
			this.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
		});
		byId("sa-read-all").addEventListener("click", function (e) {
			run(e.target, call(API + "mark_notifications_read", {}, "POST"), function () { loadNotifications(); });
		});
		var popups = byId("sa-popups");
		popups.hidden = !window.Notification || Notification.permission !== "default";
		popups.addEventListener("click", function () {
			Notification.requestPermission().then(function () { popups.hidden = true; });
		});
		loadNotifications();
		window.setInterval(function () { if (!document.hidden) loadNotifications(); }, 30000);
	}

	function sendFile(name, file) {
		var body = new FormData();
		body.append("name", name);
		body.append("file", file);
		return fetch("/api/method/" + API + "upload_attachment", {
			method: "POST", body: body, headers: { "X-Frappe-CSRF-Token": frappe.csrf_token }
		}).then(function (response) {
			return response.json().catch(function () { return {}; }).then(function (json) {
				if (!response.ok) throw serverError({ responseJSON: json });
			});
		});
	}

	/* ---------- conversation ---------- */

	function parseDate(value) {
		var date = value ? new Date(String(value).replace(" ", "T")) : null;
		return date && !isNaN(date.getTime()) ? date : null;
	}

	function bubbles(ticket) {
		var customer = ticket.sender_name || ticket.customer_name || ticket.customer || "Customer";
		var items = (ticket.messages || []).slice();
		if (ticket.description) {
			items.unshift({ message_type: "Customer Reply", content: ticket.description, posted_on: ticket.creation });
		}
		var day = "";
		var nodes = [];
		if (ticket.history_hidden) nodes.push(el("div", { class: "th-day", text: "A new chat starts here. Earlier messages are visible to support managers." }));
		items.forEach(function (m) {
			var date = parseDate(m.posted_on);
			if (date && date.toDateString() !== day) {
				day = date.toDateString();
				var today = new Date().toDateString() === day;
				nodes.push(el("div", { class: "th-day", text: today ? "Today" : date.toLocaleDateString() }));
			}
			if (m.message_type === "System Event") {
				nodes.push(el("div", { class: "th-day", text: m.content }));
				return;
			}
			var note = m.message_type === "Internal Note";
			var theirs = m.message_type === "Customer Reply";
			var body;
			if (m.file_url) {
				var picture = /\.(png|jpe?g|gif|webp)$/i.test(m.file_name || "");
				body = el("a", { class: "th-file", href: m.file_url, target: "_blank", rel: "noopener" }, [
					picture ? el("img", { src: m.file_url, alt: m.file_name, loading: "lazy" }) : el("span", { text: m.file_name })
				]);
			} else {
				body = el("div", { class: "th-text", dir: "auto", text: m.content });
			}
			var who = note ? "Internal note · " + (m.author || "") : theirs ? customer : m.author;
			nodes.push(el("div", { class: "th-bubble " + (note ? "th-bubble--note" : theirs ? "th-bubble--in" : "th-bubble--out"), "data-initial": note ? "✎" : String(who || "S").charAt(0).toUpperCase() }, [
				el("div", { class: "th-name", text: who }),
				body,
				date ? el("time", { class: "th-time", text: date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) }, []) : null,
				"seen" in m ? el("span", { class: "th-tick" + (m.seen ? " is-seen" : ""), title: m.seen ? "Seen " + new Date(String(m.seen).replace(" ", "T")).toLocaleString() : "Sent", "aria-label": m.seen ? "Seen" : "Sent", text: m.seen ? "Seen" : "Sent" }) : null
			]));
		});
		return nodes;
	}

	/* Message bar with two modes. Each keeps its own draft and the note mode looks different,
	   so something written for colleagues cannot be sent to the customer by accident. */
	function composer(ticket, canReply) {
		var mode = canReply ? "reply" : "note";
		var drafts = { reply: "", note: "" };
		var files = [];
		var box = el("textarea", { rows: "1", dir: "auto", "aria-label": "Message" });
		var picker = el("input", { type: "file", multiple: true, class: "th-file-input", "aria-label": "Attach files" });
		var attach = el("label", { class: "th-attach-button", title: "Attach files", text: "" }, [picker]);
		var chosen = el("div", { class: "th-chosen" });
		var send = el("button", { type: "submit", class: "th-send", "aria-label": "Send", text: "" });
		var tabs = [["reply", "Reply to customer"], ["note", "Internal note"]].map(function (tab) {
			return el("button", { type: "button", "data-mode": tab[0], text: tab[1], disabled: tab[0] === "reply" && !canReply, onclick: function () { setMode(tab[0]); } });
		});
		var node = el("form", { class: "th-composer" }, [
			el("div", { class: "th-tabs" }, tabs), chosen, el("div", { class: "th-bar" }, [attach, box, send])
		]);

		function grow() {
			box.style.height = "auto";
			box.style.height = Math.min(box.scrollHeight || 40, 140) + "px";
		}

		function paintFiles() {
			chosen.textContent = "";
			files.forEach(function (file, index) {
				chosen.appendChild(el("button", { type: "button", class: "th-chip", title: "Remove", text: file.name + " ✕", onclick: function () { files.splice(index, 1); paintFiles(); } }));
			});
		}

		function setMode(next) {
			drafts[mode] = box.value;
			mode = next;
			box.value = drafts[mode];
			box.placeholder = mode === "note" ? "Note for your team. The customer never sees it." : "Type a message to the customer";
			node.classList.toggle("is-note", mode === "note");
			attach.hidden = mode === "note";
			chosen.hidden = mode === "note";
			tabs.forEach(function (tab) { tab.classList.toggle("is-active", tab.getAttribute("data-mode") === mode); });
			grow();
		}

		picker.addEventListener("change", function () {
			files = files.concat(Array.prototype.slice.call(picker.files));
			picker.value = "";
			paintFiles();
		});
		box.addEventListener("input", grow);
		box.addEventListener("keydown", function (event) {
			if (event.key !== "Enter" || event.shiftKey || event.isComposing || window.matchMedia("(pointer: coarse)").matches) return;
			event.preventDefault();
			if (!send.disabled) node.requestSubmit(send);
		});
		node.addEventListener("submit", function (event) {
			event.preventDefault();
			var text = box.value.trim();
			var picked = mode === "reply" ? files : [];
			if (!text && !picked.length) return;
			if (mode === "note") {
				run(send, call(API + "add_internal_note", { name: ticket.name, body: text }, "POST"), sent);
				return;
			}
			var failed = [];
			var textSent = text ? call(API + "reply", { name: ticket.name, body: text }, "POST") : Promise.resolve();
			run(send, textSent.then(function () {
				// One at a time, so each file becomes its own message in order. A failed file
				// must not leave the sent text in the box, or it would be sent twice.
				return picked.reduce(function (chain, file) {
					return chain.then(function () {
						return sendFile(ticket.name, file).catch(function (err) { failed.push(file.name + ": " + err.message); });
					});
				}, Promise.resolve());
			}), function () {
				sent();
				if (failed.length) setTimeout(function () { fail(new Error(failed.join(" "))); }, 600);
			});
		});
		/* Clear what was just sent and show it, without redrawing the page. */
		function sent() {
			box.value = drafts[mode] = "";
			if (mode === "reply") files = [];
			paintFiles();
			grow();
			node.dispatchEvent(new CustomEvent("sent"));
		}
		node.hasDraft = function () { return !!(box.value || drafts.reply || drafts.note || files.length); };
		setMode(mode);
		return node;
	}

	function chatView(ticket, canReply) {
		var title = ticket.sender_name || ticket.customer_name || ticket.customer || "Customer";
		var list = el("div", { class: "th-messages", tabindex: "0", "aria-label": "Conversation" }, bubbles(ticket));
		var bottom = function () { list.scrollTop = list.scrollHeight; };
		setTimeout(bottom, 0);
		list.addEventListener("load", bottom, true);
		var status = el("div", { class: "th-sub", text: ticket.name });
		var bar = composer(ticket, canReply);
		var box = bar.querySelector("textarea");
		var lastKey = 0;
		var version = null;
		// Only a reply counts as typing; the customer must not learn that a note is being written.
		box.addEventListener("input", function () { lastKey = box.value && !bar.classList.contains("is-note") ? Date.now() : 0; });

		function reload() {
			return call(API + "get_ticket", { name: ticket.name }).then(function (fresh) {
				list.textContent = "";
				bubbles(fresh).forEach(function (node) { list.appendChild(node); });
				bottom();
				if (!document.hidden) call(API + "mark_seen", { name: ticket.name }, "POST").catch(function () {});
				var changed = fresh.status !== ticket.status || fresh.assigned_agent !== ticket.assigned_agent;
				var drafting = bar.hasDraft() || Array.prototype.some.call(byId("sa-view").querySelectorAll("textarea, input[type=text]"), function (input) {
					return input !== box && input.value !== input.defaultValue;
				});
				if (changed && !drafting) render();
			});
		}
		bar.addEventListener("sent", function () {
			lastKey = 0;
			reload().then(function () { box.focus(); }, fail);
		});

		var chat = el("section", { class: "th-chat" }, [
			el("div", { class: "th-head" }, [
				el("span", { class: "th-avatar", text: title.charAt(0).toUpperCase(), "aria-hidden": "true" }),
				el("div", {}, [el("strong", { text: title }), status])
			]),
			list,
			bar
		]);
		every(chat, 3000, function () {
			var typing = Date.now() - lastKey < 4000;
			return call(API + "poll", { name: ticket.name, typing: typing ? 1 : 0 }).then(function (live) {
				status.textContent = live.typing ? "typing…" : ticket.name;
				var stale = version !== null && live.version !== version;
				version = live.version;
				return stale ? reload() : null;
			}, function (err) {
				if (/not found/i.test(err.message)) {
					location.hash = "#/tickets";
					flash("sa-notice", "This ticket was assigned to someone else.");
				}
			});
		});
		return chat;
	}

	/* Repeat while the node is on screen and the tab is visible; never overlap. */
	function every(node, ms, task) {
		var busy = false;
		var shown = false;
		var timer = window.setInterval(function () {
			if (node.isConnected) shown = true;
			else if (shown) window.clearInterval(timer);
			if (!node.isConnected || document.hidden || busy) return;
			busy = true;
			var done = function () { busy = false; };
			task().then(done, done);
		}, ms);
	}

	function callsPanel(ticket) {
		var CALLS = "support_hub.support_hub.call_api.";
		var body = el("div", { class: "sa-panel" });
		var panel = section("Calls", [body]);

		function load() {
			return call(CALLS + "ticket_calls", { name: ticket.name }).then(function (data) {
				var waiting = data.calls.some(function (c) { return c.status === "Requested"; });
				panel.querySelector("summary").textContent = "Calls (" + data.calls.length + ")" + (waiting ? " — call requested" : "");
				if (waiting) panel.open = true;
				body.textContent = "";
				if (data.click_to_call) {
					body.appendChild(el("button", { type: "button", class: "sa-btn sa-btn--primary", text: "Call " + (data.phone || "the customer"), onclick: function (event) {
						var number = data.phone || window.prompt("Phone number to call");
						if (!number) return;
						run(event.target, call(CALLS + "start_call", { name: ticket.name, phone: number }, "POST"), function (result) {
							if (result.ok) flash("sa-notice", "Your phone will ring now.");
							else fail(new Error(result.message));
							load();
						});
					} }));
				} else if (data.phone) {
					body.appendChild(el("a", { class: "sa-btn sa-btn--primary", href: "tel:" + data.phone, text: "Call " + data.phone }));
				}
				var list = el("ul", { class: "sa-list" });
				data.calls.forEach(function (c) {
					list.appendChild(el("li", { class: "sa-call" }, [
						el("strong", { text: (c.direction === "Incoming" ? "↙ " : "↗ ") + c.status + (c.duration ? " · " + duration(c.duration) : "") }),
						el("span", { class: "sa-muted", text: [formatDate(c.creation), c.phone, c.agent].filter(Boolean).join(" · ") }),
						c.notes ? el("span", { text: c.notes }) : null,
						c.recording_url ? el("a", { href: c.recording_url, target: "_blank", rel: "noopener", text: "Recording" }) : null
					]));
				});
				body.appendChild(list);
				body.appendChild(form([
					field("Direction", "direction", "select", "Outgoing", ["Outgoing", "Incoming"]),
					field("Result", "status", "select", "Completed", ["Completed", "Missed", "Failed"]),
					field("Minutes", "minutes", "number"),
					field("What was said", "notes", "textarea")
				], "Save call", function (input, button) {
					input.name = ticket.name;
					run(button, call(CALLS + "log_call", input, "POST"), load);
				}));
			}, function () {});
		}
		load();
		return panel;
	}

	/* ---------- manager reports ---------- */

	var reportDays = 30;
	var reportFocus = "all";

	function span(seconds) {
		return seconds == null ? "—" : duration(seconds);
	}

	/* One tooltip for every mark; shown on hover and on keyboard focus. */
	function tip(node, text) {
		node.setAttribute("tabindex", "0");
		node.setAttribute("aria-label", text);
		function show() {
			var box = byId("sa-tip") || document.body.appendChild(el("div", { id: "sa-tip", class: "sa-tip", role: "tooltip" }));
			var at = node.getBoundingClientRect();
			box.textContent = text;
			box.hidden = false;
			box.style.left = Math.max(8, Math.min(window.innerWidth - box.offsetWidth - 8, at.left + at.width / 2 - box.offsetWidth / 2)) + "px";
			box.style.top = Math.max(8, at.top - box.offsetHeight - 8) + "px";
		}
		function hide() { if (byId("sa-tip")) byId("sa-tip").hidden = true; }
		node.addEventListener("mouseenter", show);
		node.addEventListener("focus", show);
		node.addEventListener("mouseleave", hide);
		node.addEventListener("blur", hide);
		return node;
	}

	function dataTable(headings, rows) {
		return el("div", { class: "sa-scroll" }, [el("table", { class: "sa-table sa-report-table" }, [
			el("thead", {}, [el("tr", {}, headings.map(function (h) { return el("th", { text: h }); }))]),
			el("tbody", {}, rows.map(function (cells) {
				return el("tr", {}, cells.map(function (cell) {
					return cell && cell.nodeType ? el("td", {}, [cell]) : el("td", { text: cell });
				}));
			}))
		])]);
	}

	/* Columns over time or hours. One or two series, one shared scale. */
	function columns(items, series, label) {
		var top = Math.max(1, Math.max.apply(null, items.map(function (item) {
			return Math.max.apply(null, series.map(function (s) { return item[s.key]; }));
		})));
		var every = Math.ceil(items.length / 10);
		return el("div", {}, [
			series.length > 1 ? el("div", { class: "sa-legend" }, series.map(function (s) {
				return el("span", {}, [el("i", { class: "sa-key " + s.tone }), el("span", { text: s.name })]);
			})) : null,
			el("div", { class: "sa-plot-top sa-muted", text: "max " + top }),
			el("div", { class: "sa-plot" }, items.map(function (item, i) {
				var text = label(item) + ": " + series.map(function (s) { return item[s.key] + " " + s.name.toLowerCase(); }).join(", ");
				return el("div", { class: "sa-col" }, [
					tip(el("div", { class: "sa-col-marks" }, series.map(function (s) {
						var bar = el("i", { class: "sa-bar " + s.tone });
						bar.style.height = (100 * item[s.key] / top) + "%";
						return bar;
					})), text),
					el("span", { class: "sa-axis", text: i % every === 0 ? label(item) : "" })
				]);
			}))
		]);
	}

	function ranking(items) {
		if (!items.length) return el("p", { class: "sa-muted", text: "Nothing in this period." });
		var top = Math.max.apply(null, items.map(function (i) { return i.value; }));
		return el("ul", { class: "sa-list" }, items.map(function (item) {
			var bar = el("i", { class: "sa-bar sa-blue" });
			bar.style.width = (100 * item.value / top) + "%";
			return el("li", { class: "sa-rank" }, [
				el("span", { text: item.label }),
				tip(el("div", { class: "sa-track" }, [bar]), item.label + ": " + item.value),
				el("strong", { text: item.value })
			]);
		}));
	}

	function box(title, children) {
		return el("div", { class: "sa-box" }, [el("h3", { text: title })].concat(children));
	}

	var FOCUS = [
		["late", "Late", "Past their deadline"],
		["due_soon", "Due soon", "Act before they are late"],
		["unassigned", "Unassigned", "Nobody is working on them"],
		["unanswered", "Not answered", "No first reply yet"],
		["callback", "Call requests", "Customers waiting for a call"]
	];

	/* One block: heading, one line saying what to read from it, then the content. */
	function card(title, hint, children, wide) {
		return el("div", { class: "sa-box" + (wide ? " sa-wide" : "") }, [el("h3", { text: title }), el("p", { class: "sa-muted", text: hint })].concat(children));
	}

	/* Change against the period before. Whether up is good depends on the measure. */
	function change(now, before, higherIsGood) {
		if (now == null || before == null) return el("small", { class: "sa-muted", text: "no earlier data" });
		if (now === before) return el("small", { class: "sa-muted", text: "same as before" });
		var better = higherIsGood === null ? null : (now > before) === higherIsGood;
		return el("small", { class: better === null ? "sa-muted" : better ? "sa-better" : "sa-worse",
			text: (now > before ? "▲ higher" : "▼ lower") + (better === null ? "" : better ? " (better)" : " (worse)") });
	}

	/* Open tickets per agent; the red part is already late. */
	function workload(agents, unassigned) {
		var rows = agents.map(function (a) { return { label: a.agent, open: a.open, late: a.late, cap: a.capacity }; });
		if (unassigned) rows.push({ label: "Unassigned", open: unassigned, late: 0 });
		rows.sort(function (a, b) { return b.open - a.open; });
		if (!rows.length) return el("p", { class: "sa-muted", text: "No agents yet." });
		var top = Math.max(1, Math.max.apply(null, rows.map(function (r) { return r.open; })));
		return el("ul", { class: "sa-list" }, rows.map(function (r) {
			var fine = el("i", { class: "sa-bar sa-blue" });
			var late = el("i", { class: "sa-bar sa-red" });
			fine.style.width = (100 * (r.open - r.late) / top) + "%";
			late.style.width = (100 * r.late / top) + "%";
			return el("li", { class: "sa-rank" }, [
				el("span", { text: r.label }),
				tip(el("div", { class: "sa-track sa-stack" }, [r.open - r.late ? fine : null, r.late ? late : null]),
					r.label + ": " + r.open + " open, " + r.late + " late" + (r.cap ? ", limit " + r.cap : "")),
				el("strong", { text: r.open + (r.late ? " · ⚠ " + r.late + " late" : "") })
			]);
		}));
	}

	function sortableTable(headings, rows) {
		var order = { column: -1, down: true };
		var holder = el("div");
		function paint() {
			var sorted = rows.slice();
			if (order.column >= 0) {
				sorted.sort(function (a, b) {
					var x = a[order.column].sort;
					var y = b[order.column].sort;
					return (x < y ? -1 : x > y ? 1 : 0) * (order.down ? -1 : 1);
				});
			}
			holder.textContent = "";
			var table = dataTable(headings, sorted.map(function (row) { return row.map(function (c) { return c.show; }); }));
			Array.prototype.forEach.call(table.querySelectorAll("th"), function (th, i) {
				th.textContent = "";
				th.appendChild(el("button", { type: "button", class: "sa-sort", text: headings[i] + (order.column === i ? (order.down ? " ↓" : " ↑") : ""), onclick: function () {
					order.down = order.column === i ? !order.down : true;
					order.column = i;
					paint();
				} }));
			});
			holder.appendChild(table);
		}
		paint();
		return holder;
	}

	function reportsView() {
		return call("support_hub.support_hub.report_api.get_report", { days: reportDays }).then(function (data) {
			var t = data.totals;
			var before = data.previous;
			var shortDay = function (item) { return item.day.slice(5); };

			var periods = el("div", { class: "sa-periods", role: "group", "aria-label": "Period" }, [7, 30, 90, 365].map(function (days) {
				return el("button", { type: "button", class: "sa-btn" + (data.days === days ? " sa-btn--primary" : ""), "aria-pressed": data.days === days ? "true" : "false",
					text: days === 365 ? "1 year" : days + " days", onclick: function () { reportDays = days; render(); } });
			}));

			/* The ticket table is filtered by the "needs attention" buttons above it. */
			var tableHolder = el("div");
			var attention = el("div", { class: "sa-tiles" });
			var tableBox = card("Open tickets", "Most overdue first. Click a ticket to handle it.", [tableHolder], true);
			function countOf(flag) { return data.open_tickets.filter(function (r) { return r.flags.indexOf(flag) !== -1; }).length; }
			function paintTickets() {
				attention.textContent = "";
				[["all", "All open", "Everything not solved"]].concat(FOCUS).forEach(function (focus) {
					var count = focus[0] === "all" ? t.open : countOf(focus[0]);
					attention.appendChild(el("button", {
						type: "button", "aria-pressed": reportFocus === focus[0] ? "true" : "false",
						class: "sa-tile" + (focus[0] !== "all" && count ? " sa-tile--alert" : ""),
						onclick: function () { reportFocus = focus[0]; paintTickets(); tableBox.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
					}, [el("strong", { text: count }), el("span", { text: focus[1] }), el("small", { class: "sa-muted", text: focus[2] })]));
				});
				var shown = data.open_tickets.filter(function (r) { return reportFocus === "all" || r.flags.indexOf(reportFocus) !== -1; });
				tableHolder.textContent = "";
				tableHolder.appendChild(shown.length ? dataTable(["Ticket", "Agent", "Priority", "Status", "Age", "Late by", "First reply"], shown.slice(0, 25).map(function (r) {
					return [el("a", { href: "#/tickets/" + encodeURIComponent(r.name), text: r.subject || r.name }), r.agent || "Unassigned", r.priority, r.status,
						tip(el("span", { text: duration(r.age) }), "Opened " + formatDate(r.opened)),
						r.late_by ? el("span", { class: "sa-sla sa-sla--breached", text: "⚠ " + duration(r.late_by) }) : "—", span(r.first_response)];
				})) : el("p", { class: "sa-muted", text: "Nothing here. Good." }));
				if (shown.length > 25) tableHolder.appendChild(el("p", { class: "sa-muted", text: "Showing the first 25 of " + shown.length + "." }));
			}
			paintTickets();

			var measures = [
				["Opened", t.opened, before.opened, t.opened, null],
				["Solved", t.solved, before.solved, t.solved, true],
				["First reply (typical)", t.first_response, before.first_response, span(t.first_response), false],
				["Time to solve (typical)", t.resolution, before.resolution, span(t.resolution), false],
				["Solved on time", t.sla_met, before.sla_met, t.sla_met == null ? "—" : t.sla_met + "%", true],
				["Reopened", t.reopened, before.reopened, t.reopened, false]
			];
			var cell = function (show, sort) { return { show: show, sort: sort == null ? -1 : sort }; };

			return el("div", { class: "sa-panel" }, [
				el("div", { class: "sa-head" }, [el("h2", { text: "Overview" }), periods]),
				el("h3", { text: "Needs attention now" }),
				attention,
				el("h3", { text: "Performance, compared with the " + (data.days === 365 ? "year" : data.days + " days") + " before" }),
				el("div", { class: "sa-tiles" }, measures.map(function (m) {
					return el("div", { class: "sa-tile sa-tile--static" }, [el("strong", { text: m[3] }), el("span", { text: m[0] }), change(m[1], m[2], m[4])]);
				})),
				el("div", { class: "sa-two" }, [
					card("Who has what", "Open tickets per agent. Red is already late.", [
						el("div", { class: "sa-legend" }, [el("span", {}, [el("i", { class: "sa-key sa-blue" }), el("span", { text: "On time" })]), el("span", {}, [el("i", { class: "sa-key sa-red" }), el("span", { text: "⚠ Late" })])]),
						workload(data.agents, countOf("unassigned"))
					]),
					card("Whose move is it", "Where open tickets are stuck.", [ranking(data.moves)]),
					card("Backlog", "Unsolved tickets at the end of each day. A rising line means the team is falling behind.", [
						columns(data.daily, [{ key: "backlog", name: "Unsolved", tone: "sa-blue" }], shortDay)
					]),
					card("Coming in and going out", "Solved should keep up with opened.", [
						columns(data.daily, [{ key: "opened", name: "Opened", tone: "sa-blue" }, { key: "solved", name: "Solved", tone: "sa-orange" }], shortDay)
					]),
					card("How old are open tickets", "Old tickets are the ones customers complain about.", [ranking(data.ages)]),
					card("What customers ask about", "Tickets opened in this period, by category.", [ranking(data.by_category.slice(0, 6))])
				]),
				card("Agents", "Click a column title to sort. Speeds are the middle value, counted day and night.", [
					sortableTable(["Agent", "Status", "Open", "Late", "Solved", "First reply", "Time to solve", "On time", "Calls"], data.agents.map(function (a) {
						return [cell(a.agent, a.agent), cell(a.availability || "—", a.availability || ""), cell(a.open + (a.capacity ? " / " + a.capacity : ""), a.open),
							cell(a.late ? "⚠ " + a.late : "0", a.late), cell(a.solved, a.solved), cell(span(a.first_response), a.first_response), cell(span(a.resolution), a.resolution),
							cell(a.sla_met == null ? "—" : a.sla_met + "%", a.sla_met), cell(a.calls + (a.call_time ? " · " + duration(a.call_time) : ""), a.calls)];
					}))
				], true),
				tableBox,
				el("details", { class: "sa-card" }, [el("summary", { text: "Daily numbers as a table" }), dataTable(["Day", "Opened", "Solved", "Unsolved"], data.daily.map(function (x) { return [x.day, x.opened, x.solved, x.backlog]; }))])
			]);
		});
	}

	/* ---------- new ticket ---------- */

	function newView() {
		return call(API + "form_options").then(function (options) {
			if (!options.categories.length) {
				return el("p", { text: config.manager ? "Add a team and a category in Setup first." : "Ask a manager to add a category first." });
			}
			var subject = required(field("Subject", "subject", "text"));
			subject.querySelector("input").maxLength = 200;
			return el("div", { class: "sa-narrow" }, [
				el("h2", { text: "New ticket" }),
				post(API + "create_ticket", [
					subject,
					required(field("Category", "category", "select", null, options.categories)),
					field("Priority", "priority", "select", "Medium", PRIORITIES),
					required(field("What happened?", "description", "textarea"))
				], "Create ticket", null, function (ticket) {
					location.hash = "#/tickets/" + encodeURIComponent(ticket.name);
				})
			]);
		});
	}

	/* ---------- setup ---------- */

	/* Each target is entered as days, hours and minutes and saved in seconds. All empty = no deadline. */
	function slaForm(targets) {
		var inputs = {};
		var rows = [];
		PRIORITIES.slice().reverse().forEach(function (priority) {
			[["response", "first response", 0], ["resolution", "resolution", 1]].forEach(function (kind) {
				var seconds = (targets[priority] || [0, 0])[kind[2]];
				var parts = [Math.floor(seconds / 86400), Math.floor((seconds % 86400) / 3600), Math.floor((seconds % 3600) / 60)];
				var boxes = ["days", "hours", "min"].map(function (unit, i) {
					return el("input", { type: "number", min: 0, step: 1, value: parts[i], "aria-label": priority + " " + kind[1] + " " + unit });
				});
				inputs["sla_" + priority.toLowerCase() + "_" + kind[0]] = boxes;
				rows.push(el("div", { class: "sa-duration" }, [
					el("span", { text: priority + ": " + kind[1] }),
					el("label", {}, [boxes[0], el("span", { text: "days" })]),
					el("label", {}, [boxes[1], el("span", { text: "hours" })]),
					el("label", {}, [boxes[2], el("span", { text: "min" })])
				]));
			});
		});
		var note = el("p", { class: "sa-muted", text: "Counted day and night. All zero means no deadline. Changes also move the deadlines of open tickets." });
		return form([note].concat(rows), "Save targets", function (unused, button) {
			var args = {};
			Object.keys(inputs).forEach(function (key) {
				var v = inputs[key].map(function (box) { return Math.max(0, Number(box.value) || 0); });
				args[key] = Math.round(v[0] * 86400 + v[1] * 3600 + v[2] * 60);
			});
			run(button, call(SETUP + "save_sla", args, "POST"));
		});
	}

	function setupView() {
		return call(SETUP + "overview").then(function (data) {
			var teams = data.teams.map(function (t) { return t.name; });
			var rows = function (items, text) {
				return el("ul", { class: "sa-list" }, items.map(function (i) { return el("li", { text: text(i) }); }));
			};
			var steps = [
				[data.agents.length, "1. Add the people who answer tickets (Agents)."],
				[data.teams.length, "2. Group them into a team (Teams)."],
				[data.categories.length, "3. Create a category and give it a team (Categories)."],
				[data.tenants.length, "4. Optional: connect a customer's portal (Customer portals)."]
			];
			var secretBox = secretShown && el("div", { class: "sa-notice" }, [
				el("p", { text: "Copy these into the customer's Portal Settings now. The secret is shown only once." }),
				el("p", { text: "Tenant ID: " + secretShown.tenant_id }),
				el("p", { class: "sa-secret", text: "Shared secret: " + secretShown.secret }),
				el("p", { text: "Support API URL: " + location.origin })
			]);
			secretShown = null;
			var showSecret = function (result) { secretShown = result; render(); };

			return el("div", { class: "sa-narrow" }, [
				el("h2", { text: "Setup" }),
				el("ul", { class: "sa-list" }, steps.map(function (s) { return el("li", { text: (s[0] ? "✓ " : "○ ") + s[1] }); })),
				secretBox,
				section("Agents", [
					rows(data.agents, function (a) { return a.user + " · " + a.availability + " · up to " + a.max_active_tickets + " tickets"; }),
					post(SETUP + "save_agent", [
						field("User (add new users in Desk)", "user", "select", null, data.users),
						field("Availability", "availability", "select", "Available", AVAILABILITY),
						field("Most tickets at once", "max_active_tickets", "number", data.default_capacity)
					], "Save agent")
				], !data.agents.length),
				section("Teams", [
					rows(data.teams, function (t) { return t.name + ": " + (t.members.join(", ") || "no members"); }),
					post(SETUP + "save_team", [
						required(field("Team name (an existing name updates it)", "team_name", "text")),
						field("Members (hold Ctrl to pick several)", "members", "multiple", [], data.agents.map(function (a) { return a.user; }))
					], "Save team")
				], data.agents.length && !data.teams.length),
				section("Categories", [
					rows(data.categories, function (c) { return c.name + " → " + (c.default_team || "no team") + (c.is_active ? "" : " (off)"); }),
					post(SETUP + "save_category", [
						required(field("Category name", "category_name", "text")),
						field("Team that handles it", "default_team", "select", null, teams),
						field("Short description the customer sees", "description", "text"),
						field("Active", "is_active", "checkbox", true)
					], "Save category")
				], data.teams.length && !data.categories.length),
				section("SLA targets", [slaForm(data.sla || {})]),
				section("Hold reasons", [
					rows(data.hold_reasons, function (h) { return h.name + (h.is_active ? "" : " (off)"); }),
					post(SETUP + "save_hold_reason", [
						required(field("Reason", "reason_label", "text")),
						field("Needs an expected date", "requires_expected_resume", "checkbox"),
						field("Active", "is_active", "checkbox", true)
					], "Save reason")
				]),
				section("Customer portals", [
					el("ul", { class: "sa-list" }, data.tenants.map(function (t) {
						return el("li", { class: "sa-row" }, [
							el("span", { text: t.name + " · " + t.customer + (t.enabled ? "" : " (off)") }),
							el("button", { type: "button", class: "sa-btn", text: t.enabled ? "Switch off" : "Switch on", onclick: function (e) { run(e.target, call(SETUP + "set_tenant_enabled", { tenant_id: t.name, enabled: t.enabled ? 0 : 1 }, "POST")); } }),
							el("button", { type: "button", class: "sa-btn", text: "New secret", onclick: function (e) {
								if (window.confirm("The old secret stops working at once. Continue?")) run(e.target, call(SETUP + "new_tenant_secret", { tenant_id: t.name }, "POST"), showSecret);
							} })
						]);
					})),
					data.customers.length ? post(SETUP + "create_tenant", [
						required(field("Tenant ID (lowercase, e.g. acme)", "tenant_id", "text")),
						field("Customer", "customer", "select", null, data.customers)
					], "Create connection", null, showSecret) : el("p", { class: "sa-muted", text: "Add a Customer in ERPNext first." })
				])
			]);
		});
	}

	/* ---------- routing ---------- */

	function render() {
		var parts = location.hash.replace(/^#\/?/, "").split("/");
		var tab = parts[0] === "new" || ((parts[0] === "setup" || parts[0] === "reports") && config.manager) ? parts[0] : "tickets";
		var arg = "";
		try { arg = decodeURIComponent(parts.slice(1).join("/")); } catch (e) { arg = ""; }
		document.querySelectorAll("[data-tab]").forEach(function (a) {
			a.classList.toggle("sa-btn--primary", a.getAttribute("data-tab") === tab);
		});
		var ticket = ++seq;
		var view = tab === "new" ? newView() : tab === "setup" ? setupView() : tab === "reports" ? reportsView() : ticketsView(arg);
		view.then(function (node) {
			if (ticket !== seq) return;
			var target = byId("sa-view");
			target.textContent = "";
			target.appendChild(node);
		}, function (err) {
			if (ticket !== seq) return;
			byId("sa-view").textContent = "";
			fail(err);
		});
	}

	function boot() {
		if (!byId("sa-view")) return;
		byId("sa-availability").addEventListener("change", function (e) {
			var value = e.target.value;
			if (!value) return;
			run(e.target, call(SETUP + "set_my_availability", { availability: value }, "POST"), function () {
				flash("sa-notice", "You are now " + value + ".");
			});
		});
		window.addEventListener("hashchange", function () {
			flash("sa-alert", "");
			flash("sa-notice", "");
			render();
		});
		render();
		setupNotifications();
	}

	if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
	else boot();
})();
