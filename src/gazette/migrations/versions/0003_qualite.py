"""TD 4 : articles_propres, rejets et controles.

Révision : 0003
Précédente : 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    # Ce qu'on a le droit de republier, rien de plus : pas de payload, pas d'auteur.
    op.create_table(
        "articles_propres",
        sa.Column("id", sa.Text, primary_key=True),  # = id du fichier brut (traçabilité)
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("lien", sa.Text, nullable=False),
        sa.Column("titre", sa.Text, nullable=False),
        sa.Column("extrait", sa.Text, nullable=False),
        sa.Column("publie_le", TS, nullable=False),
        sa.Column("date_estimee", sa.Boolean, nullable=False),
        sa.Column("rubrique", sa.Text),
        sa.Column("chemin_brut", sa.Text, nullable=False),
        sa.Column("recupere_le", TS, nullable=False),
        sa.Column("traite_le", TS, nullable=False),
    )
    op.create_index("articles_propres_publie_le_idx", "articles_propres", ["publie_le"])
    op.create_index("articles_propres_recupere_le_idx", "articles_propres", ["recupere_le"])
    op.create_index("articles_propres_source_idx", "articles_propres", ["source"])

    op.create_table(
        "rejets",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("lien", sa.Text, nullable=False),
        sa.Column("titre", sa.Text, nullable=False),
        sa.Column("publie_le", TS, nullable=False),
        sa.Column("regle", sa.Text, nullable=False),
        sa.Column("detail", sa.Text),
        sa.Column("doublon_de", sa.Text),  # id de l'article gardé, pour R10 et R11
        sa.Column("chemin_brut", sa.Text, nullable=False),
        sa.Column("recupere_le", TS, nullable=False),
        sa.Column("traite_le", TS, nullable=False),
    )
    op.create_index("rejets_recupere_le_idx", "rejets", ["recupere_le"])
    op.create_index("rejets_traite_le_idx", "rejets", ["traite_le"])
    op.create_index("rejets_regle_idx", "rejets", ["regle"])

    # L'historique des contrôles : sert aussi à n'alerter que sur un changement d'état
    op.create_table(
        "controles",
        sa.Column("passage", TS, primary_key=True),
        sa.Column("controle", sa.Text, primary_key=True),
        sa.Column("ok", sa.Boolean, nullable=False),
        sa.Column("valeur", sa.Float),
        sa.Column("seuil", sa.Float),
        sa.Column("message", sa.Text),
    )


def downgrade() -> None:
    op.drop_table("controles")
    op.drop_table("rejets")
    op.drop_table("articles_propres")
