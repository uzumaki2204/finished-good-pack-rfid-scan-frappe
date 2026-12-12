frappe.listview_settings["RFID Scan Detail"] = {
  hide_name_column: true,
  onload(listview) {
    const hasSession = (listview.filters || []).some((filter) => {
      const parts = filter.length === 4 ? filter.slice(1) : filter;
      return parts[0] === "session" && parts[1] === "=" && Boolean(parts[2]);
    });
    if (!hasSession) {
      frappe.show_alert({ message: __("rfid.list.select_session"), indicator: "blue" }, 8);
    }
  },
};
