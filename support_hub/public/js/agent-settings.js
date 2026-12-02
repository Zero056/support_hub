/* Support settings page. Managers only; the server re-checks the role. */
(function () {
	"use strict";

	var CHECKBOXES = ["enable_support", "allow_customer_reopen", "notify_on_assignment", "notify_on_customer_reply", "notify_by_email", "track_customer_seen", "track_support_seen"];
	var NUMBERS = ["reopen_window_days", "default_agent_capacity", "max_message_length"];

	function byId(id) {
		return document.getElementById(id);
	}

	function call(method, args, type) {
		return frappe.call({ method: method, type: type || "GET", args: args || {} }).then(
			function (response) {
				return response && response.message;
			},
			function (xhr) {
				var body = xhr && xhr.responseJSON;
				var message = body && body._error_message;
				if (!message && body && body._server_messages) {
					try {
						var messages = JSON.parse(body._server_messages);
						message = JSON.parse(messages[0]).message;
					} catch (e) {
						message = null;
					}
				}
				throw new Error(message || "Request failed");
			}
		);
	}

	function showAlert(message) {
		var box = byId("sa-settings-alert");
		if (!box) return;
		box.textContent = message;
		box.hidden = !message;
	}

	function fill(data) {
		Object.keys(data || {}).forEach(function (key) {
			var el = byId(key);
			if (!el) return;
			if (el.type === "checkbox") el.checked = !!data[key];
			else el.value = data[key] == null ? "" : data[key];
		});
	}

	function collect() {
		var payload = {};
		CHECKBOXES.concat(NUMBERS).forEach(function (key) {
			var el = byId(key);
			if (!el) return;
			if (el.type === "checkbox") payload[key] = el.checked ? 1 : 0;
			else payload[key] = el.value === "" ? 0 : Number(el.value);
		});
		["brand_name", "brand_color"].forEach(function (key) {
			var el = byId(key);
			if (el) payload[key] = el.value;
		});
		return payload;
	}

	function load() {
		call("support_hub.support_hub.agent_settings.get_settings")
			.then(function (data) {
				fill(data);
			})
			.catch(function (err) {
				showAlert(err.message);
			});
	}

	function save(event) {
		event.preventDefault();
		var state = byId("sa-save-state");
		var button = byId("sa-save");
		if (state) state.textContent = "Saving…";
		if (button) button.disabled = true;

		call("support_hub.support_hub.agent_settings.update_settings", collect(), "POST")
			.then(function (data) {
				fill(data);
				showAlert("");
				if (state) state.textContent = "Saved.";
				if (button) button.disabled = false;
			})
			.catch(function (err) {
				showAlert(err.message);
				if (state) state.textContent = "";
				if (button) button.disabled = false;
			});
	}

	function boot() {
		load();
		var form = byId("sa-settings-form");
		if (form) form.addEventListener("submit", save);
	}

	if (document.readyState === "loading") {
		document.addEventListener("DOMContentLoaded", boot);
	} else {
		boot();
	}
})();
