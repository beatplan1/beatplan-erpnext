frappe.ui.form.on("Beatplan Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Test connection"), () => {
			frappe.call("beatplan_erpnext.beatplan_for_erpnext.doctype.beatplan_settings.beatplan_settings.test_connection")
				.then((r) => frappe.msgprint(r.message));
		});
		frm.add_custom_button(__("Sync now"), () => {
			frappe.call({
				method: "beatplan_erpnext.beatplan_for_erpnext.doctype.beatplan_settings.beatplan_settings.sync_now",
				freeze: true,
				freeze_message: __("Syncing with Beatplan..."),
			}).then(() => frappe.set_route("List", "Beatplan Sync Log"));
		});
		frm.add_custom_button(__("Sync log"), () => frappe.set_route("List", "Beatplan Sync Log"));
	},
});
