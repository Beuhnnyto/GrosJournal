"""TD 5 : version du modèle BERTopic (registre MLflow) de chaque regroupement.

Révision : 0005
Précédente : 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL pour les runs d'avant le registre
    op.add_column("regroupements", sa.Column("version_modele", sa.Text))


def downgrade() -> None:
    op.drop_column("regroupements", "version_modele")
