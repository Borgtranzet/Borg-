from app.database import normalize_database_url


def test_normalize_render_postgres_url():
    assert normalize_database_url(
        "postgres://user:pass@host:5432/borj"
    ) == "postgresql+psycopg://user:pass@host:5432/borj"


def test_normalize_postgresql_url():
    assert normalize_database_url(
        "postgresql://user:pass@host:5432/borj"
    ) == "postgresql+psycopg://user:pass@host:5432/borj"


def test_leave_sqlite_url_unchanged():
    assert normalize_database_url("sqlite:///./borj.db") == "sqlite:///./borj.db"
