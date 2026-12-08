import psycopg

CONNECT_TIMEOUT_SECONDS = 3


def ping(database_url: str) -> None:
    """Run a trivial query. Raises psycopg.Error if the database is unreachable."""
    with psycopg.connect(database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS) as connection:
        connection.execute("SELECT 1")
