"""TD 5 : arbre des faits divers dans `themes` (Faits divers > département > commune).

Révision : 0007
Précédente : 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # « sujet » (BERTopic) ; « faits_divers » (racine), « departement », « commune »,
    # « lieu_inconnu » (arbre des faits divers). Les thèmes existants sont des sujets.
    op.add_column("themes", sa.Column("type", sa.Text, nullable=False, server_default="sujet"))
    op.add_column(
        "themes",
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("themes.id", ondelete="CASCADE")),
    )
    op.add_column("themes", sa.Column("departement", sa.Text))
    op.add_column("themes", sa.Column("code_insee", sa.Text))
    op.create_index("themes_parent_id_idx", "themes", ["parent_id"])


def downgrade() -> None:
    op.drop_index("themes_parent_id_idx", "themes")
    for colonne in ("code_insee", "departement", "parent_id", "type"):
        op.drop_column("themes", colonne)
