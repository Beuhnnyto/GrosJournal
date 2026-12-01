# MLOps : les thèmes du jour (TD 5)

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

Le run est lancé **par le pipeline**, jamais à la main en temps normal : la tâche
`regrouper-du-jour` du flow `ingest-feeds` vient après le tri et la purge (TD 4). Elle ne fait
quelque chose qu'au **premier passage après 7 h (heure de Paris)** s'il n'y a pas encore de run
du jour.

| Situation | Ce qui se passe |
|---|---|
| PC éteint à 7 h, rallumé à 9 h | le premier passage après le redémarrage fait le run du jour (rattrapage) |
| moins de 20 articles sur 24 h | pas de run ; un seul WARNING dans le journal du jour ; nouvel essai à chaque passage |
| serveur MLflow arrêté | pas de thèmes (ils ne seraient pas tracés) ; ligne ERROR ; nouvel essai au passage suivant. La collecte et le tri, eux, continuent. |
| erreur pendant le calcul | le run est marqué `FAILED` dans MLflow (avec l'erreur), rien en base, nouvel essai au passage suivant |
| `gazette regrouper` lancé à la main | un run immédiat, marqué `declencheur=manuel` ; il devient « les thèmes du jour » (le plus récent gagne) et compte comme le run du jour |

Les thèmes ne sont écrits en base **qu'après** la fin du run MLflow : il n'y a jamais de thèmes en
base sans run tracé.

## 4. Où lire les runs

**L'interface MLflow** : http://localhost:5000, expérience **`gazette-themes`**, un run par jour
nommé `themes-AAAA-MM-JJ`. Chaque run contient :

| Onglet MLflow | Contenu |
|---|---|
| Parameters : données | `fenetre_debut`, `fenetre_fin`, `nb_articles`, `hash_entree`, `source.<nom>` (articles par source) |
| Parameters : modèle | `modele_nom`, `modele_revision`, `version.bertopic`, `version.sentence_transformers`, `version.umap_learn`, `version.hdbscan`, `version.scikit_learn` |
| Parameters : réglages | tout `clustering.yaml` (`umap.n_neighbors`…) et son empreinte `config_empreinte` (sha256) |
| Metrics | `nb_articles`, `nb_themes`, `taille_mediane`, `part_bruit`, `silhouette`, `vecteurs_calcules`, `duree_s` |
| Artifacts | `themes.json` (noms, mots-clés, tailles), `affectations.csv` (chaque article et son thème, ou `bruit`), `clustering.yaml` tel qu'utilisé, `modele/` (BERTopic sauvegardé) |
| Tags | `declencheur` (`pipeline` ou `manuel`), `git_commit` (commit de l'image) |

La **silhouette** va de -1 à 1 : plus elle est haute, mieux les thèmes sont séparés. Elle est
calculée sur les vecteurs d'origine (sans le bruit), donc elle ne dépend pas des réglages d'UMAP,
ce qui permettra de comparer des réglages au TD 6. Elle est absente s'il y a moins de 2 thèmes.

**En base** : `regroupements` (un run par ligne, `run_id` = identifiant MLflow), `themes`,
`articles_themes` (voir [`donnees.md`](donnees.md), § 10 à 13).

**En ligne de commande** :

```bash
docker compose exec worker gazette themes             # les thèmes du jour et leur run
docker compose exec worker gazette themes 2026-12-01  # ceux d'un autre jour
docker compose exec worker gazette regrouper          # forcer un run maintenant
```

**Dans Prefect** : l'onglet Artifacts montre `themes-du-jour` (tableau des thèmes et lien vers le
run MLflow).

## 5. Refaire un run à l'identique

Deux runs donnent les mêmes thèmes si **trois choses** sont identiques, et toutes les trois sont
dans le run :

1. **les données** : même `hash_entree` (sha256 des articles, triés par id) ;
2. **les réglages** : même `config_empreinte` (sha256 de `clustering.yaml`) ;
3. **le modèle** : même `modele_revision`, et mêmes versions des bibliothèques.

Les articles entrent toujours dans le même ordre (triés par id) et la graine d'UMAP est fixée :
le reste du calcul est déterministe. Le test `test_regrouper_reproductible` le vérifie à chaque
commit.

**Pourquoi pas de registre de modèles MLflow.** Le registre n'accepte que des « modèles MLflow »
au sens strict (avec une saveur MLflow qui sait les recharger). Un dossier BERTopic est refusé
(essai fait le 01/12/2026 avec MLflow 3.18). La version du modèle est donc portée par le run
lui-même : l'artefact `modele/`, `modele_revision` et `config_empreinte`. Le modèle BERTopic
sauvegardé garde les mots-clés, la matrice c-TF-IDF et les vecteurs moyens des thèmes : il sert à
**relire et comparer** les thèmes, pas à classer de nouveaux articles (UMAP et HDBSCAN ne sont pas
sauvegardés dans ce format).

## 6. Les thèmes du jour et le run qui les a produits

*Rempli après le premier vrai run (voir la fin du TD 5).*

## 7. Relectures (pour le TD 6)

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
