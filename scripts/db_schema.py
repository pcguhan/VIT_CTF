"""
Idempotent startup schema helpers for use in a Flask application context.
"""
import logging
from sqlalchemy import BigInteger, LargeBinary, case, cast, func, inspect, select, text, update
from sqlalchemy.schema import CreateColumn
from models import db
from models.settings import DockerSettings
from models.user import User

logger = logging.getLogger(__name__)


def ensure_user_profile_schema():
    """Add profile fields and the case-insensitive unique name index to existing users."""
    table = User.__table__
    with db.engine.begin() as conn:
        columns = {column['name'] for column in inspect(conn).get_columns(table.name)}
        for name in ('display_name', 'avatar_filename'):
            if name not in columns:
                definition = CreateColumn(table.c[name]).compile(dialect=conn.dialect)
                conn.execute(text(f'ALTER TABLE users ADD COLUMN {definition}'))
        index = next(index for index in table.indexes if index.columns.keys() == ['display_name'])
        index.create(conn, checkfirst=True)


def normalize_challenge_categories(conn):
    """Convert legacy topic labels while preserving explicit Web/Local choices."""
    from models.challenge import Challenge
    from models.file import ChallengeFile

    challenges = Challenge.__table__
    category = challenges.c.category
    files = ChallengeFile.__table__
    name = func.lower(files.c.original_filename)
    vm_file = select(files.c.id).where(
        files.c.challenge_id == challenges.c.id,
        name.endswith('.iso') | name.endswith('.ova'),
    ).exists()
    label = func.lower(func.trim(category))
    new_category = case(
        (label == 'local', 'Local'),
        (challenges.c.docker_enabled.is_(True), 'Web'),
        (vm_file, 'Local'),
        (label == 'web', 'Web'),
        else_='Local',
    )
    # MariaDB's default collation considers 'web' and 'Web' equal.
    conn.execute(update(challenges).where(
        cast(category, LargeBinary).notin_([b'Web', b'Local'])
    ).values(category=new_category, updated_at=challenges.c.updated_at))


def ensure_docker_schema():
    """Ensure required docker-related columns and default DockerSettings exist.

    Must be called inside a Flask application context.
    """
    alter_statements = [
        # Use MySQL 8+ syntax where available; errors will be caught and ignored
        "ALTER TABLE docker_settings ADD COLUMN IF NOT EXISTS max_cpu_percent FLOAT DEFAULT 50.0;",
        "ALTER TABLE docker_settings ADD COLUMN IF NOT EXISTS max_memory_mb INT DEFAULT 128;",
        "ALTER TABLE docker_settings ADD COLUMN IF NOT EXISTS auto_cleanup_expired BOOLEAN DEFAULT TRUE;",
        "ALTER TABLE docker_settings ADD COLUMN IF NOT EXISTS cleanup_interval_minutes INT DEFAULT 5;",
        "ALTER TABLE docker_settings ADD COLUMN IF NOT EXISTS max_concurrent_containers INT DEFAULT 50;",
        # container_instances dynamic flag storage
        "ALTER TABLE container_instances ADD COLUMN IF NOT EXISTS dynamic_flag VARCHAR(512) DEFAULT NULL;",
        # challenges table: admin-configured in-container flag path
        "ALTER TABLE challenges ADD COLUMN IF NOT EXISTS docker_flag_path VARCHAR(256) DEFAULT NULL;",
        # users table: add last_ip_address tracking
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_ip_address VARCHAR(45) DEFAULT NULL;",
    ]
    
    db.create_all()
    from models.container import ContainerInstance
    with db.engine.begin() as conn:
        for index in ContainerInstance.__table__.indexes:
            if index.columns.keys() == ['status']:
                index.create(conn, checkfirst=True)
    with db.engine.begin() as conn:
        normalize_challenge_categories(conn)
    # Existing MariaDB installations used a signed 32-bit byte count.
    if db.engine.dialect.name in ('mysql', 'mariadb'):
        with db.engine.begin() as conn:
            columns = inspect(conn).get_columns('challenge_files')
            if any(c['name'] == 'file_size' and not isinstance(c['type'], BigInteger)
                   for c in columns):
                conn.execute(text('ALTER TABLE challenge_files MODIFY COLUMN file_size BIGINT NULL'))
    ensure_user_profile_schema()

    from scripts.individual_schema import ensure_individual_schema
    ensure_individual_schema()

    with db.engine.connect() as conn:
        # Idempotent column additions for existing tables
        for stmt in alter_statements:
            try:
                conn.execute(text(stmt))
                conn.commit()
            except Exception as exc:
                logger.debug("audit schema: ALTER TABLE skipped (%s)", exc)

    # Ensure a default DockerSettings row exists and fill any missing defaults
    cfg = DockerSettings.query.first()
    if not cfg:
        cfg = DockerSettings(
            hostname='',
            tls_enabled=False,
            allowed_repositories='ctf-*',
            max_containers_per_user=1,
            container_lifetime_minutes=15,
            port_range_start=30000,
            port_range_end=50000,
            max_cpu_percent=50.0,
            max_memory_mb=128,
            revert_cooldown_minutes=5,
            auto_cleanup_on_solve=True,
            auto_cleanup_expired=True,
            cleanup_interval_minutes=5,
            cleanup_stale_containers=True,
            stale_container_hours=2,
            max_concurrent_containers=50
        )
        db.session.add(cfg)
        db.session.commit()
    else:
        changed = False
        if not hasattr(cfg, 'max_cpu_percent') or cfg.max_cpu_percent is None:
            cfg.max_cpu_percent = 50.0
            changed = True
        if not hasattr(cfg, 'max_memory_mb') or cfg.max_memory_mb is None:
            cfg.max_memory_mb = 128
            changed = True
        if not hasattr(cfg, 'auto_cleanup_expired') or cfg.auto_cleanup_expired is None:
            cfg.auto_cleanup_expired = True
            changed = True
        if not hasattr(cfg, 'cleanup_interval_minutes') or cfg.cleanup_interval_minutes is None:
            cfg.cleanup_interval_minutes = 5
            changed = True
        if not hasattr(cfg, 'max_concurrent_containers') or cfg.max_concurrent_containers is None:
            cfg.max_concurrent_containers = 50
            changed = True
        if changed:
            db.session.commit()

