(() => {
	const DOCTYPES_TO_HIDE_ID = [
		"RFID Booking Snapshot",
		"RFID Report Export",
		"RFID Scan Detail",
		"RFID Scan Session",
		"RFID Session Photo",
		"RFID SQL Account",
	];

	frappe.listview_settings = frappe.listview_settings || {};
	for (const doctype of DOCTYPES_TO_HIDE_ID) {
		const current = frappe.listview_settings[doctype] || {};
		if (current.hide_name_column === undefined) {
			frappe.listview_settings[doctype] = { ...current, hide_name_column: true };
		}
	}
})();
