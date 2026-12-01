"""TD 6 : registre des versions (versions_modele, historique_versions), évaluations, relectures.

Une « version » = un jeu de paramètres de regroupement (clustering.yaml + modèle de vecteurs),
reconnu par son empreinte. Le pipeline lit la version en production avant chaque run.

Révision : 0006
Précédente : 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
STATUTS = "statut IN ('candidat', 'production', 'retiree')"
VERDICTS = "verdict IN ('accepte', 'revue', 'recale')"


def version() -> sa.ForeignKey:
    return sa.ForeignKey("versions_modele.version")


def upgrade() -> None:
    op.create_table(
        "versions_modele",
        sa.Column("version", sa.Integer, primary_key=True),
        sa.Column("empreinte", sa.Text, nullable=False, unique=True),  # sha256 du YAML
        sa.Column("parametres", postgresql.JSONB, nullable=False),  # le YAML analysé
        sa.Column("yaml", sa.Text, nullable=False),  # le fichier tel quel
        sa.Column("statut", sa.Text, nullable=False),
        sa.Column("origine", sa.Text, nullable=False),  # main@<sha> | fichier local | cli
        sa.Column("commit", sa.Text),
        sa.Column("auteur", sa.Text),
        sa.Column("cree_le", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("promue_le", TS),
        sa.Column("par_qui", sa.Text),
        sa.CheckConstraint(STATUTS, name="versions_modele_statut_check"),
    )
    # au plus une version en service, garanti par la base et pas seulement par le code
    op.create_index(
        "versions_modele_une_production",
        "versions_modele",
        ["statut"],
        unique=True,
        postgresql_where=sa.text("statut = 'production'"),
    )

    # chaque changement de statut, daté, avec son auteur et sa raison
    op.create_table(
        "historique_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("version", sa.Integer, version(), nullable=False),
        sa.Column("de_statut", sa.Text),
        sa.Column("a_statut", sa.Text, nullable=False),
        sa.Column("action", sa.Text, nullable=False),  # enregistree|promue|retour_arriere|retiree
        sa.Column("par_qui", sa.Text, nullable=False),
        sa.Column("raison", sa.Text),
        sa.Column("le", TS, nullable=False, server_default=sa.func.now()),
    )

    # une ligne par run évalué, recalé compris (un recalé n'a pas de ligne dans regroupements)
    op.create_table(
        "evaluations",
        sa.Column("run_id", sa.Text, primary_key=True),  # identifiant MLflow
        sa.Column("jour", sa.Date, nullable=False),
        sa.Column("version", sa.Integer, version()),
        sa.Column("verdict", sa.Text, nullable=False),
        sa.Column("raisons", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("alertes", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("metriques", postgresql.JSONB, nullable=False),
        sa.Column("evaluation_empreinte", sa.Text, nullable=False),  # sha256 d'evaluation.yaml
        # clock_timestamp() et pas now() : now() est figé pendant une transaction, et « le run le
        # plus récent du jour » doit départager deux runs écrits dans la même transaction
        sa.Column("cree_le", TS, nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint(VERDICTS, name="evaluations_verdict_check"),
    )
    op.create_index("evaluations_jour_idx", "evaluations", ["jour"])

    # gazette relire : un humain juge un échantillon d'articles du run
    op.create_table(
        "relectures",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "run_id",
            sa.Text,
            sa.ForeignKey("evaluations.run_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("article_id", sa.Text, nullable=False),
        sa.Column("theme_id", sa.Integer),  # NULL : l'article était dans le bruit
        sa.Column("reponse", sa.Text, nullable=False),
        sa.Column("par_qui", sa.Text, nullable=False),
        sa.Column("relu_le", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("reponse IN ('o', 'n', '?')", name="relectures_reponse_check"),
    )

    op.add_column("regroupements", sa.Column("version", sa.Integer, version()))


def downgrade() -> None:
    op.drop_column("regroupements", "version")
    op.drop_table("relectures")
    op.drop_table("evaluations")
    op.drop_table("historique_versions")
    op.drop_index("versions_modele_une_production", table_name="versions_modele")
    op.drop_table("versions_modele")
