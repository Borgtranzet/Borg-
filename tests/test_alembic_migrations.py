from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_fresh_database_upgrades_to_baseline(tmp_path):
    database_file = tmp_path / "borj-migration-test.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_file}")

    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{database_file}")
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert "alembic_version" in tables
        assert "cards" in tables
        assert "center_wallet_accounts" in tables
        assert "center_funding_requests" in tables
        card_columns = {column["name"] for column in inspector.get_columns("cards")}
        assert "card_number" in card_columns
    finally:
        engine.dispose()



def test_revision_template_renders_valid_python():
    from pathlib import Path
    import ast

    from mako.template import Template

    template_path = Path(__file__).resolve().parents[1] / "migrations" / "script.py.mako"
    rendered = Template(filename=str(template_path)).render(
        message="template test",
        up_revision="test_revision",
        down_revision=None,
        create_date="2026-12-24 00:00:00",
        imports="",
        branch_labels=None,
        depends_on=None,
        upgrades="pass",
        downgrades="pass",
    )
    ast.parse(rendered)
