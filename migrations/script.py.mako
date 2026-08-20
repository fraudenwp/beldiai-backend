"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}

"""

# Autogenerate emits bare op.create_index/op.drop_index. Swap every one of them
# for the concurrent wrappers below before committing: a plain CREATE INDEX
# locks the table against writes for the whole build. See migrations/helpers.py.

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

from migrations.helpers import create_index_concurrently, drop_index_concurrently
${imports if imports else ""}
# revision identifiers, used by Alembic.
revision: str = ${repr(up_revision)}
down_revision: Union[str, None] = ${repr(down_revision)}
branch_labels: Union[str, Sequence[str], None] = ${repr(branch_labels)}
depends_on: Union[str, Sequence[str], None] = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
