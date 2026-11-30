"""Table sources : la liste des flux et l'état de leur collecte.

Révision : 0001
Précédente : aucune
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sources",
        # recopiées de sources.csv à chaque passage
        sa.Column("nom", sa.Text, primary_key=True),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("url_flux", sa.Text, nullable=False),
        sa.Column("actif", sa.Boolean, nullable=False, server_default=sa.true()),
        # tenues par le collecteur
        sa.Column("derniere_reussite", sa.DateTime(timezone=True)),
        sa.Column("echecs_consecutifs", sa.Integer, nullable=False, server_default="0"),
        sa.Column("etag", sa.Text),
        sa.Column("last_modified", sa.Text),
        sa.Column("derniere_erreur", sa.Text),
    )


def downgrade() -> None:
    op.drop_table("sources")
