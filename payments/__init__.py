import os

if os.environ.get("USE_MYSQL", "False").lower() in ("true", "1", "yes"):
    import pymysql

    pymysql.install_as_MySQLdb()
