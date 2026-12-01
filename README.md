# La gazette

Chaque matin, une « édition » qui répond à une question : **de quoi parlent les rédactions
françaises aujourd'hui ?** Voir la [note de cadrage](docs/cadrage.md).

État actuel (TD 6) : toutes les 30 min, **Prefect** collecte les flux RSS de `sources.csv`, trie
les articles (règles d'exclusion, doublons), vérifie la qualité et écrit un rapport. Chaque jour
après 7 h, il regroupe les articles des dernières 24 h en **thèmes** (BERTopic), trace le run dans
**MLflow**, le juge avec des seuils et n'écrit ses thèmes en base que s'il n'est pas recalé. Un
registre dit quelle version des réglages est en service ; on y revient en arrière d'une commande.

| Étape | TD | Où lire |
|---|---|---|
| Collecte, articles bruts sans doublon, sources mises en sommeil | 3 | [docs/donnees.md](docs/donnees.md) |
| Nettoyage, règles d'exclusion, contrôles, rapport de qualité | 4 | [docs/qualite.md](docs/qualite.md) |
| Thèmes du jour, runs tracés | 5 | [docs/mlops.md](docs/mlops.md) § 1 à 8 |
| Évaluation, registre, promotion par la CI, retour arrière | 6 | [docs/mlops.md](docs/mlops.md) § 9 à 13, [docs/fiche-modele.md](docs/fiche-modele.md) |

Pas encore là : l'édition publiée à 7 h (TD 7) et la supervision (TD 8).

## Lancer (seul Docker est requis)

```bash
git clone https://github.com/Beuhnnyto/GrosJournal.git && cd GrosJournal
bin/dev
```

`bin/dev` crée `data/` et `rapports/` (inscriptibles par le worker, qui ne tourne pas en root),
puis démarre quatre conteneurs (`docker-compose.yml`) :

| Service    | Rôle                                                                              |
|------------|-----------------------------------------------------------------------------------|
| `postgres` | bases `gazette` (sources, articles, thèmes, registre) et `prefect` (runs)         |
| `prefect`  | serveur Prefect, UI sur <http://localhost:4200>                                   |
| `mlflow`   | suivi des runs de regroupement et registre des modèles, <http://127.0.0.1:5000>   |
| `worker`   | migre la base, puis sert le flow `ingest-feeds` toutes les 30 min (et les thèmes) |

Lancer une collecte tout de suite :

```bash
docker compose exec worker gazette ingest
# ou : docker compose exec worker prefect deployment run 'ingest-feeds/toutes-les-30-min'
```

Résultats :

- `data/articles_bruts/<source>/<id>.json` : un fichier par article, `id` = empreinte de
  `(source, lien)`. Un article déjà collecté n'est jamais réécrit : deux passages, zéro doublon ;
- une ligne de journal par source à chaque passage (`docker compose logs -f worker`) :
  `Le Monde | ok | reçus=30 écrits=4 ignorés=26 | 0.42 s` ;
- le même journal en JSON, une ligne par source et par passage, pour les programmes :
  `data/journal/collecte-AAAA-MM-JJ.jsonl` ;
- l'état des sources (articles par source, dernière réussite, échecs, sommeil) :
  `docker compose exec worker gazette etat`.

Une source en sommeil (3 échecs de suite) n'est plus interrogée et l'écrit à chaque passage ; une
fois le problème réglé : `docker compose exec worker gazette reveiller "Le Monde"`.

Le payload ne garde ni le texte intégral, ni les images, ni les commentaires, ni les noms de
personnes. Si ces règles changent : `docker compose exec worker gazette nettoyer-brut` les applique
aux fichiers déjà écrits.

### Le tri et la qualité (TD 4)

Après la collecte, chaque passage :

- **trie** les nouveaux fichiers bruts avec les règles de [`regles.toml`](regles.toml) (publi,
  programme TV, météo, doublons…) : ce qu'on garde va dans la table `articles_propres`, ce qu'on
  écarte dans `rejets`, avec la règle et son détail. Chaque règle est expliquée dans
  [docs/qualite.md](docs/qualite.md) ;
- **vérifie** six faits sur les vraies données (aucune date future, aucune source vidée par une
  règle trop gourmande, la collecte amène encore des articles…) et **alerte sur Discord** quand l'un
  d'eux change d'état ;
- **écrit le rapport** `rapports/qualite-AAAA-MM-JJ.md` (aussi dans l'onglet Artifacts de Prefect) ;
- **purge** le brut, le journal et les rejets de plus de 90 jours.

Pour l'alerte : `cp .env.example .env`, mettre l'adresse du webhook Discord dans
`DISCORD_WEBHOOK_URL` (jamais dans le dépôt), relancer `bin/dev`, puis vérifier avec
`docker compose exec worker gazette alerte-test`.

Après avoir modifié une règle : le passage suivant l'applique aux nouveaux articles ;
`docker compose exec worker gazette retrier` l'applique aussi aux articles déjà triés. D'où vient
un article, et pourquoi a-t-il été gardé ou rejeté : `docker compose exec worker gazette tracer <id>`.

### Thèmes du jour (TD 5)

Chaque jour, au premier passage après 7 h (heure de Paris), le pipeline regroupe les articles
propres des dernières 24 h en thèmes nommés (BERTopic) via le flow Prefect `regrouper-themes`,
et trace le run dans MLflow : http://127.0.0.1:5000, expérience `gazette-themes` ; chaque modèle
BERTopic y devient une version de `gazette-themes-bertopic` (registre, alias `en-base` = celle des
thèmes en base). Les réglages sont dans
`config/clustering.yaml` ; le fonctionnement, les paramètres et où lire les runs, dans
[docs/mlops.md](docs/mlops.md). Les faits divers sont écartés des thèmes et rangés par commune
et département : [docs/faits_divers.md](docs/faits_divers.md).

```bash
docker compose exec worker gazette themes      # les thèmes du jour et le run qui les a produits
docker compose exec worker gazette regrouper   # forcer un run maintenant (flow Prefect)
docker compose exec worker gazette faits-divers --commune Toulouse   # ou --departement 31
```

Le premier run télécharge le modèle de vecteurs (environ 470 Mo, gardé dans le volume `modeles`).

### Évaluation et versions du modèle (TD 6)

Chaque run reçoit un verdict (`accepte`, `revue`, `recale`) d'après les seuils de
`config/evaluation.yaml` ; un run recalé n'écrit pas ses thèmes. Le pipeline lit ses réglages dans
le registre (table `versions_modele`) : une nouvelle version de `config/clustering.yaml` passe par
une PR, la CI la juge sur un instantané de vecteurs, et le merge la met en service. Détails :
[docs/mlops.md](docs/mlops.md) § 9 à 13 ; fiche : [docs/fiche-modele.md](docs/fiche-modele.md).

```bash
docker compose exec worker gazette versions                      # version en service et historique
docker compose exec worker gazette retour-arriere --raison "…"   # remettre la version précédente
docker compose exec worker gazette promouvoir 2 --raison "…"     # mettre une version précise en service
docker compose exec -it worker gazette relire                    # relire 10 articles du run du jour
docker compose exec worker gazette instantane                    # exporter les vecteurs d'hier (pour une PR de réglages)
uv run gazette evaluer                                           # juger config/clustering.yaml sur l'instantané (comme la CI)
```

Sur le serveur, `CONFIG_DEPUIS=github:Beuhnnyto/GrosJournal@main` dans `.env` fait lire les
réglages sur `main` (vide = le fichier local).

Le schéma de la base évolue par migrations Alembic (`src/gazette/migrations/versions/`),
appliquées au démarrage du worker ou à la main : `docker compose exec worker gazette migrate`.
Créer une migration : `uv run alembic revision -m "ce qu'elle fait"`.

Arrêter : `docker compose down` (ajouter `-v` pour effacer aussi la base).

### Ce PC comme serveur

La stack tourne en continu (`restart: unless-stopped`) : le flow se déclenche toutes les 30 min
tant que Docker tourne. Par défaut, l'UI et Postgres ne sont joignables que depuis ce PC. Pour ouvrir
l'UI au réseau local : `cp .env.example .env`, mettre `BIND_ADDR=0.0.0.0`, puis relancer `bin/dev`.
Le serveur Prefect n'a pas d'authentification : on ne l'expose pas sur Internet.

## Tester

```bash
bin/test
```

Lance dans un conteneur `ruff check`, `ruff format --check` et `pytest`. Si `uv` est installé :
`uv sync` puis `uv run pytest`.

Deux vérifications de la CI n'y sont pas :

- les tests qui ont besoin de PostgreSQL (registre, retour arrière…) sont **ignorés** sans
  `TEST_DATABASE_URL`. Pour les lancer, avec une base jetable dont le nom finit par `_test` :
  `TEST_DATABASE_URL=postgresql://gazette:gazette@localhost:5432/gazette_test uv run pytest` ;
- le job `evaluer` : `uv run gazette evaluer` (juge `config/clustering.yaml` sur
  `evaluation/instantane.npz`).

## Arborescence

```
src/gazette/   sources.py (lecture de sources.csv) · fetch.py (téléchargement, reprise)
               parse.py (flux -> articles) · storage.py (fichiers bruts)
               collect.py (un passage pour une source, sommeil) · db.py (table sources)
               journal.py (journal JSON Lines)
               normalisation.py (nettoyage) · regles.py (règles) · tri.py (doublons)
               qualite.py (tri d'un passage, purge) · controles.py · alerte.py (Discord)
               rapport.py (rapport de qualité)
               clustering.py (réglages) · vecteurs.py (vecteurs, cache) · themes.py (BERTopic)
               suivi.py (MLflow) · modele_themes.py (registre MLflow) · regroupement.py (un run)
               evaluation.py (seuils, verdict) · registre.py (versions, promotion, retour arrière)
               instantane.py (vecteurs pour la CI) · relecture.py (relecture humaine)
               migrations/ (Alembic) · flows.py (flow Prefect) · cli.py (commande `gazette`)
tests/         tests unitaires ; tests/fixtures/ = flux réels enregistrés ;
               tests/serveur.py = serveur HTTP local (tests « source en panne », « deux passages »)
regles.toml    règles d'exclusion et seuils des contrôles (monté dans le worker)
config/        clustering.yaml : réglages du regroupement en thèmes (monté dans le worker)
               evaluation.yaml : seuils du verdict de chaque run (TD 6)
evaluation/    instantane.npz : vecteurs d'une journée, sans texte, pour le job CI `evaluer`
infra/         init Postgres
docs/          cadrage, CI/CD, données, qualité, MLOps, fiche modèle
bin/           dev, test
```

Ajouter ou couper une source : éditer `sources.csv` (colonne `actif` = `oui`/`non`, l'URL est la
première URL de la colonne `acces`). Le fichier est monté dans le worker : pas besoin de
reconstruire l'image. Les conditions et vérifications de
chaque source sont dans les colonnes `conditions` et `notes`.

## Contribuer

Voir [CONTRIBUTING.md](CONTRIBUTING.md) et la stratégie CI/CD dans [docs/ci-cd.md](docs/ci-cd.md).
