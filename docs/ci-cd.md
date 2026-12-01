# Stratégie CI/CD

1. **Déclencheurs** : la CI (`.github/workflows/ci.yml`) tourne sur chaque Pull Request et à chaque push sur `main`.
2. **Lint** : `ruff check` et `ruff format --check`.
3. **Tests** : `pytest`, sur des fixtures enregistrées, sans réseau. Les tests qui ont besoin de PostgreSQL
   (registre, retour arrière, évaluations : TD 6) tournent contre un service `postgres:17.12-alpine`
   du job, base `gazette_test` (`TEST_DATABASE_URL`) ; en local, sans cette variable, ils sont ignorés.
   Une garde refuse toute base dont le nom ne finit pas par `_test`.
3 bis. **Évaluation** (TD 6) : le job `evaluer` lance `uv run gazette evaluer` : les réglages
   `config/clustering.yaml` de la PR sont appliqués (UMAP + HDBSCAN) à l'instantané de vecteurs
   `evaluation/instantane.npz`, et jugés avec `config/evaluation.yaml`. Verdict `recale` → job rouge ;
   le résumé du job affiche métriques et verdict. Ni base ni MLflow : tout est dans le dépôt.
4. **Build** : image Docker multi-étapes (cible `runtime`), avec un utilisateur non root ; seul le venv est copié dans l'image finale.
5. **Push** : seulement sur `main`, vers `ghcr.io/beuhnnyto/grosjournal`, avec le tag `YYYYMMDDHHMMSS-sha` (UTC + 7 caractères du commit) et `latest`. Sur une PR, l'image est construite mais pas publiée.
6. Le build n'est lancé que si le lint, les tests et l'évaluation sont verts : une CI rouge ne publie rien.
   Si l'un d'eux est rouge, le job `image` ne « saute » pas (GitHub compterait un job sauté comme
   réussi) : il tourne et **échoue** explicitement, ce qui bloque le merge.
7. **Merge** : le ruleset de `main` exige les checks `lint`, `test` et `image` (qui reflète `evaluer`,
   point 6), interdit le push forcé et la suppression, et impose de passer par une PR.
8. **Reproductibilité** : les versions sont figées par `uv.lock` ; `bin/test` rejoue en local les vérifications de la CI.
9. **Déploiement des réglages** (TD 6) : après le merge, le serveur lit `config/clustering.yaml` sur `main`
   (`CONFIG_DEPUIS`) et met la nouvelle version en service au run suivant (`docs/mlops.md` § 11).
   **Hors périmètre aujourd'hui** : pas de déploiement automatique du code (prévu au TD 7), pas de
   matrice de versions.
10. **Retrouver une image** : le tag donne le commit exact (`git show <sha>`), et le label OCI `revision` le contient aussi.
