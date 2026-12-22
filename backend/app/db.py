import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

# Automatically load backend/.env when running locally (existing env vars take precedence)
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./twiggy.db")

is_sqlite = DATABASE_URL.startswith("sqlite")

if is_sqlite and DATABASE_URL != "sqlite:///:memory:":
    raw_path = DATABASE_URL.removeprefix("sqlite:///")
    if raw_path and raw_path != ":memory:":
        db_file = Path(raw_path)
        try:
            db_file.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Let SQLAlchemy raise a clear error on connect if the path is not writable
            pass

connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if DATABASE_URL != "sqlite:///:memory:":
                cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def ensure_schema():
    """Create missing tables and add any newly introduced columns on SQLite safely."""
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    migrations = {
        "users": [
            ("created_at", "TIMESTAMP"),
        ],
        "restaurants": [
            ("price_range", "VARCHAR(16) DEFAULT '₹₹'"),
        ],
        "dishes": [
            ("is_vegan", "BOOLEAN DEFAULT 0"),
            ("allergens_known", "BOOLEAN DEFAULT 1"),
            ("is_available", "BOOLEAN DEFAULT 1"),
        ],
        "confirmations": [
            ("subtotal", "FLOAT DEFAULT 0"),
            ("tax", "FLOAT DEFAULT 0"),
            ("delivery_fee", "FLOAT DEFAULT 0"),
            ("total", "FLOAT DEFAULT 0"),
            ("requires_high_value_confirm", "BOOLEAN DEFAULT 0"),
            ("created_at", "TIMESTAMP"),
        ],
        "orders": [
            ("subtotal", "FLOAT DEFAULT 0"),
            ("tax", "FLOAT DEFAULT 0"),
            ("delivery_fee", "FLOAT DEFAULT 0"),
            ("delivery_address", "VARCHAR(500) DEFAULT ''"),
            ("updated_at", "TIMESTAMP"),
        ],
    }
    with engine.begin() as conn:
        for table, cols in migrations.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for col_name, col_type in cols:
                if col_name not in existing:
                    if engine.dialect.name == "postgresql" and "BOOLEAN DEFAULT 0" in col_type:
                        col_type = col_type.replace("0", "FALSE")
                    elif engine.dialect.name == "postgresql" and "BOOLEAN DEFAULT 1" in col_type:
                        col_type = col_type.replace("1", "TRUE")
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
