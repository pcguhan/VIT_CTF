"""Serialize SQL values with the database driver's SQL-mode-aware escaping."""


def dump_value(connection, value):
    if value is None:
        return 'NULL'
    if isinstance(value, (int, float)):
        from pymysql.converters import escape_item
        return escape_item(value, 'utf8mb4')
    return connection.escape(value)
