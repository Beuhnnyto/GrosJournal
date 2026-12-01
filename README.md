# La gazette

Chaque matin, une « édition » qui répond à une question : **de quoi parlent les rédactions
françaises aujourd'hui ?** Voir la [note de cadrage](docs/cadrage.md).

État actuel (TD 3) : collecte des flux RSS de `sources.csv` **toutes les 30 min**, orchestrée par
**Prefect**. Les articles bruts sont des fichiers JSON (un par article, zéro doublon) ; la table
`sources` de **PostgreSQL** suit, pour chaque flux, la dernière réussite et les échecs. Une source
qui échoue 3 fois de suite est mise en sommeil. Champs décrits dans [docs/donnees.md](docs/donnees.md).

## Lancer (seul Docker est requis)

```bash
git clone https://github.com/Beuhnnyto/GrosJournal.git && cd GrosJournal
bin/dev
```

`bin/dev` démarre trois conteneurs (`docker-compose.yml`) :

| Service    | Rôle                                                                      |
|------------|---------------------------------------------------------------------------|
| `postgres` | bases `gazette` (table `sources`) et `prefect` (historique des runs)      |
| `prefect`  | serveur Prefect, UI sur <http://localhost:4200>                           |
| `worker`   | migre la base, puis sert le flow `ingest-feeds` toutes les 30 min         |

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

Lance dans un conteneur les mêmes vérifications que la CI : `ruff check`, `ruff format --check`
et `pytest`. Si `uv` est installé : `uv sync` puis `uv run pytest`.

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
               suivi.py (MLflow) · modele_themes.py (registre) · regroupement.py (un run)
               migrations/ (Alembic) · flows.py (flow Prefect) · cli.py (commande `gazette`)
tests/         tests unitaires ; tests/fixtures/ = flux réels enregistrés ;
               tests/serveur.py = serveur HTTP local (tests « source en panne », « deux passages »)
regles.toml    règles d'exclusion et seuils des contrôles (monté dans le worker)
config/        clustering.yaml : réglages du regroupement en thèmes (monté dans le worker)
infra/         init Postgres
docs/          cadrage, CI/CD, données, qualité, MLOps
bin/           dev, test
```

Ajouter ou couper une source : éditer `sources.csv` (colonne `actif` = `oui`/`non`, l'URL est la
première URL de la colonne `acces`). Le fichier est monté dans le worker : pas besoin de
reconstruire l'image. Voir [docs/sources.md](docs/sources.md).

## Contribuer

Voir [CONTRIBUTING.md](CONTRIBUTING.md) et la stratégie CI/CD dans [docs/ci-cd.md](docs/ci-cd.md).
