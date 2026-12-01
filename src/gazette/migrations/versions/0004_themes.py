"""TD 5 : embeddings (cache des vecteurs), regroupements, themes, articles_themes.

Révision : 0004
Précédente : 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def article() -> sa.ForeignKey:
    return sa.ForeignKey("articles_propres.id", ondelete="CASCADE")


def run() -> sa.ForeignKey:
    return sa.ForeignKey("regroupements.run_id", ondelete="CASCADE")


def upgrade() -> None:
    # Un vecteur par article ET par modèle : changer de modèle ne mélange jamais les deux.
    op.create_table(
        "embeddings",
        sa.Column("article_id", sa.Text, article(), primary_key=True),
        sa.Column("modele", sa.Text, primary_key=True),  # nom@révision
        sa.Column("vecteur", postgresql.ARRAY(sa.REAL), nullable=False),
        sa.Column("calcule_le", TS, nullable=False, server_default=sa.func.now()),
    )

    # Un run de regroupement = un run MLflow (même identifiant).
    op.create_table(
        "regroupements",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("jour", sa.Date, nullable=False),  # date de Paris : « le run du jour »
        sa.Column("fenetre_debut", TS, nullable=False),
        sa.Column("fenetre_fin", TS, nullable=False),
        sa.Column("nb_articles", sa.Integer, nullable=False),
        sa.Column("hash_entree", sa.Text, nullable=False),
        sa.Column("nb_themes", sa.Integer, nullable=False),
        sa.Column("part_bruit", sa.REAL, nullable=False),
        sa.Column("cree_le", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("regroupements_jour_idx", "regroupements", ["jour"])

    op.create_table(
        "themes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.Text, run(), nullable=False),
        sa.Column("numero", sa.Integer, nullable=False),  # numéro BERTopic, 0 = le plus gros
        sa.Column("nom", sa.Text, nullable=False),
        sa.Column("mots_cles", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("taille", sa.Integer, nullable=False),
    )
    op.create_index("themes_run_id_idx", "themes", ["run_id"])

    # Tous les articles vus par le run, bruit compris (theme_id NULL).
    op.create_table(
        "articles_themes",
        sa.Column("run_id", sa.Text, run(), primary_key=True),
        sa.Column("article_id", sa.Text, article(), primary_key=True),
        sa.Column("theme_id", sa.Integer, sa.ForeignKey("themes.id", ondelete="CASCADE")),
        sa.Column("probabilite", sa.REAL, nullable=False),
    )
    op.create_index("articles_themes_theme_id_idx", "articles_themes", ["theme_id"])


def downgrade() -> None:
    op.drop_table("articles_themes")
    op.drop_table("themes")
    op.drop_table("regroupements")
    op.drop_table("embeddings")
