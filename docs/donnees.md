# Dictionnaire des données (TD 3)

Deux structures : les **articles bruts**, en fichiers, et la table **`sources`**, dans PostgreSQL.
Au TD 3, on stocke ce que les flux publient, sans trier : le tri arrive au TD 4.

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

Alembic ajoute sa propre table, `alembic_version`, qui contient la version du schéma (`0002`).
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
