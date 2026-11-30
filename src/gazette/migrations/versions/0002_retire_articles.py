"""Retire la table articles du TD 2 : au TD 3, les articles bruts vivent en fichiers.

Révision : 0002
Précédente : 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # IF EXISTS : une base créée après le TD 2 n'a jamais eu cette table
    op.execute("DROP TABLE IF EXISTS articles")


def downgrade() -> None:
    # Recrée le schéma du TD 2 (vide : les lignes supprimées ne reviennent pas)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS articles (
            id           text PRIMARY KEY,
            source       text NOT NULL,
            source_type  text NOT NULL,
            region       text NOT NULL,
            title        text NOT NULL,
            summary      text NOT NULL DEFAULT '',
            url          text NOT NULL,
            published_at timestamptz,
            fetched_at   timestamptz NOT NULL,
            inserted_at  timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS articles_published_at_idx ON articles (published_at);
        CREATE INDEX IF NOT EXISTS articles_source_idx ON articles (source);
        """
    )
