// Desk list: colour each deadline. Deadlines are stored in the site's time zone.
(() => {
	const show = (due, done_at, doc) => {
		if (!due) return "";
		const finished = ["Resolved", "Closed"].includes(doc.status);
		const reference = done_at || (finished && (doc.resolved_on || doc.closed_on))
			|| doc.sla_paused_on || frappe.datetime.system_datetime();
		const minutes = moment(due).diff(moment(reference), "minutes");
		const left = `${Math.floor(Math.abs(minutes) / 60)}h ${Math.abs(minutes) % 60}m`;
		let text, color;
		if (done_at || finished) [text, color] = minutes >= 0 ? [__("Met"), "green"] : [__("Missed"), "red"];
		else if (minutes < 0) [text, color] = [`${__("LATE")} ${left}`, "red"];
		else if (doc.sla_paused_on) [text, color] = [__("Paused"), "gray"];
		else [text, color] = [`${left} ${__("left")}`, minutes <= 60 ? "orange" : "green"];
		return `<span class="indicator-pill ${color}">${text}</span>`;
	};

	frappe.listview_settings["Support Ticket"] = {
		add_fields: ["status", "first_response_due", "resolution_due", "sla_paused_on", "first_response_on", "resolved_on", "closed_on"],
		formatters: {
			first_response_due: (value, df, doc) => show(value, doc.first_response_on, doc),
			resolution_due: (value, df, doc) => show(value, null, doc),
		},
		onload(listview) {
			listview.page.add_inner_button(__("Open Support Hub"), () => {
				window.location.href = "/support-agent";
			});
		},
	};
})();
