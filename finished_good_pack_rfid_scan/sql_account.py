import frappe

from finished_good_pack_rfid_scan import sql_source


@frappe.whitelist(methods=["POST"])
def test_connection(server, database, username, password, driver="ODBC Driver 18 for SQL Server",
                    trust_server_certificate=0):
    return sql_source.test_connection(
        server=server,
        database=database,
        username=username,
        password=password,
        driver=driver,
        trust_server_certificate=trust_server_certificate,
    )
