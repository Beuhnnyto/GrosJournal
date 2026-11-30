"""Point d'entrée d'Alembic : comment se connecter à la base pour appliquer les migrations.

On n'utilise pas de modèles SQLAlchemy (pas d'autogénération) : chaque migration est écrite à
la main dans versions/.
"""

import os

from alembic import context
from sqlalchemy import create_engine

from gazette.db import url_sqlalchemy

config = context.config
# URL : celle de gazette.db.config_alembic, sinon DATABASE_URL (alembic en ligne de commande)
url = config.get_main_option("sqlalchemy.url") or url_sqlalchemy(
    os.environ.get("DATABASE_URL", "postgresql://gazette:gazette@localhost:5432/gazette")
)

if context.is_offline_mode():
    # alembic upgrade --sql : écrit le SQL sans se connecter
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
