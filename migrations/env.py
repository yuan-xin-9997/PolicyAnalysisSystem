from __future__ import annotations

import os
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from policy_analysis.ai import models as ai_models
from policy_analysis.analysis import models as analysis_models
from policy_analysis.auth import models as auth_models
from policy_analysis.core.database import Base, build_engine
from policy_analysis.core.settings import load_settings
from policy_analysis.policies import models as policy_models
from policy_analysis.sources import models as source_models
from policy_analysis.tasks import models as task_models

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

del ai_models, analysis_models, auth_models, policy_models, source_models, task_models
target_metadata = Base.metadata
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _database_path() -> Path:
    database_path = config.attributes.get("database_path")
    if database_path is not None:
        if not isinstance(database_path, Path):
            raise TypeError("Alembic database_path attribute must be a pathlib.Path")
        return database_path.resolve()
    settings = load_settings(
        PROJECT_ROOT / "src/config/app.json",
        PROJECT_ROOT,
        os.environ,
    )
    return settings.database.path


def run_migrations_offline() -> None:
    database_path = _database_path()
    context.configure(
        url=f"sqlite+pysqlite:///{database_path}",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = build_engine(_database_path())
    try:
        with engine.connect() as connection:
            # SQLite 的批量迁移（``batch_alter_table``）靠「建新表 → 拷贝 → 删旧表
            # → 改名」实现；只要外部表还带指向旧表的外键，``DROP TABLE`` 就会因
            # ``PRAGMA foreign_keys=ON`` 直接失败。约束在迁移过程中不可能被破坏，
            # 因此迁移期间关闭外键检查，结束后恢复。
            sqlite = connection.dialect.name == "sqlite"
            # 直接用 DBAPI 连接执行 PRAGMA：走 SQLAlchemy 会在迁移事务之外再开一个
            # 事务，导致迁移的提交被回滚。
            raw = connection.connection.dbapi_connection if sqlite else None
            if raw is not None:
                raw.execute("PRAGMA foreign_keys=OFF")
            try:
                context.configure(connection=connection, target_metadata=target_metadata)

                with context.begin_transaction():
                    context.run_migrations()
            finally:
                if raw is not None:
                    raw.execute("PRAGMA foreign_keys=ON")
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
