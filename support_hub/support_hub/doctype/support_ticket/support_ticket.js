// Desk form: show the SLA and send staff to the workspace, where tickets are handled.
frappe.ui.form.on("Support Ticket", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Handle in Support Hub"), () => {
			window.location.href = "/support-agent#/tickets/" + encodeURIComponent(frm.doc.name);
		}).addClass("btn-primary");

		const name = frm.doc.name;
		frappe.call("support_hub.support_hub.api.get_ticket", { name }).then(({ message }) => {
			if (frm.doc.name !== name || !message) return;
			const labels = { first_response: __("First response"), resolution: __("Resolution") };
			const states = {
				on_track: [__("on track"), "green"], due_soon: [__("due soon"), "orange"],
				breached: [__("LATE"), "red"], paused: [__("paused"), "gray"],
				met: [__("met"), "green"], missed: [__("missed"), "red"],
			};
			Object.entries(message.sla || {}).forEach(([key, info]) => {
				const [text, color] = states[info.state];
				let time = "";
				if (["on_track", "due_soon", "paused", "breached"].includes(info.state)) {
					const minutes = Math.floor(Math.abs(info.seconds_left) / 60);
					const spent = `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
					time = info.state === "breached" ? ` ${__("by")} ${spent}` : ` · ${spent} ${__("left")}`;
				}
				frm.dashboard.add_indicator(`${labels[key]}: ${text}${time}`, color);
			});
		});
	},
});
