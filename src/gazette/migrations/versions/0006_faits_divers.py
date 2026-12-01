"""TD 5 : faits divers, avec leur commune et leur département (pour le frontend).

Révision : 0006
Précédente : 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Une ligne par article propre reconnu comme fait divers (les autres n'y sont pas).
    op.create_table(
        "faits_divers",
        sa.Column(
            "article_id",
            sa.Text,
            sa.ForeignKey("articles_propres.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("signal", sa.Text, nullable=False),  # « rubrique:Faits divers », « mot:… »
        sa.Column("commune", sa.Text),  # NULL : seulement le département, ou aucun lieu trouvé
        sa.Column("code_insee", sa.Text),
        sa.Column("departement", sa.Text),  # code : « 31 », « 2A »
        sa.Column(
            "repere_le", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    # les deux filtres du frontend
    op.create_index("faits_divers_code_insee_idx", "faits_divers", ["code_insee"])
    op.create_index("faits_divers_departement_idx", "faits_divers", ["departement"])


def downgrade() -> None:
    op.drop_table("faits_divers")
