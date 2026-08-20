"""Index helpers for revisions.

A plain `CREATE INDEX` holds a lock that blocks writes to the table for the
whole build, and it scans the table while holding it. On a large, busy table
that stalls request handlers and spikes CPU for the length of the deploy.
`CONCURRENTLY` trades a second table pass for a build that lets writes through.

Postgres refuses `CONCURRENTLY` inside a transaction, so each call runs in
Alembic's `autocommit_block()`. That commits whatever the revision has done so
far — meaning a later failure in the same revision will not roll the earlier
statements back. Put index work at the end of a revision.

Caveat worth knowing: a concurrent build that fails leaves an *invalid* index
behind, and it still counts as existing. `if_not_exists` will then skip the
rebuild, so drop the invalid index by hand before re-running.

Names are passed through `op.f()`, which marks them final (no naming
convention re-applied) and lets SQLAlchemy shorten anything over Postgres'
63-character identifier limit instead of raising. A plain string would be
rejected outright once the table and column names get long enough.
"""

from typing import Optional, Sequence

from alembic import op


def create_index_concurrently(
    index_name: str,
    table_name: str,
    columns: Sequence[str],
    *,
    unique: bool = False,
    **kwargs,
) -> None:
    """Build an index without locking `table_name` against writes."""
    with op.get_context().autocommit_block():
        op.create_index(
            op.f(index_name),
            table_name,
            list(columns),
            unique=unique,
            postgresql_concurrently=True,
            if_not_exists=True,
            **kwargs,
        )


def drop_index_concurrently(
    index_name: str,
    *,
    table_name: Optional[str] = None,
    **kwargs,
) -> None:
    """Drop an index without locking `table_name` against writes."""
    with op.get_context().autocommit_block():
        op.drop_index(
            op.f(index_name),
            table_name=table_name,
            postgresql_concurrently=True,
            if_exists=True,
            **kwargs,
        )
