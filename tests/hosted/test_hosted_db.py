"""The hand-written migration and the models name the same things."""

from __future__ import annotations

import inspect as pyinspect

from sqlalchemy import inspect
from sqlmodel import SQLModel

from rambass.hosted.db import models


def test_the_migration_and_the_models_agree(engine):
    found = inspect(engine)
    ours = [m for _n, m in pyinspect.getmembers(models, pyinspect.isclass)
            if issubclass(m, SQLModel) and hasattr(m, "__table__")]
    assert len(ours) == 11
    for model in ours:
        table = model.__table__
        columns = {c["name"]: c for c in found.get_columns(table.name)}
        assert set(columns) == {c.name for c in table.columns}, table.name
        for column in table.columns:
            if not column.primary_key:
                assert columns[column.name]["nullable"] == column.nullable, column


def test_migrating_twice_is_fine(engine):
    from rambass.hosted.db.session import migrate

    migrate(engine)
