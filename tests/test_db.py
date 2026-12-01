import io

from alembic import command

from gazette.db import config_alembic, url_sqlalchemy


def test_url_sqlalchemy():
    # psycopg veut postgresql:// ; SQLAlchemy (Alembic) veut savoir quel pilote utiliser
    assert url_sqlalchemy("postgresql://g:g@postgres:5432/gazette") == (
        "postgresql+psycopg://g:g@postgres:5432/gazette"
    )
    assert url_sqlalchemy("postgresql+psycopg://g@h/d") == "postgresql+psycopg://g@h/d"


def _sql_hors_ligne(commande, revisions: str) -> str:
    """Mode « hors ligne » d'Alembic : il écrit le SQL au lieu de l'exécuter, sans base."""
    buffer = io.StringIO()
    cfg = config_alembic("postgresql://g:g@localhost/gazette", output_buffer=buffer)
    commande(cfg, revisions, sql=True)
    return buffer.getvalue()


def test_migrations_montee():
    sql = _sql_hors_ligne(command.upgrade, "head")

    assert "CREATE TABLE sources" in sql
    for colonne in [
        "nom",
        "type",
        "url_flux",
        "actif",
        "derniere_reussite",
        "echecs_consecutifs",
        "etag",
        "last_modified",
        "derniere_erreur",
    ]:
        assert colonne in sql
    assert "DROP TABLE IF EXISTS articles" in sql
    # Alembic note la version atteinte dans sa propre table
    assert "INSERT INTO alembic_version (version_num) VALUES ('0001')" in sql
    assert "UPDATE alembic_version SET version_num='0002'" in sql


def test_migrations_descente():
    sql = _sql_hors_ligne(command.downgrade, "head:base")

    assert "CREATE TABLE IF NOT EXISTS articles" in sql  # 0002 défaite : la table TD 2 revient
    assert "DROP TABLE articles_propres" in sql  # 0003 défaite
    assert "DROP TABLE embeddings" in sql  # 0004 défaite
    assert "DROP TABLE sources" in sql


def test_migration_0003_montee():
    sql = _sql_hors_ligne(command.upgrade, "head")

    for table in ["articles_propres", "rejets", "controles"]:
        assert f"CREATE TABLE {table}" in sql
    for colonne in ["recupere_le", "traite_le", "doublon_de", "date_estimee", "chemin_brut"]:
        assert colonne in sql
    assert "UPDATE alembic_version SET version_num='0003'" in sql


def test_migration_0004_montee():
    sql = _sql_hors_ligne(command.upgrade, "head")

    for table in ["embeddings", "regroupements", "themes", "articles_themes"]:
        assert f"CREATE TABLE {table}" in sql
    # vecteurs et affectations partent avec leur article (et les thèmes avec leur run)
    assert sql.count("ON DELETE CASCADE") >= 2
    assert "mots_cles TEXT[]" in sql
    assert "vecteur REAL[] NOT NULL" in sql
    assert "UPDATE alembic_version SET version_num='0004'" in sql


def test_migration_0006_montee():
    sql = _sql_hors_ligne(command.upgrade, "head")

    for table in ["versions_modele", "historique_versions", "evaluations", "relectures"]:
        assert f"CREATE TABLE {table}" in sql
    # au plus une version en service : index unique partiel
    assert "WHERE statut = 'production'" in sql
    assert "ALTER TABLE regroupements ADD COLUMN version INTEGER" in sql
    assert "UPDATE alembic_version SET version_num='0006'" in sql


def test_migration_0006_descente():
    sql = _sql_hors_ligne(command.downgrade, "head:0005")

    assert "DROP TABLE versions_modele" in sql
    assert "ALTER TABLE regroupements DROP COLUMN version" in sql
