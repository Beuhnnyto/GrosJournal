"""TD 5-6 : arbre des faits divers dans `themes` (Faits divers > département).

Révision : 0008
Précédente : 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # « sujet » (BERTopic) ; arbre des faits divers : « faits_divers » (racine), « departement »,
    # « autres » (départements sous le minimum et lieux inconnus). Les thèmes existants : sujets.
    op.add_column("themes", sa.Column("type", sa.Text, nullable=False, server_default="sujet"))
    op.add_column(
        "themes",
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("themes.id", ondelete="CASCADE")),
    )
    op.add_column("themes", sa.Column("departement", sa.Text))
    op.create_index("themes_parent_id_idx", "themes", ["parent_id"])


def downgrade() -> None:
    op.drop_index("themes_parent_id_idx", "themes")
    for colonne in ("departement", "parent_id", "type"):
        op.drop_column("themes", colonne)
