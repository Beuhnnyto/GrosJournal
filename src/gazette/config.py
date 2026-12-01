"""Configuration lue dans l'environnement (voir .env.example)."""

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_USER_AGENT = "GrosJournal/0.1 (+https://github.com/Beuhnnyto/GrosJournal)"


@dataclass(frozen=True)
class Settings:
    database_url: str
    sources_path: Path
    data_dir: Path
    user_agent: str
    http_timeout: float
    # TD 4
    regles_path: Path = Path("regles.toml")
    rapports_dir: Path = Path("rapports")
    discord_webhook_url: str | None = None  # secret : dans .env, jamais dans le dépôt
    # TD 5
    clustering_path: Path = Path("config/clustering.yaml")
    mlflow_tracking_uri: str | None = None  # sans serveur MLflow, pas de thèmes (non tracés)
    git_commit: str = "inconnu"  # commit de l'image, posé au build (tag des runs)
    evaluation_path: Path = Path("config/evaluation.yaml")  # seuils et dérive (TD 6)
    # d'où viennent les nouvelles versions de clustering.yaml : None = le fichier monté
    # (développement) ; « github:proprio/depot@branche » sur le serveur (TD 6)
    config_depuis: str | None = None
    # règles des faits divers ; communes.csv et departements.csv sont dans le même dossier
    faits_divers_path: Path = Path("config/faits_divers.yaml")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get(
                "DATABASE_URL", "postgresql://gazette:gazette@localhost:5432/gazette"
            ),
            sources_path=Path(os.environ.get("SOURCES_PATH", "sources.csv")),
            data_dir=Path(os.environ.get("DATA_DIR", "data")),
            user_agent=os.environ.get("USER_AGENT", DEFAULT_USER_AGENT),
            http_timeout=float(os.environ.get("HTTP_TIMEOUT", "20")),
            regles_path=Path(os.environ.get("REGLES_PATH", "regles.toml")),
            rapports_dir=Path(os.environ.get("RAPPORTS_DIR", "rapports")),
            discord_webhook_url=os.environ.get("DISCORD_WEBHOOK_URL") or None,
            clustering_path=Path(os.environ.get("CLUSTERING_PATH", "config/clustering.yaml")),
            mlflow_tracking_uri=os.environ.get("MLFLOW_TRACKING_URI") or None,
            git_commit=os.environ.get("GIT_COMMIT") or "inconnu",
            evaluation_path=Path(os.environ.get("EVALUATION_PATH", "config/evaluation.yaml")),
            config_depuis=os.environ.get("CONFIG_DEPUIS") or None,
            faits_divers_path=Path(os.environ.get("FAITS_DIVERS_PATH", "config/faits_divers.yaml")),
        )
