"""Promotion, retour arrière et copie MLflow contre un vrai PostgreSQL (fixture pg)."""

import hashlib
from datetime import date
from pathlib import Path

import pytest

from gazette.db import (
    enregistrer_evaluation,
    historique_recent,
    lister_versions,
    version_par_numero,
)
from gazette.evaluation import Verdict
from gazette.registre import (
    RegistreErreur,
    copier_dans_mlflow,
    promouvoir,
    proposer,
    retour_arriere,
    version_en_service,
)

YAML_A = (Path(__file__).parent.parent / "config" / "clustering.yaml").read_bytes()
YAML_B = YAML_A.replace(b"min_cluster_size: 4", b"min_cluster_size: 5")


def _deux_versions(pg):
    v1 = proposer(pg, YAML_A, "fichier local", None, None, "initialisation")
    v2 = proposer(pg, YAML_B, "main@abc1234", "abc1234", "dnivaux", "dnivaux")
    return v1, v2


def test_proposer_puis_retour_arriere_et_retour(pg):
    v1, v2 = _deux_versions(pg)
    assert version_en_service(pg).version == v2.version
    assert version_par_numero(pg, v1.version).statut == "retiree"

    assert retour_arriere(pg, "liam", "test du TD 6").version == v1.version
    assert version_par_numero(pg, v2.version).statut == "retiree"
    assert promouvoir(pg, v2.version, "liam", "retour à l'actuelle").version == v2.version

    actions = [h["action"] for h in historique_recent(pg)]
    assert actions[:4] == ["promue", "retiree", "retour_arriere", "retiree"]
    dernier = historique_recent(pg)[0]
    assert (dernier["par_qui"], dernier["raison"]) == ("liam", "retour à l'actuelle")


def test_premiere_version_promue_d_office(pg):
    v1 = proposer(pg, YAML_A, "fichier local", None, None, "initialisation")

    assert v1.statut == "production"
    assert v1.parametres["hdbscan"]["min_cluster_size"] == 4
    assert [h["action"] for h in historique_recent(pg)] == ["promue", "enregistree"]


def test_empreinte_connue_rien(pg):
    proposer(pg, YAML_A, "fichier local", None, None, "initialisation")
    assert proposer(pg, YAML_A, "fichier local", None, None, "x") is None


def test_empreinte_retiree_pas_repromue(pg):
    _deux_versions(pg)
    retour_arriere(pg, "liam", None)

    # au redémarrage, main propose toujours le YAML B : le retour arrière doit tenir
    assert proposer(pg, YAML_B, "main@abc1234", "abc1234", "dnivaux", "dnivaux") is None
    assert version_en_service(pg).empreinte == hashlib.sha256(YAML_A).hexdigest()


def test_retour_arriere_sans_precedente(pg):
    proposer(pg, YAML_A, "fichier local", None, None, "initialisation")

    with pytest.raises(RegistreErreur, match="pas de version précédente"):
        retour_arriere(pg, "liam", None)
    assert version_en_service(pg).statut == "production"


def test_promouvoir_inconnue(pg):
    proposer(pg, YAML_A, "fichier local", None, None, "initialisation")
    with pytest.raises(RegistreErreur, match="version 42 inconnue"):
        promouvoir(pg, 42, "liam", None)


def test_proposer_yaml_invalide(pg):
    with pytest.raises(ValueError, match="clustering.yaml"):
        proposer(pg, b"umap: {}", "main@x", "x", "y", "y")
    assert lister_versions(pg) == []


def test_registre_vide(pg):
    with pytest.raises(RegistreErreur, match="aucune version en service"):
        version_en_service(pg)


def test_copier_dans_mlflow(pg, mlflow_local):
    from gazette.modele_themes import NOM_MODELE

    v1 = proposer(pg, YAML_A, "fichier local", None, None, "initialisation")
    client = mlflow_local.MlflowClient()
    assert copier_dans_mlflow(pg, client) is None  # aucun run accepté : rien à copier

    client.create_registered_model(NOM_MODELE)
    with mlflow_local.start_run() as run:
        pass
    client.create_model_version(NOM_MODELE, "file:///inutile", run_id=run.info.run_id)
    enregistrer_evaluation(
        pg, run.info.run_id, date(2026, 12, 1), v1.version, Verdict("accepte", (), ()), {}, "e"
    )

    assert copier_dans_mlflow(pg, client) == "1"
    version = client.get_model_version_by_alias(NOM_MODELE, "production")
    assert str(version.version) == "1"  # texte via le serveur, entier en stockage local
    assert version.tags["version_config"] == str(v1.version)
