# Dictionnaire des données (TD 3 à TD 6)

Au TD 3, on stocke ce que les flux publient, sans trier : les **articles bruts**, en fichiers, et la
table **`sources`**, dans PostgreSQL. Au TD 4, chaque passage trie le brut : ce qu'on garde va dans
**`articles_propres`**, ce qu'on écarte dans **`rejets`** (avec la règle), et les contrôles de
qualité dans **`controles`** (§ 5 à 8). Le § 9 est le contrat de données.

## 1. Articles bruts : `data/articles_bruts/<source>/<id>.json`

Un fichier par article. `<source>` est le nom de la source en minuscules, sans accents
(`la-depeche-du-midi`). Le fichier est écrit **une seule fois** : si un article déjà collecté
reparaît dans le flux, il est compté comme *ignoré* et son fichier n'est pas modifié.

| Champ | Type | Provenance (RSS 2.0 / Atom) | Exemple | Règle |
|---|---|---|---|---|
| `id` | texte (64 caractères hexadécimaux) | calculé | `3f1c…a9` | `sha256("<source>\n<lien>")`. C'est la clé naturelle **(source, lien)**, et aussi le nom du fichier. |
| `source` | texte | `nom` dans `sources.csv` | `Le Monde` | |
| `lien` | texte (URL) | `<link>` / `<link href>` | `https://www.lemonde.fr/…` | Recopié tel quel (paramètres `utm_` compris). Un item sans lien n'est pas gardé. |
| `titre` | texte | `<title>` / `<title>` | `Ce que l'on sait de…` | Balises HTML retirées, entités décodées, espaces normalisés. Un item sans titre n'est pas gardé. |
| `resume` | texte, ≤ 300 caractères | `<description>` / `<summary>` | `Johanna Brousse est…` | HTML → texte, coupé au dernier mot entier avant 300 caractères (`…`). Vide si absent. |
| `publie_le` | date ISO 8601, UTC, ou `null` | `<pubDate>` / `<published>`, sinon `<updated>` | `2026-11-13T10:42:43+00:00` | Converti en UTC. `null` si le flux ne donne pas de date : le repli sur `recupere_le` se fera au TD 4. |
| `recupere_le` | date ISO 8601, UTC | horloge du collecteur | `2026-11-30T06:30:02+00:00` | Début du passage qui a **le premier** collecté l'article. |
| `rubrique` | texte ou `null` | 1ʳᵉ `<category>` / `<category term>` | `International` | `null` si le flux n'en donne pas (Ouest-France, par exemple). |
| `payload` | objet JSON | l'item entier, tel que lu par feedparser | `{"title": …, "links": […], …}` | Sert à retrouver un champ qu'on n'aurait pas extrait. Bornes de la feuille de route (« pas le texte intégral, pas les images, pas les commentaires ») et RGPD — **retirés :** les personnes (`author`, `authors`, `author_detail`, `contributors`, `publisher`, `publisher_detail`, `credit`), le texte intégral (`content`), les images (tous les champs `media_*` : `media_content`, `media_thumbnail`, `media_credit`… et, dans `links`, les pièces jointes `enclosure` et liens `image/*`), les commentaires (`comments`, `slash_comments`, `wfw_commentrss`). |

**Règles qui changent :** un fichier n'est jamais réécrit par la collecte. Si on interdit un nouveau
champ du payload, `gazette nettoyer-brut` l'applique aux fichiers déjà écrits (seuls les fichiers
concernés sont réécrits ; la relancer ne change plus rien).

**RSS et Atom ne nomment pas les champs de la même façon** (`pubDate` / `updated`, `description` /
`summary`, `guid` / `id`). feedparser les ramène à des noms communs, et nos fichiers n'ont qu'un
nom par champ. On ne se sert pas du `guid` comme clé : certains éditeurs le changent ou le
réutilisent.

## 2. Table `sources` (base `gazette`)

Créée par la migration Alembic `0001_sources` (`src/gazette/migrations/versions/`). Les quatre
premières colonnes sont **recopiées de `sources.csv`** à chaque passage ; les autres sont tenues
par le collecteur.

| Colonne | Type | Rôle | Règle |
|---|---|---|---|
| `nom` | `text`, clé primaire | nom de la source | colonne `nom` du CSV |
| `type` | `text` | `PQR` ou `PQN` | colonne `type` du CSV |
| `url_flux` | `text` | URL du flux | 1ʳᵉ URL de la colonne `acces` du CSV. Si elle change, le compteur, l'ETag, le Last-Modified et la dernière erreur repartent à zéro. |
| `actif` | `boolean` | collecter ou non | colonne `actif` du CSV (`oui` / `non`). Une source retirée du CSV passe à `false`. |
| `derniere_reussite` | `timestamptz` ou `NULL` | dernier passage réussi | réponse 200 lisible ou 304. `NULL` = jamais réussi. |
| `echecs_consecutifs` | `integer`, défaut 0 | échecs d'affilée | +1 à chaque passage raté, remis à 0 à la première réussite. **À 3, la source est en sommeil** : on ne l'interroge plus jusqu'à `gazette reveiller "<nom>"`. |
| `etag` | `text` ou `NULL` | validateur renvoyé par le serveur | renvoyé dans `If-None-Match` au passage suivant |
| `last_modified` | `text` ou `NULL` | date renvoyée par le serveur | renvoyée dans `If-Modified-Since` au passage suivant |
| `derniere_erreur` | `text` ou `NULL` | message du dernier échec | ex. `503 Service Unavailable (après 3 essais)`. Remis à `NULL` à la réussite suivante. *Ajout par rapport à la consigne : il dit pourquoi une source dort.* |

Alembic ajoute sa propre table, `alembic_version`, qui contient la version du schéma (`0003`).
La migration `0002_retire_articles` supprime la table `articles` du TD 2.

## 3. Journal structuré : `data/journal/collecte-AAAA-MM-JJ.jsonl`

Un fichier par jour (UTC), au format **JSON Lines** : une ligne = un objet JSON, ajoutée à chaque
passage. La même information existe en clair dans les logs Prefect (`Le Monde | ok | reçus=…`) ;
ce fichier-ci est fait pour être relu par un programme.

**Une ligne par source et par passage** (`"evenement": "source_collectee"`) :

| Champ | Type | Sens |
|---|---|---|
| `horodatage` | date ISO 8601, UTC | début du passage |
| `evenement` | texte | `source_collectee` |
| `source` | texte | nom de la source |
| `statut` | texte | `ok`, `inchange` (304), `echec` ou `sommeil` |
| `recus`, `ecrits`, `ignores` | entier | voir § 4 |
| `duree_s` | nombre | secondes, 3 décimales |
| `echecs_consecutifs` | entier | **après** ce passage |
| `erreur` | texte ou `null` | message de l'échec ; pour une source en sommeil, l'erreur qui l'a endormie |

**Une ligne de compteurs par passage** (`"evenement": "passage_termine"`) : `horodatage`,
`sources`, `ok`, `inchange`, `echec`, `sommeil`, `recus`, `ecrits`, `ignores`, `duree_s`.

Exemple : combien d'échecs par source aujourd'hui ?

```bash
python -c "import json,collections,sys; c=collections.Counter(e['source'] for e in map(json.loads, open(sys.argv[1], encoding='utf-8')) if e.get('statut')=='echec'); print(c)" data/journal/collecte-2026-11-30.jsonl
```

## 4. Ce qui compte comme quoi, dans le journal

| Mot | Sens |
|---|---|
| reçus | items présents dans le flux à ce passage |
| écrits | nouveaux fichiers créés |
| ignorés | reçus − écrits : déjà collectés, ou sans titre / sans lien |
| inchangé (304) | le serveur dit que le flux n'a pas bougé depuis notre ETag / Last-Modified : rien n'est retéléchargé |
| échec | erreur passagère (408, 429, 5xx, timeout, connexion), après 3 essais espacés de 2 s puis 4 s, **ou** erreur définitive (autre 4xx, flux illisible), sans nouvel essai |

## 5. Table `articles_propres` (TD 4)

Ce qu'on a le droit de republier dans la gazette, **rien de plus** : ni payload, ni auteur, ni texte
intégral. Créée par la migration `0003_qualite`. Une ligne = un fichier brut qui a passé toutes
les règles de `regles.toml`.

| Colonne | Type | Rôle | Règle |
|---|---|---|---|
| `id` | `text`, clé primaire | = `id` du fichier brut | c'est ce qui relie l'article à son brut (traçabilité) |
| `source` | `text` | nom de la source | |
| `lien` | `text` | URL de l'article | telle que reçue |
| `titre` | `text` | titre nettoyé | HTML et caractères invisibles retirés, encodage réparé, espaces normalisés |
| `extrait` | `text` | résumé nettoyé | ≤ 300 caractères, coupé au dernier mot entier |
| `publie_le` | `timestamptz`, jamais `NULL` | date de publication, en UTC | si le flux n'en donne pas : date de collecte |
| `date_estimee` | `boolean` | vrai si `publie_le` est la date de collecte | pour ne pas prendre une date estimée pour une vraie |
| `rubrique` | `text` ou `NULL` | 1ʳᵉ catégorie du flux, nettoyée | |
| `chemin_brut` | `text` | `articles_bruts/<source>/<id>.json` | relatif au dossier `data/` |
| `recupere_le` | `timestamptz` | date de collecte (copiée du brut) | sert aux cumuls par jour, aux contrôles C03 et C05 |
| `traite_le` | `timestamptz` | début du passage qui l'a trié | sert au « dernier passage » du rapport |

Index sur `publie_le`, `recupere_le` et `source`.

## 6. Table `rejets` (TD 4)

Ce qui a été écarté, et **pourquoi**. Mêmes colonnes d'identité que `articles_propres` (`id`,
`source`, `lien`, `titre`, `publie_le`, `chemin_brut`, `recupere_le`, `traite_le`), plus :

| Colonne | Type | Rôle |
|---|---|---|
| `regle` | `text` | la règle qui a rejeté l'article (`R07_programme_tv`…) : une seule, la première qui correspond |
| `detail` | `text` ou `NULL` | ce qu'elle a vu : `hote : programmetv.ouest-france.fr`, `publié 74 jours avant la collecte`, `Jaccard 0.92 avec Le Monde` |
| `doublon_de` | `text` ou `NULL` | pour R10 et R11 : l'`id` de l'article **gardé** dont celui-ci est la copie. Permet de compter toutes les sources d'un même sujet. |

Index sur `recupere_le`, `traite_le` et `regle`. Les règles sont décrites dans
[`docs/qualite.md`](qualite.md).

**Pourquoi deux dates (`recupere_le` et `traite_le`)** : après un `gazette retrier`, tout a le même
`traite_le`. Si les cumuls du jour se fondaient dessus, le rapport du jour compterait tout le brut
depuis le début.

## 7. Table `controles` (TD 4)

L'historique des contrôles de qualité : une ligne par contrôle et par passage.

| Colonne | Type | Rôle |
|---|---|---|
| `passage` | `timestamptz` | début du passage (clé primaire avec `controle`) |
| `controle` | `text` | `C01_aucune_date_future` … `C06_tracabilite` |
| `ok` | `boolean` | le fait est-il vérifié ? |
| `valeur` | `double precision` | ce qu'on a mesuré (nombre de cas, pire taux de rejet…) |
| `seuil` | `double precision` | le seuil, lu dans la section `[controles]` de `regles.toml` |
| `message` | `text` | explication lisible (`Ouest-France 92 % (46/50)`) |

Elle sert aussi d'**anti-spam** : l'alerte Discord ne part que si `ok` a changé depuis le passage
précédent.

## 8. Rapport de qualité : `rapports/qualite-AAAA-MM-JJ.md`

Un fichier par jour (date de Paris), **réécrit à chaque passage** et publié aussi dans l'onglet
Artifacts de Prefect (`rapport-qualite`). Contenu : dernier passage, cumul du jour, rejets par règle
(avec deux exemples), par source (⚠️ au-delà de 50 % de rejets), tableau source × règle, les cinq
rejets les plus fréquents, état des contrôles. Le dossier `rapports/` n'est pas versionné.

## 9. Contrat de données

Ce que la gazette promet à ceux qui utilisent ses données (le TD 5, l'édition du TD 6).
Les tables des thèmes (TD 5) sont décrites aux § 10 à 13, celles de l'évaluation et du
registre (TD 6) aux § 14 à 17, celle des faits divers au § 18.

**Schéma.** `articles_propres`, `rejets` et `controles` comme décrits aux § 5 à 7, les tables
des thèmes aux § 10 à 13, du registre aux § 14 à 17 et des faits divers au § 18, versionnés par Alembic (`0008`). Un changement de schéma passe par une nouvelle migration, jamais par une
modification à la main.

**Fraîcheur.** Un article publié dans un flux est dans `articles_propres` au plus tard **30 min**
après (un passage), sauf panne. Le contrôle `C05_fraicheur` sonne si aucun article n'est arrivé en
3 h alors que le flow tourne. Les **thèmes du jour** sont calculés une fois par jour, au premier
passage après 7 h (heure de Paris), sur les 24 h précédentes ([`mlops.md`](mlops.md)). Limite connue : si Docker est arrêté, le flow ne tourne plus et rien
ne sonne ; la surveillance externe est prévue au TD 8. En attendant, l'interface Prefect montre les
passages en retard.

**Rétention.**

| Donnée | Durée | Ensuite |
|---|---|---|
| fichiers bruts (`data/articles_bruts/`) | 90 jours | supprimés automatiquement à chaque passage |
| journal (`data/journal/`) | 90 jours | supprimé automatiquement |
| `rejets` | 90 jours | lignes supprimées automatiquement |
| `articles_propres` | 1 an | à purger (pas encore automatique) |
| `embeddings`, `articles_themes` | comme leur article | partent avec lui (`ON DELETE CASCADE`) |
| `regroupements`, `themes` | 1 an | à purger (pas encore automatique) ; supprimer un run supprime ses thèmes |
| `evaluations`, `relectures` | 1 an | à purger (pas encore automatique) ; supprimer une évaluation supprime ses relectures |
| `versions_modele`, `historique_versions` | toujours | jamais purgées : c'est l'historique de ce qui a tourné |
| runs MLflow (volume `mlflow`) | 1 an | à purger (pas encore automatique) |
| rapports de qualité | 1 an | à purger (pas encore automatique) |
| éditions (TD 6) | 1 mois en ligne | puis déplacées vers un stockage froid (archive compressée hors du serveur web), supprimées à 1 an. Écrit maintenant, appliqué quand les éditions existeront. |

**Ordre de purge** : les fichiers bruts d'abord, puis les rejets, **avec une heure de retard**.
Dans l'autre ordre, un fichier dont le rejet vient d'être effacé serait vu comme « pas encore
trié » et trié de nouveau ; l'heure de retard couvre les quelques secondes entre le début du
passage (`recupere_le`) et l'écriture du fichier. Le seuil de 90 jours est réglable (`[purge] jours`
dans `regles.toml`).

**Ce qu'on ne stocke pas.** Le texte intégral des articles, les images, les commentaires, aucun nom
de personne (auteur, contributeur, crédit photo), et aucun payload dans `articles_propres`. Le
payload reste seulement dans le brut, filtré (§ 1), le temps de la rétention.

**Traçabilité.** Pendant 90 jours, de tout article propre ou rejeté, on retrouve le fichier brut
(`chemin_brut`), donc l'item tel que reçu (`payload`) et la source :

```bash
docker compose exec worker gazette tracer <id>
```

Au-delà de 90 jours, le brut est purgé : il reste dans `articles_propres` la source et le lien vers
l'article d'origine, ce qui suffit à remonter à la rédaction. Le contrôle `C06_tracabilite` vérifie
la promesse des 90 jours à chaque passage.

Pour un **thème**, la traçabilité passe par le run : `themes.run_id` = l'identifiant du run MLflow,
qui contient les données (hash de l'entrée), le modèle, les réglages et les affectations.

## 10. Table `embeddings` (TD 5)

Le cache des vecteurs : un vecteur par article **et par modèle**. Créée par la migration
`0004_themes`.

| Colonne | Type | Rôle |
|---|---|---|
| `article_id` | `text` → `articles_propres.id` | l'article (supprimé avec lui) |
| `modele` | `text` | `nom@révision` du modèle ; clé primaire avec `article_id` |
| `vecteur` | `real[]` (384 nombres) | le vecteur, de longueur 1 |
| `calcule_le` | `timestamptz` | quand il a été calculé |

## 11. Table `regroupements` (TD 5)

Un run de regroupement par ligne, avec le même identifiant que dans MLflow.

| Colonne | Type | Rôle |
|---|---|---|
| `run_id` | `text`, clé primaire | identifiant du run MLflow |
| `jour` | `date` | date de Paris du run : « le run du jour » (index) |
| `fenetre_debut`, `fenetre_fin` | `timestamptz` | les articles publiés dans cet intervalle |
| `nb_articles` | `integer` | taille de l'entrée |
| `hash_entree` | `text` | sha256 des articles (triés par id) : deux runs de même hash ont vu les mêmes données |
| `nb_themes`, `part_bruit` | `integer`, `real` | les deux métriques les plus regardées (les autres sont dans MLflow) |
| `version_modele` | `text`, NULL possible | version de `gazette-themes-bertopic` au registre MLflow (migration `0005`) |
| `version` | `integer` → `versions_modele`, NULL possible | version des réglages qui a produit le run (migration `0006` ; NULL avant le TD 6) |
| `cree_le` | `timestamptz` | quand le run a été enregistré |

**Les thèmes du jour** = ceux du run le plus récent de ce `jour`. Depuis le TD 6, un run
`recale` n'a **pas** de ligne ici (ses thèmes ne sont pas écrits) : il est dans `evaluations`.

## 12. Table `themes` (TD 5)

| Colonne | Type | Rôle |
|---|---|---|
| `id` | `serial`, clé primaire | |
| `run_id` | `text` → `regroupements` | le run qui l'a produit (supprimé avec lui) |
| `numero` | `integer` | numéro BERTopic : 0 = le plus gros thème du run |
| `nom` | `text` | les 3 premiers mots-clés, sans accents (« budget · vote · deputes ») |
| `mots_cles` | `text[]` | les 10 mots-clés, du plus au moins distinctif |
| `taille` | `integer` | nombre d'articles (pour un nœud de l'arbre : tout son sous-arbre) |
| `type` | `text` | `sujet` (BERTopic) ; arbre des faits divers : `faits_divers` (racine), `departement`, `commune`, `lieu_inconnu` (migration `0007`) |
| `parent_id` | `integer` → `themes`, NULL possible | le nœud parent dans l'arbre des faits divers (NULL : sujet ou racine) |
| `departement`, `code_insee` | `text`, NULL possible | le lieu d'un nœud `departement` ou `commune` : les filtres du frontend |

Les numéros de l'arbre des faits divers commencent à 1000. Voir [`faits_divers.md`](faits_divers.md), § 3.

## 13. Table `articles_themes` (TD 5)

Tous les articles vus par un run, **bruit compris**.

| Colonne | Type | Rôle |
|---|---|---|
| `run_id` | `text` → `regroupements` | clé primaire avec `article_id` |
| `article_id` | `text` → `articles_propres` | |
| `theme_id` | `integer` → `themes`, ou `NULL` | `NULL` = bruit (l'article n'entre dans aucun thème) |
| `probabilite` | `real` | confiance de HDBSCAN dans ce rattachement (0 pour le bruit) |

## 14. Table `versions_modele` (TD 6)

Le registre : une version = un `clustering.yaml` (paramètres + modèle de vecteurs). Migration
`0006_evaluation_registre`. **Une seule** ligne `production` (index unique partiel).

| Colonne | Type | Rôle |
|---|---|---|
| `version` | `serial`, clé primaire | numéro de version (1, 2, …) |
| `empreinte` | `text`, unique | sha256 du YAML : deux YAML identiques = une seule version |
| `parametres` | `jsonb` | le YAML analysé (ce que le pipeline utilise) |
| `yaml` | `text` | le fichier tel quel (commentaires compris) |
| `statut` | `text` | `candidat`, `production` ou `retiree` |
| `origine` | `text` | `main@<sha>` (serveur), `fichier local` (développement) |
| `commit`, `auteur` | `text`, NULL possible | le commit de `main` qui l'a apportée et son auteur |
| `cree_le` | `timestamptz` | quand elle a été vue la première fois |
| `promue_le`, `par_qui` | `timestamptz`, `text` | dernière mise en service, et par qui |

## 15. Table `historique_versions` (TD 6)

Chaque changement de statut, dans l'ordre (`id`).

| Colonne | Type | Rôle |
|---|---|---|
| `id` | `serial`, clé primaire | ordre des changements |
| `version` | `integer` → `versions_modele` | |
| `de_statut`, `a_statut` | `text` | avant → après |
| `action` | `text` | `enregistree`, `promue`, `retour_arriere`, `retiree` |
| `par_qui`, `raison` | `text` | qui, et pourquoi (`--raison`) |
| `le` | `timestamptz` | quand |

## 16. Table `evaluations` (TD 6)

Une ligne par run évalué, **recalés compris**.

| Colonne | Type | Rôle |
|---|---|---|
| `run_id` | `text`, clé primaire | identifiant du run MLflow |
| `jour` | `date` | date de Paris (index) ; `max(jour)` = le dernier jour qui a eu son run |
| `version` | `integer` → `versions_modele` | les réglages utilisés |
| `verdict` | `text` | `accepte`, `revue` ou `recale` |
| `raisons` | `text[]` | lisibles : « part_bruit 0.52 > 0.40 », « alerte : … », « relecture : 4/10 bien placés » |
| `alertes` | `text[]` | codes comparés d'un jour à l'autre (dérive) : `part_bruit`, `silhouette`, `ecart_nb_themes`… |
| `metriques` | `jsonb` | toutes les métriques du run |
| `evaluation_empreinte` | `text` | sha256 de `evaluation.yaml` au moment du verdict |
| `cree_le` | `timestamptz` | `clock_timestamp()` : départage deux runs du même jour |

## 17. Table `relectures` (TD 6)

Les réponses de `gazette relire`.

| Colonne | Type | Rôle |
|---|---|---|
| `id` | `serial`, clé primaire | |
| `run_id` | `text` → `evaluations` | le run relu (supprimé avec lui) |
| `article_id` | `text` | l'article montré |
| `theme_id` | `integer`, NULL possible | son thème au moment de la relecture (NULL = bruit) |
| `reponse` | `text` | `o` (bien placé), `n`, `?` (je ne sais pas) |
| `par_qui`, `relu_le` | `text`, `timestamptz` | qui a relu, et quand |

## 18. Table `faits_divers` (TD 5)

Les articles propres reconnus comme faits divers, avec leur lieu ; ils sont écartés du
regroupement en thèmes et servis au frontend par commune ou département. Les règles et le
repérage du lieu sont décrits dans [`faits_divers.md`](faits_divers.md). Migration `0007`.

| Colonne | Type | Rôle |
|---|---|---|
| `article_id` | `text` → `articles_propres`, clé primaire | supprimé avec l'article |
| `signal` | `text` | ce qui l'a fait reconnaître : `rubrique:Faits divers`, `chemin:faits-divers`, `justice+lieu`, `mot:collision`… |
| `commune` | `text`, NULL possible | nom officiel ; NULL si seul le département est connu, ou aucun lieu |
| `code_insee` | `text`, NULL possible | code INSEE de la commune (index) : le filtre « ville » du frontend |
| `departement` | `text`, NULL possible | code (« 31 », « 2A ») (index) : le filtre « département » |
| `repere_le` | `timestamptz` | quand le classement a été fait |

Un article examiné qui n'est pas un fait divers n'a pas de ligne. Reclassé à chaque `gazette
retrier` et `gazette faits-divers --recalculer`.
