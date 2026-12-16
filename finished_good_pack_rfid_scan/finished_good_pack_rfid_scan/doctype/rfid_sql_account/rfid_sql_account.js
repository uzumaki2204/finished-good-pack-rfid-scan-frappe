frappe.ui.form.on("RFID SQL Account", {
	refresh(frm) {
		if (!frm.is_new() && frm.doc.enabled) {
			frm.add_custom_button(__("Backfill Finished Good Packs"), () => {
				const dialog = new frappe.ui.Dialog({
					title: __("Backfill Finished Good Packs"),
					fields: [
						{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1 },
						{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
							default: frappe.datetime.get_today() },
					],
					primary_action_label: __("Start Backfill"),
					primary_action(values) {
						frappe.call({
							method: "finished_good_pack_rfid_scan.pack_archive.start_backfill",
							type: "POST",
							args: { account: frm.doc.name, ...values },
						}).then(({ message }) => {
							dialog.hide();
							frappe.set_route("Form", "Finished Good Pack Sync", message.run_id);
						});
					},
				});
				dialog.show();
			}, __("Actions"));
		}
		frm.add_custom_button(__("Test Connection"), () => {
			const args = {
				server: frm.doc.server,
				database: frm.doc.database,
				username: frm.doc.username,
				driver: frm.doc.driver,
				trust_server_certificate: frm.doc.trust_server_certificate,
				name: frm.is_new() ? "" : frm.doc.name,
			};

			const test = (password = "") => {
				args.password = password;
				const required = [args.server, args.database, args.username];
				if (frm.is_new()) required.push(args.password);

				if (!required.every((value) => typeof value === "string" && value.trim())) {
					frappe.msgprint(__("Enter the SQL Server, database, username and password before testing."));
					return;
				}

				frappe.call({
					method: "finished_good_pack_rfid_scan.sql_account.test_connection",
					type: "POST",
					args,
					freeze: true,
					freeze_message: __("Testing SQL Server connection…"),
				}).then((response) => {
					const result = response.message || {};
					frappe.msgprint({
						title: __("SQL Connection Test"),
						message: result.message || __("Connection test did not return a result."),
						indicator: result.success ? "green" : "red",
					});
				});
			};

			if (frm.is_new()) {
				test(frm.doc.password);
				return;
			}

			const dialog = new frappe.ui.Dialog({
				title: __("Test SQL Server Connection"),
				fields: [{
					fieldname: "password_override",
					fieldtype: "Password",
					label: __("Password override (optional)"),
					description: __("Leave blank to use the saved password."),
				}],
				primary_action_label: __("Test Connection"),
				primary_action(values) {
					dialog.hide();
					test(values.password_override || "");
				},
			});
			dialog.show();
		}, __("Actions"));
	},
});
