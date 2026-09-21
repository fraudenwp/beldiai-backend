"""add spam_tfidf to classifiername enum

Revision ID: 75d242a68daa
Revises: 9c50eeb32f35
Create Date: 2026-09-14 21:16:06.868696

ClassifierName.SPAM_TFIDF was added to the Python enum in the spam-detection
integration commit, but that commit shipped no migration for it -- it
reasoned "no migration needed" because Request.is_spam already existed,
missing that classifier_name is a native Postgres enum
(9c50eeb32f35_add_requestclassificationhistory_table.py's
`postgresql.ENUM(...)`), whose value set does not track the Python enum
automatically. The gap went uncaught by the test suite because
tests/conftest.py builds its schema via `SQLModel.metadata.create_all()`,
which regenerates the enum type from the *current* Python code every run --
never from this migration history the way a real deployment does. In any
environment actually migrated through Alembic, HybridClassificationService's
spam step (`RequestClassificationHistoryCRUD.record(classifier_name=
ClassifierName.SPAM_TFIDF, ...)`) would fail on
`invalid input value for enum classifiername: "SPAM_TFIDF"` the first time
it ran. This migration is the fix, filed as its own revision (rather than
edited into 9c50eeb32f35) because that revision may already be applied in
some environment by the time this is written, and Alembic revisions must
not be rewritten once they can have run.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "75d242a68daa"
down_revision: Union[str, None] = "9c50eeb32f35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres 12+ allows ADD VALUE inside a transaction (Alembic's default
    # per migration) as long as the new value is never *used* in that same
    # transaction -- this migration only adds it, so the ordinary
    # transactional path is safe; no autocommit_block() needed here (compare
    # migrations/helpers.py's index helpers, which need it for a different
    # reason -- CONCURRENTLY, not enum values).
    op.execute("ALTER TYPE classifiername ADD VALUE IF NOT EXISTS 'SPAM_TFIDF'")


def downgrade() -> None:
    # Postgres has no DROP VALUE for enum types -- removing one requires
    # recreating the type and remapping every column that uses it, which is
    # only safe to do knowing whether any row already has classifier_name=
    # 'SPAM_TFIDF' (recreating out from under existing data would either
    # fail or silently need a row-rewrite policy this migration cannot
    # decide on its own). Left as a no-op rather than a destructive guess;
    # a downgrade past this point leaves the value in place, which is
    # harmless -- an unused enum member, not a correctness problem.
    pass
