import frappe
from frappe.model.document import Document


DRIVERS = {"ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server"}


class RFIDSQLAccount(Document):
    def validate(self):
        if self.driver not in DRIVERS:
            frappe.throw("Chỉ hỗ trợ ODBC Driver 17 hoặc 18 for SQL Server.", frappe.ValidationError)
        if not all((self.server, self.database, self.username)):
            frappe.throw("Cần nhập Server, Database và Username.", frappe.ValidationError)
