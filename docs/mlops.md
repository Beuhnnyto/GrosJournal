# MLOps : les thèmes du jour (TD 5 et TD 6)

Chaque jour, la gazette regroupe les articles propres des dernières 24 h en **thèmes nommés**
(« budget · vote · deputes »), et garde la trace de chaque calcul : sur quelles données, avec quel
modèle et quels réglages, pour quel résultat. Ce document dit comment ça marche, où regarder, et
comment refaire un run à l'identique.

## 1. Le modèle de vecteurs

Un **vecteur** est une suite de 384 nombres qui résume le sens d'un texte : deux articles sur le
même sujet ont des vecteurs proches, même s'ils n'emploient pas les mêmes mots.

| | |
|---|---|
| Modèle | [`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) |
| Révision | `e8f8c211226b894fcb81acc59f3b34ba3efd5f42` (figée : un run d'aujourd'hui et un run du mois prochain utilisent exactement le même modèle) |
| Dimensions | 384 |
| Texte vectorisé | le titre, puis l'extrait (`titre. extrait`), déjà nettoyés au TD 4 |
| Où il est | téléchargé au premier run (environ 470 Mo) dans le volume Docker `modeles`, puis relu de là |

**Pourquoi celui-ci** : il comprend le français (multilingue), il est petit et rapide sur un
processeur sans carte graphique (quelques secondes pour 500 titres), et il est entraîné à
reconnaître les paraphrases, c'est-à-dire deux rédactions qui disent la même chose autrement :
exactement notre cas.

**Cache.** Un article ne change pas une fois publié : son vecteur est calculé une seule fois, puis
relu dans la table `embeddings` (clé : article + modèle). Le second run de la journée ne calcule
rien (métrique `vecteurs_calcules = 0`). Changer de modèle ne mélange jamais les vecteurs de deux
modèles.

## 2. L'algorithme et ses paramètres

Un seul algorithme : **BERTopic**, sur les vecteurs déjà calculés. Il enchaîne trois étapes :

1. **UMAP** réduit les 384 dimensions à 5. C'est la seule étape qui tire au hasard ; sa graine est
   fixée, et l'algorithme est figé sur celui d'UMAP 0.5 (`compatibility_layout`), que les versions
   futures abandonneront.
2. **HDBSCAN** forme les groupes. Un article qui n'entre dans aucun groupe est classé en
   **bruit** : il n'est pas forcé dans un thème qui ne lui va pas.
3. **c-TF-IDF** nomme chaque groupe avec les mots qui le distinguent le plus des autres groupes.
   Les accents sont retirés et les mots vides (le, de, après, vidéo…) écartés. Le nom d'un thème
   est fait de ses 3 premiers mots-clés.

Tous les réglages sont dans [`config/clustering.yaml`](../config/clustering.yaml), et nulle part
ailleurs. Un fichier mal écrit (clé inconnue, valeur manquante, mauvais type) arrête le run avec un
message qui dit quoi corriger.

| Paramètre | Valeur | Ce qu'il change |
|---|---|---|
| `planification.heure` | 7 | heure (Paris) à partir de laquelle le run du jour peut avoir lieu |
| `planification.fenetre_heures` | 24 | les articles publiés dans les 24 h qui précèdent le run |
| `planification.min_articles` | 20 | en dessous, pas de run : pas assez de matière |
| `umap.n_neighbors` | 15 | plus haut = thèmes plus larges ; plus bas = thèmes plus fins |
| `umap.n_components` | 5 | nombre de dimensions gardées pour le regroupement |
| `umap.min_dist` | 0.0 | 0 = articles proches tassés ensemble (bon pour regrouper) |
| `umap.metric` | cosine | deux textes sont proches si leurs vecteurs pointent dans le même sens |
| `umap.random_state` | 42 | la graine : même entrée + même graine = mêmes thèmes |
| `umap.compatibility_layout` | true | garde l'algorithme d'UMAP 0.5 (voir plus haut) |
| `hdbscan.min_cluster_size` | 4 | un thème = au moins 4 articles |
| `hdbscan.min_samples` | 2 | plus haut = plus prudent : plus de bruit, groupes plus nets |
| `nommage.mots_cles` | 10 | mots-clés gardés par thème |
| `nommage.mots_dans_le_nom` | 3 | longueur du nom |
| `nommage.ngram_max` | 2 | mots-clés d'un ou deux mots (« rima hassan ») |

Limites voulues (consigne du TD 5) : fenêtre de 24 h, un seul modèle, un seul algorithme, pas
d'entraînement du modèle de vecteurs.

## 3. Quand le run a lieu

Le run est lancé **par le pipeline**, jamais à la main en temps normal. Tout run passe par le
flow Prefect **`regrouper-themes`** (tâche `calculer-themes`) :

- le flow `ingest-feeds` l'appelle en sous-flow, après le tri et la purge (TD 4), au **premier
  passage après 7 h (heure de Paris)** s'il n'y a pas encore de run du jour ;
- `gazette regrouper` et le bouton *Run* du déploiement `regrouper-themes/a-la-demande` dans l'UI
  Prefect le lancent tout de suite (`declencheur=manuel`).

| Situation | Ce qui se passe |
|---|---|
| PC éteint à 7 h, rallumé à 9 h | le premier passage après le redémarrage fait le run du jour (rattrapage) |
| moins de 20 articles sur 24 h | pas de run ; un seul WARNING dans le journal du jour ; nouvel essai à chaque passage |
| serveur MLflow arrêté | pas de thèmes (ils ne seraient pas tracés) ; ligne ERROR ; nouvel essai au passage suivant. La collecte et le tri, eux, continuent. |
| erreur pendant le calcul | le run est marqué `FAILED` dans MLflow (avec l'erreur), rien en base, nouvel essai au passage suivant |
| seuil `recale` franchi (TD 6) | le run est tracé dans MLflow avec `verdict=recale` ; les thèmes d'hier restent en base ; ERROR et message Discord ; pas de nouvel essai le même jour (§ 9) |
| `gazette regrouper` lancé à la main | un run immédiat, marqué `declencheur=manuel` ; il devient « les thèmes du jour » (le plus récent gagne) et compte comme le run du jour |

Les thèmes ne sont écrits en base **qu'après** la fin du run MLflow : il n'y a jamais de thèmes en
base sans run tracé.

## 4. Où lire les runs

**L'interface MLflow** : http://127.0.0.1:5000, expérience **`gazette-themes`**, un run par jour
nommé `themes-AAAA-MM-JJ`. Chaque run contient :

| Onglet MLflow | Contenu |
|---|---|
| Parameters : données | `fenetre_debut`, `fenetre_fin`, `nb_articles`, `hash_entree`, `source.<nom>` (articles par source) |
| Parameters : modèle | `modele_nom`, `modele_revision`, `version.bertopic`, `version.sentence_transformers`, `version.umap_learn`, `version.hdbscan`, `version.scikit_learn` |
| Parameters : réglages | tout `clustering.yaml` (`umap.n_neighbors`…) et son empreinte `config_empreinte` (sha256) |
| Metrics | `nb_articles`, `nb_themes`, `taille_mediane`, `part_bruit`, `part_plus_gros_theme`, `silhouette`, `vecteurs_calcules`, `faits_divers_exclus`, `faits_divers_departements` (et `relecture_bien_places` après une relecture) |
| Metrics : durées | `duree_s` (total) et une par étape : `duree_vecteurs_s`, `duree_regroupement_s`, `duree_registre_s`, `duree_suivi_s` — à regarder en premier quand un run est lent |
| Artifacts | `themes.json` (noms, mots-clés, tailles), `affectations.csv` (chaque article et son thème, ou `bruit`), `clustering.yaml` de la version en service, `evaluation.yaml` tel qu'utilisé (TD 6), `faits_divers_arbre.json`, `faits_divers.csv` et `faits_divers.yaml` (le cluster « Faits divers », voir [`faits_divers.md`](faits_divers.md)) |
| Logged models | `modele` : le BERTopic du run, version du registre (§ 6) |
| Tags | `declencheur` (`pipeline` ou `manuel`), `git_commit` (commit de l'image), `version_modele`, `version` (version des réglages, § 10), `verdict` et `raisons` (§ 9) |

La **silhouette** va de -1 à 1 : plus elle est haute, mieux les thèmes sont séparés. Elle est
calculée sur les vecteurs d'origine (sans le bruit), donc elle ne dépend pas des réglages d'UMAP,
ce qui permettra de comparer des réglages au TD 6. Elle est absente s'il y a moins de 2 thèmes.

**En base** : `regroupements` (un run par ligne, `run_id` = identifiant MLflow, `version_modele`), `themes`,
`articles_themes` (voir [`donnees.md`](donnees.md), § 10 à 13).

**En ligne de commande** :

```bash
docker compose exec worker gazette themes             # les thèmes du jour et leur run
docker compose exec worker gazette themes 2026-12-01  # ceux d'un autre jour
docker compose exec worker gazette regrouper          # forcer un run maintenant (flow Prefect)
```

**Dans Prefect** (http://localhost:4200) : les runs du flow `regrouper-themes` (journal avec la
durée de chaque étape), et l'onglet Artifacts montre `themes-du-jour` (tableau des thèmes, lien
vers le run MLflow, version du modèle).

## 5. Refaire un run à l'identique

Deux runs donnent les mêmes thèmes si **trois choses** sont identiques, et toutes les trois sont
dans le run :

1. **les données** : même `hash_entree` (sha256 des articles, triés par id) ;
2. **les réglages** : même `config_empreinte` (sha256 de `clustering.yaml`) ;
3. **le modèle** : même `modele_revision`, et mêmes versions des bibliothèques.

Les articles entrent toujours dans le même ordre (triés par id) et la graine d'UMAP est fixée :
le reste du calcul est déterministe. Le test `test_regrouper_reproductible` le vérifie à chaque
commit.

## 6. Versions du modèle : le registre MLflow

Chaque run enregistre son modèle BERTopic comme une **nouvelle version** de
**`gazette-themes-bertopic`** dans le registre de modèles MLflow (onglet *Models* de
http://127.0.0.1:5000). Le registre n'accepte que des modèles qu'il sait recharger : le dossier
BERTopic est donc emballé dans un modèle `pyfunc` (`src/gazette/modele_themes.py`), dont
`predict(textes)` rend le thème de chaque texte.

| Où | Ce qu'on y lit |
|---|---|
| version *N* du modèle | le run qui l'a produite (`run_id`), donc ses données, réglages et métriques |
| alias **`en-base`** | la version dont les thèmes sont **actuellement** dans la table `themes` (posé après l'écriture en base) |
| tag `version_modele` du run | le chemin inverse : du run vers sa version |
| colonne `regroupements.version_modele` | la même chose, côté base |

Recharger le modèle des thèmes en base, par exemple pour classer un nouvel article :

```python
import mlflow

mlflow.set_tracking_uri("http://127.0.0.1:5000")
modele = mlflow.pyfunc.load_model("models:/gazette-themes-bertopic@en-base")
modele.predict(["Budget : l'Assemblée rejette la motion de censure"])
```

Ce que la version contient : la sauvegarde BERTopic (format `safetensors` : mots-clés, matrice
c-TF-IDF, vecteur moyen de chaque thème) et la référence au modèle de vecteurs (nom + révision,
pas les 470 Mo). Un nouvel article est rattaché au thème dont le vecteur moyen est le plus proche :
c'est une approximation (UMAP et HDBSCAN ne sont pas sauvegardés dans ce format), suffisante pour
relire et comparer les thèmes.

## 7. Les thèmes du jour et le run qui les a produits

**Run du 01/12/2026 à 13 h 42** (Paris) : `4de53d16c76e41bf979442e14ec242e6`, lancé à la main
(`gazette regrouper`, via le flow Prefect `regrouper-themes`) après un `gazette retrier` (tri du
TD 4 corrigé, voir `docs/qualite.md`, R11) et un passage complet ; version **4** de
`gazette-themes-bertopic` (alias `en-base`).

| Données | Réglages | Métriques |
|---|---|---|
| 330 articles propres publiés dans les 24 h précédant le run | `clustering.yaml` du dépôt (graine 42, `min_cluster_size` 4) | 25 thèmes, 12 % de bruit |

| Articles | Thème | Mots-clés |
|---:|---|---|
| 32 | prix · hausse · 1er decembre | smic |
| 25 | presidentielle · presidentielle 2027 · 2027 | candidat, lisnard |
| 22 | france · stade · coupe | stade toulousain |
| 21 | ukraine · guerre ukraine · guerre | russes, russie |
| 18 | guerre · crimes · colons | israel, liban |
| 16 | sarkozy · nicolas · nicolas sarkozy | appel, prison |
| 15 | viols · ancien · faits | proces, ecole |
| 13 | assemblee · ia · dpi | tsunami, echecs |
| 12 | robert boulin · boulin · homme | |
| 12 | ecologistes · accord · melenchon | jean luc |
| … | 15 thèmes de 4 à 11 articles | voir `themes.json` du run |

Les runs 1 et 2 du même jour (v1, v2) ont été faits avant la correction du prétraitement : BERTopic, réglé
par défaut sur l'anglais, **supprimait** les lettres accentuées (« prsidentielle », « dcembre »).
`language="multilingual"` le corrige ; `test_noms_sans_accents` le vérifie.

**Durées mesurées** (Mac Apple Silicon, Docker) :

| | Durée | Quand |
|---|---:|---|
| téléchargement du modèle de vecteurs (470 Mo) | ~4 min | une seule fois (volume `modeles`) |
| chargement du modèle + vecteurs de ~280 articles | ~7 s + ~9 s | à chaque run, pour les articles absents du cache |
| imports + compilation UMAP (numba) | ~10 s | à chaque run (chaque run Prefect est un nouveau processus) |
| UMAP + HDBSCAN + c-TF-IDF, registre, suivi | ~2 s | à chaque run |

Un run quotidien prend donc ~30 s ; un second run le même jour ~13 s (tout est en cache).

## 8. Relectures (pour le TD 6)

Pour la séance suivante : laisser tourner le pipeline (Docker allumé, PC hors veille), relire les
thèmes de **deux journées** (`gazette themes AAAA-MM-JJ` et `affectations.csv` dans MLflow), et
noter ici ce qui est bon, ce qui est absurde, et une hypothèse sur pourquoi.

### Journée 1 : AAAA-MM-JJ (run `…`)

- **Bon** :
- **Absurde** :
- **Hypothèse** :

### Journée 2 : AAAA-MM-JJ (run `…`)

- **Bon** :
- **Absurde** :
- **Hypothèse** :

## 9. Évaluation de chaque run (TD 6)

Un regroupement qui tourne tous les jours n'est bon que si quelque chose le vérifie. Après chaque
run, le pipeline calcule les métriques, les compare aux seuils de
[`config/evaluation.yaml`](../config/evaluation.yaml) et rend un **verdict** :

| Verdict | Quand | Thèmes en base | Alias MLflow `en-base` / `production` | Journal, Discord |
|---|---|---|---|---|
| `accepte` | aucun seuil `recale` franchi, pas d'alerte qui dure | écrits | déplacés | INFO |
| `revue` | une **même alerte** deux runs de suite (jours différents), ou une relecture humaine sous 6/10 | écrits, run marqué « à revoir » | déplacés | WARNING + message Discord |
| `recale` | un seuil `recale` franchi | **non écrits** : ceux d'hier restent | inchangés | ERROR + message Discord |

Seuils (proposés le 01/12/2026 d'après nos quatre premiers runs : 12–14 % de bruit, plus gros thème
≈ 10 %, silhouette 0,16 ; à confirmer en équipe) :

| Métrique | Recalé si | Alerte si | Ce qu'elle repère |
|---|---|---|---|
| `part_bruit` | > 0,40 | > 0,25 | des articles laissés sans thème |
| `part_plus_gros_theme` | > 0,25 | > 0,15 | un fourre-tout qui avale les autres thèmes |
| `nb_themes` | < 5 | — | un regroupement raté (tout dans un ou deux groupes) |
| `silhouette` | < 0 | < 0,08 | des thèmes qui se chevauchent |
| `nb_themes`, `taille_mediane` | — | écart > 50 % de la médiane des 7 derniers jours non recalés (au moins 3) | une dérive brutale |

**La dérive.** La presse change de sujets tous les jours : un jour à 26 % de bruit n'est pas un
problème, deux jours de suite en sont un. D'où la règle « une même alerte sur `jours_consecutifs`
runs d'affilée → `revue` », vérifiée à chaque run contre la table `evaluations`.

**Où lire le verdict.** Sur le run MLflow : tags `verdict`, `raisons`, `version` ; métrique
`part_plus_gros_theme` ; artefact `evaluation.yaml` tel qu'utilisé. En base : table `evaluations`
(une ligne par run, recalés compris). Dans Prefect : l'artefact `themes-du-jour` affiche verdict,
version et raisons. Un run recalé compte quand même comme le run du jour : pas de nouvel essai
toutes les 30 min avec les mêmes réglages ; la correction passe par une PR ou un retour arrière.

```sql
-- les verdicts des sept derniers jours
SELECT jour, verdict, raisons, metriques->>'part_bruit' AS bruit, version
FROM evaluations ORDER BY cree_le DESC LIMIT 7;
```

## 10. Le registre : quelle version tourne ce matin

BERTopic est réentraîné chaque jour sur les articles du jour : on ne met pas en service un modèle
entraîné, on met en service **une façon de regrouper**. Une **version** = un `clustering.yaml`
(UMAP, HDBSCAN, nommage, planification, modèle de vecteurs et sa révision), reconnue par son
empreinte sha256. Le registre est la table **`versions_modele`** (statuts `candidat`,
`production`, `retiree`) et son historique **`historique_versions`** (chaque changement : date,
auteur, raison). La base garantit **une seule** version `production`.

La question du matin, en une requête :

```sql
SELECT version, promue_le, par_qui, commit, parametres
FROM versions_modele WHERE statut = 'production';
```

ou `docker compose exec worker gazette versions` (versions et dix derniers changements).

**Le pipeline lit ses paramètres dans le registre**, avant chaque run : plus dans le fichier.
Le fichier (ou `main` sur le serveur, § 11) ne sert qu'à **proposer** une nouvelle version.

**Copie dans MLflow.** La table fait foi ; l'alias **`production`** du modèle
`gazette-themes-bertopic` (onglet *Models*) est posé sur le modèle entraîné du dernier run accepté
de la version en service, avec le tag `version_config`. Si MLflow est injoignable pendant une
promotion, la promotion est faite quand même (avertissement) et l'alias est recopié au run suivant.

## 11. Circuit de promotion : un changement de réglage passe par la CI

```
1. branche + PR qui modifie config/clustering.yaml
2. gazette instantane            → evaluation/instantane.npz (vecteurs d'hier, sans texte), commité
3. CI, job « evaluer »           → UMAP + HDBSCAN sur l'instantané avec le YAML de la PR, seuils
                                   recale → job rouge → merge impossible ; sinon la PR est candidate
                                   (le résumé du job montre métriques et verdict)
4. relecture + merge sur main    (protection de branche : lint, test, evaluer, image verts)
5. serveur, au run quotidien     → lit config/clustering.yaml sur main (API GitHub, dépôt public)
                                   empreinte jamais vue → version enregistrée (candidat) puis promue
                                   production : par_qui = auteur du commit, origine = main@<sha>
6. le run du jour tourne avec la nouvelle version et reçoit son verdict
```

- **Pourquoi un instantané ?** La CI de GitHub ne voit pas notre base (le serveur est un PC de
  l'équipe derrière une box) et le dépôt est public : on lui donne seulement les vecteurs (384
  nombres par article, ids sha256), aucun texte de presse. Les seuils ne portent que sur des
  métriques calculées à partir des vecteurs, donc c'est suffisant. La dérive, elle, se juge sur le
  serveur, jour après jour.
- **Mêmes groupes en CI et dans le pipeline** : `themes.grouper` (UMAP puis HDBSCAN) construit les
  mêmes objets que ceux passés à BERTopic ; un test vérifie que les deux donnent la même partition.
- **Sans geste manuel** : le serveur va chercher la config sur `main` (réglage
  `CONFIG_DEPUIS=github:Beuhnnyto/GrosJournal@main` dans `.env`). GitHub injoignable → avertissement,
  on garde la version en service. Seule une empreinte **jamais vue** est promue d'office : une
  version retirée par un retour arrière n'est jamais remise en service toute seule.
- **Limite** : seuls les **paramètres** sont déployés ainsi. Un changement de code Python demande
  `git pull` puis `docker compose up -d --build` sur le serveur (SSH).
- En développement (`CONFIG_DEPUIS` vide), le fichier `./config/clustering.yaml` joue le rôle de
  `main` : le modifier crée une nouvelle version au run suivant.

## 12. Retour arrière

```bash
docker compose exec worker gazette retour-arriere --raison "pourquoi"   # la version précédente
docker compose exec worker gazette promouvoir 2 --raison "pourquoi"     # une version précise
docker compose exec worker gazette versions                              # vérifier
docker compose exec worker gazette regrouper                             # relancer maintenant (sinon : au run suivant)
```

`--par` vaut par défaut l'utilisateur du système ; la raison est écrite dans l'historique. La
version remise en service est utilisée **au prochain run** ; les thèmes déjà en base ne sont pas
recalculés (un `gazette regrouper` le fait tout de suite : le run le plus récent du jour fait foi).

**Testé automatiquement** (`tests/test_registre.py`, `tests/test_cli_registre.py`, contre un vrai
PostgreSQL dans la CI) : retour arrière puis retour à l'actuelle, historique, une seule production,
retour arrière impossible sans version précédente, empreinte retirée jamais repromue.

**Exécuté pour de vrai** : *trace à compléter après l'exécution sur la stack (Tâche 9).*

## 13. Relecture humaine d'un échantillon

```bash
docker compose exec -it worker gazette relire            # run du jour ; ou : relire AAAA-MM-JJ
```

Dix articles du run, tirés au hasard (toujours les mêmes pour un run donné), avec le nom de leur
thème : on répond `o` (bien placé), `n`, ou `?` (je ne sais pas). Les réponses vont dans la table
`relectures` ; la métrique `relecture_bien_places` et le tag `relu_par` sur le run MLflow. Moins de
6 bien placés sur 10 (en proportion des réponses o/n) → le run passe en `revue`. Ce que la
relecture mesure et que les métriques ne voient pas : un thème bien séparé des autres
(bonne silhouette) peut quand même mélanger deux sujets sans rapport.
