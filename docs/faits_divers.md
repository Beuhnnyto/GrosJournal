# Faits divers : repérés, localisés, écartés des thèmes

Un **fait divers** (accident, agression, disparition, procès local…) est un événement isolé : deux
faits divers n'ont en commun que leur genre ou leur lieu. Laissés dans le regroupement, ils
formaient des thèmes absurdes, rassemblés par lieu ou par genre plutôt que par événement :
« pres toulouse · toulouse · balles » (cinq faits sans rapport près de Toulouse), « viols · ancien
· faits » (une dizaine d'affaires distinctes). Run v4 du 01/12/2026, voir [`mlops.md`](mlops.md).

Ils sont donc **repérés après le tri**, **localisés** (commune et département), **écartés de
BERTopic**, et servis à part au frontend, qui affiche ceux de la ville ou du département choisi.

## 1. Repérer un fait divers

Règles dans [`config/faits_divers.yaml`](../config/faits_divers.yaml), code dans
`src/gazette/faits_divers.py` (fonctions pures, testées dans `tests/test_faits_divers.py`).
Trois signaux, du plus sûr au moins sûr ; le premier qui répond l'emporte :

| Signal (`signal` en base) | Règle | Exemple |
|---|---|---|
| `rubrique:…`, `chemin:…` | la rédaction l'a étiqueté : rubrique RSS (Faits divers, Accidents, Disparitions, Sécurité) ou `faits-divers` dans le chemin du lien | `ouest-france.fr/societe/faits-divers/…` |
| `justice+lieu` | rubrique Justice ou chemin `justice`/`police-justice`, **et** le lieu des faits est trouvé (commune ou département) | « Procès d'un instituteur … à Bordeaux » |
| `mot:…` | sans étiquette : une expression du fichier (meurtre, collision, cambriol…) **et** un lieu en France | « Meurtre de Louise, 11 ans » (Longjumeau) |

**Pourquoi la condition de lieu.** Sans elle, la justice nationale deviendrait du fait divers :
l'affaire Sarkozy, la condamnation de Robert Ménard sont des thèmes à part entière. Le **rôle**
d'une personne (« maire de Béziers ») ne compte pas comme lieu des faits ; il sert seulement à
situer un article déjà reconnu comme fait divers. Et « Kiev : cinq morts » n'a pas de lieu en
France.

**Pourquoi des expressions et pas des mots seuls.** « accident » attrapait « accident
industriel », « noyé » attrapait « noyé dans le brouillard » (essais du 01/12/2026).

## 2. Trouver le lieu

Liste officielle des 34 969 communes et 101 départements (geo.api.gouv.fr, données INSEE),
versionnée dans `config/communes.csv` et `config/departements.csv`. Pour la mettre à jour (rare :
fusions de communes) : `python3 scripts/communes.py`.

| Ordre | Où | Exemple |
|---|---|---|
| 1 | le lien, quand il porte commune et code postal (sûr) | `letelegramme.fr/morbihan/vannes-56000/…` |
| 2 | les départements cités | « dans le Tarn », « (Haute-Garonne) », « Dordogne - … » en tête de titre |
| 3 | les communes, **seulement dans des tournures de lieu** | « à Vannes », « près de Toulouse », « au Mans », « (Albi) », « Lorient : … » |

Un nom de commune n'est jamais cherché n'importe où : la France compte des communes nommées Die,
Bar, Son ou Matignon. Les homonymes de mots courants sont ignorés (`lieux.ignores`), et le lieu
d'un procès n'est pas celui des faits (« jugé à Paris », `lieux.juridictions`).

**Homonymes** (12 Sainte-Colombe) : d'abord celle du département cité, sinon la plus peuplée.
Sans commune, le département seul est gardé (« un piéton percuté dans le Finistère »).

## 3. Le cluster « Faits divers » : département > commune

À chaque run de thèmes, les faits divers de la fenêtre forment un **cluster à part**, rangé en
arbre, à côté des sujets BERTopic, dans les mêmes tables `themes` et `articles_themes` :

```
faits divers — 43                       type = faits_divers (la racine)
├─ Haute-Garonne (31) — 6               type = departement : taille = tout son sous-arbre
│  └─ Toulouse — 5                      type = commune (code_insee)
├─ Pyrénées-Orientales (66) — 5         (faits divers sans commune : rattachés au département)
│  …
└─ lieu inconnu — 5                     type = lieu_inconnu
```

Chaque fait divers est rattaché (`articles_themes`) au **nœud le plus précis** : sa commune,
sinon son département, sinon « lieu inconnu ». Les nœuds sont reliés par `themes.parent_id` et
numérotés à partir de 1000 (les sujets BERTopic restent en dessous). L'arbre est construit par
`faits_divers.arbre_faits_divers` (fonction pure, reproductible : même entrée, même arbre).

**La requête du frontend** : `db.faits_divers_du_run(conn, run_id, code_insee=…, departement=…)`.

| Choix dans le frontend | Ce qui est rendu |
|---|---|
| une ville (`code_insee`) | les faits divers de son nœud |
| un département (`departement`) | ceux de son nœud (sans commune) **et** de toutes ses communes |
| rien | tout l'arbre |

Sur le run v7 du 01/12/2026 : Toulouse → 5 faits divers ; Haute-Garonne → 6 (Toulouse + 1 sans
commune) ; Tarn → 3 (Albi, Rosières, 1 sans commune).

| | |
|---|---|
| Table `faits_divers` | le classement de chaque article, au fil de l'eau : `signal`, `commune`, `code_insee`, `departement` (voir [`donnees.md`](donnees.md), § 14) |
| Pipeline | tâche `reperer-faits-divers` du flow `ingest-feeds`, juste après le tri, sur les articles du passage |
| Run de thèmes | `articles_fenetre` exclut les faits divers de BERTopic ; l'arbre est écrit en base avec les sujets. MLflow : métriques `faits_divers_exclus`, `faits_divers_departements`, `faits_divers_communes` ; artefacts `faits_divers_arbre.json`, `faits_divers.csv` (article, lieu, signal, nœud), `faits_divers.yaml` et son empreinte |

En ligne de commande :

```bash
docker compose exec worker gazette themes                            # sujets, puis l'arbre
docker compose exec worker gazette faits-divers --commune Toulouse   # au fil de l'eau, 24 h
docker compose exec worker gazette faits-divers --departement 81
docker compose exec worker gazette faits-divers --recalculer         # après un changement des règles
```

`gazette faits-divers` lit la table `faits_divers` (à jour à chaque passage, sans attendre le run
du jour) ; l'arbre, lui, est celui du dernier run. `gazette retrier` reclasse aussi les faits
divers.

## 4. Premier bilan (01/12/2026, 15 h 30, tout le stock)

45 faits divers : 17 par rubrique, 10 par chemin, 12 par la justice avec lieu, 6 par mot-clé ;
25 avec une commune, 15 avec seulement le département, 5 sans lieu (« Disparition de Marion
Wagon » : la commune n'est ni dans le titre ni dans l'extrait). Aucune affaire nationale
(Sarkozy, Ménard, Le Pen) parmi eux.

Effet sur les thèmes : run v5 (faits divers des seules étiquettes) puis v6 (règles élargies) :
de 25 thèmes et 12 % de bruit (v4) à 27 thèmes et 8 % de bruit ; « pres toulouse · balles » et
« viols · ancien · faits » ont disparu.

**Limites connues, pour le TD 6** :
- « famille · sangliers · jean » (v6, 19 articles) rassemble des histoires humaines et de
  l'insolite local : ce ne sont pas des faits divers, mais ils ne font pas un thème non plus ;
- les sources nationales sans étiquette (La Croix, Le Monde) ne sont repérées que par mots-clés ;
- un faux positif accepté : « un an après sa garde à vue » (portrait d'un paysan, Lanvellec).
