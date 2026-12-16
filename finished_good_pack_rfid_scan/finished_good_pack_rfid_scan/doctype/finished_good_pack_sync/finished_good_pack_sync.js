frappe.ui.form.on("Finished Good Pack Sync", {
	refresh(frm) {
		if (["Queued", "Running"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Refresh Status"), () => frm.reload_doc());
		}
	},
});
