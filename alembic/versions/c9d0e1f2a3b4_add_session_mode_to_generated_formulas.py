"""add generated_formulas.session_mode

Parcours choisi pour la session (guided / discovery / free / reception), jusqu'ici gardé
seulement dans les métadonnées Redis. Sert aux analytics. NULL pour l'historique.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("generated_formulas", sa.Column("session_mode", sa.String(20), nullable=True))
    op.create_index("ix_generated_formulas_session_mode", "generated_formulas", ["session_mode"])


def downgrade() -> None:
    op.drop_index("ix_generated_formulas_session_mode", table_name="generated_formulas")
    op.drop_column("generated_formulas", "session_mode")
