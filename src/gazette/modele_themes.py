"""Le modèle BERTopic d'un run, versionné dans le registre de modèles MLflow (TD 5).

Le registre n'accepte que des « modèles MLflow », c'est-à-dire des modèles qu'il sait recharger.
Un dossier BERTopic n'en est pas un : on l'emballe dans un modèle `pyfunc` (la saveur générique de
MLflow) dont `predict` prend des textes et rend leur thème. Chaque run enregistre ainsi une
nouvelle version de `gazette-themes-bertopic` ; l'alias `en-base` désigne la version dont les
thèmes sont en base.

Ce module est chargé par MLflow au rechargement du modèle : pas d'import lourd au niveau du module.
"""

from importlib.metadata import version
from pathlib import Path

import mlflow
import mlflow.pyfunc

NOM_MODELE = "gazette-themes-bertopic"
ALIAS_EN_BASE = "en-base"  # la version dont les thèmes sont dans la table `themes`
DEPENDANCES = ["bertopic", "sentence-transformers", "torch", "scikit-learn"]


class ModeleThemes(mlflow.pyfunc.PythonModel):
    """predict(textes) → le thème de chaque texte (numéro et nom ; -1 = bruit).

    Le modèle de vecteurs n'est pas dans l'artefact (470 Mo) : il est désigné par son nom et sa
    révision figée (model_config), et téléchargé au premier `predict`.
    """

    def load_context(self, context):
        from bertopic import BERTopic

        self.bertopic = BERTopic.load(context.artifacts["bertopic"])
        self.config = context.model_config
        self.encodeur = None

    # l'annotation list[str] sert de schéma d'entrée à MLflow (il la vérifie à chaque predict)
    def predict(self, context, model_input: list[str], params=None):
        import pandas as pd

        if self.encodeur is None:
            from sentence_transformers import SentenceTransformer

            self.encodeur = SentenceTransformer(
                self.config["modele_nom"], revision=self.config["modele_revision"], device="cpu"
            )
        textes = list(model_input)
        vecteurs = self.encodeur.encode(textes, normalize_embeddings=True)
        numeros, _ = self.bertopic.transform(textes, vecteurs)
        noms = self.bertopic.topic_labels_
        return pd.DataFrame({"theme": numeros, "nom": [noms.get(n, "bruit") for n in numeros]})


def enregistrer_modele(dossier_bertopic: Path, modele_nom: str, modele_revision: str) -> str:
    """Journalise le BERTopic dans le run actif et en crée une version au registre.

    Renvoie le numéro de version. Les dépendances sont données explicitement : sinon MLflow
    rechargerait le modèle dans un sous-processus pour les deviner (plusieurs dizaines de
    secondes de plus par run).
    """
    info = mlflow.pyfunc.log_model(
        name="modele",
        python_model=ModeleThemes(),
        artifacts={"bertopic": str(dossier_bertopic)},
        model_config={"modele_nom": modele_nom, "modele_revision": modele_revision},
        pip_requirements=[f"{d}=={version(d)}" for d in DEPENDANCES],
        registered_model_name=NOM_MODELE,
    )
    return str(info.registered_model_version)


def marquer_en_base(version_modele: str) -> None:
    """Déplace l'alias `en-base` sur cette version : ses thèmes viennent d'être écrits en base."""
    mlflow.MlflowClient().set_registered_model_alias(NOM_MODELE, ALIAS_EN_BASE, version_modele)
