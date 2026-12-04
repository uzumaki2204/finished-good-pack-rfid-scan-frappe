import frappe

from finished_good_pack_rfid_scan import sql_source


@frappe.whitelist(methods=["POST"])
def test_connection(server: str, database: str, username: str, password: str = "",
                    driver: str = "ODBC Driver 18 for SQL Server", trust_server_certificate: int = 0,
                    name: str = ""):
    return sql_source.test_connection(
        server=server,
        database=database,
        username=username,
        password=password,
        driver=driver,
        trust_server_certificate=trust_server_certificate,
        name=name,
    )
