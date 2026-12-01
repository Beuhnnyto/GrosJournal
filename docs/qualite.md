# Ce qui n'a rien à faire dans une gazette (préparation du TD 4)

**Consigne :** une fois que la collecte a tourné quelques jours, chacun regarde le brut « avec
l'œil du TD 4 » et note **dix items** qui ne devraient pas finir dans l'édition :
publi-reportage, horoscope, programme TV, jeu, titre vide…

Ces exemples serviront à écrire les règles de filtre du TD 4. Pour chacun, noter **pourquoi**
il faut l'exclure, et **quelle règle** l'attraperait sans retirer de vrais articles.

## Fouiller le brut

```bash
# combien d'articles par source, et lesquelles ont dormi ?
docker compose exec worker gazette etat

# les titres d'une source, du plus récent au plus ancien (depuis la racine du dépôt)
python -c "import json,pathlib,sys; d=[json.loads(p.read_text(encoding='utf-8')) for p in pathlib.Path('data/articles_bruts', sys.argv[1]).glob('*.json')]; [print(a['recupere_le'][:16], a['rubrique'], '|', a['titre']) for a in sorted(d, key=lambda a: a['recupere_le'], reverse=True)]" le-monde

# chercher un mot dans tous les titres et résumés
grep -ril "horoscope" data/articles_bruts/
```

## Relevés

Recopier le tableau ci-dessous, une fois par personne.

### _Prénom_

| # | Source | Titre | Lien (ou `id`) | Pourquoi l'exclure | Règle proposée |
|---|---|---|---|---|---|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |
| 4 | | | | | |
| 5 | | | | | |
| 6 | | | | | |
| 7 | | | | | |
| 8 | | | | | |
| 9 | | | | | |
| 10 | | | | | |

*Exemple de règle :* « rubrique = `Horoscope` », « titre commençant par `PUBLI-` »,
« lien contenant `/jeux/` », « titre de moins de 3 mots ».

### Liam (pré-rempli à partir du brut du 30/11 — à valider)

| # | Source | Titre | Lien (ou `id`) | Pourquoi l'exclure | Règle proposée |
|---|---|---|---|---|---|
| 1 | Ouest-France | « Un si grand soleil » : les résumés en avance des épisodes du feuilleton de France 3… | `programmetv.ouest-france.fr/feuilleton/…` | résumé de feuilleton, pas de l'actualité | `R07_programme_tv` (hôte `programmetv.*`) |
| 2 | Le Figaro | « Canon français » : « Elle a trouvé les mots justes », Pascal Praud félicite Sonia Mabrouk… | `tvmag.lefigaro.fr/programme-tv/actu-tele/…` | actualité des plateaux télé, site TV du Figaro | `R07_programme_tv` (hôte `tvmag.*`) |
| 3 | La Dépêche du Midi | La Dépêche du Midi lance son espace jeux : à vos neurones, prêts, jouez ! | `8cb659bd13f4…` | autopromotion d'un espace de jeux, datée du 16/10/2025 | `R04_perime` (et `R08_jeux_concours`) |
| 4 | La Dépêche du Midi | CARTE. Prix des carburants : tarifs, stations et bornes de recharge… | `271eec6f651a…` | page de service du 17/09/2026 remise dans le flux | `R04_perime` |
| 5 | Le Monde | Savez-vous ce qui émet un peu ou beaucoup de CO₂ : prendre l'avion, manger de la viande… | `4d7b94a60ff2…` | quiz des Décodeurs du 17/02/2025, ressorti dans le flux | `R04_perime` |
| 6 | Le Télégramme | Météo en Bretagne : un ciel couvert, quelques rafales jusqu'à 50 km/h et de la douceur ce lundi | `letelegramme.fr/bretagne/…/meteo-en-bretagne-…` | bulletin quotidien répétitif | `R09_meteo` |
| 7 | Ouest-France | Rima Hassan condamnée à six mois de prison avec sursis pour apologie du terrorisme, sans peine d'inéligibilité | `ouest-france.fr/politique/…` | mêmes mots exactement que le titre du Monde | `R10_doublon_exact` (`doublon_de` = Le Monde) |
| 8 | La Dépêche du Midi | Rima Hassan condamnée à six mois de prison avec sursis pour apologie du terrorisme | `ladepeche.fr/2026/11/30/…` | mêmes mots exactement que le titre de La Croix | `R10_doublon_exact` (`doublon_de` = La Croix) |
| 9 | Ouest-France | SaintéLyon 2026. Plusieurs participants victimes de vols de leurs affaires de course | `ouest-france.fr/sport/running/…` | **à garder**, mais le titre contient un caractère invisible (`﻿`) qui casse les comparaisons | pas une règle : retiré au nettoyage (`retirer_invisibles`) |
| 10 | Le Figaro | Approuvez-vous le projet d'alliance des droites en Espagne ? | `861450130a7c…` | sondage auprès des lecteurs, résumé vide | aucune pour l'instant : à décider après trois matins de rapports |

## Règles d'exclusion (TD 4)

Les règles vivent dans [`regles.toml`](../regles.toml), lu à chaque passage. Elles s'appliquent
**dans l'ordre**, et la première qui correspond rejette l'article : chaque rejet porte une seule
règle, et le rapport le compte une seule fois. Les règles par motif ne regardent **jamais** les
paramètres d'un lien (`?utm_source=…`) : `utm_source=fluxpublicactu` figure dans tous les liens
Ouest-France, et une règle « publi » qui le verrait rejetterait la source entière.

Chaque règle a deux tests dans `tests/test_regles.py` : un cas qui doit être rejeté, et un cas
proche qui doit être gardé.

### R01_titre_vide
- **Écarte :** un titre vide, ou sans aucune lettre une fois nettoyé (`…`, `—`).
- **Pourquoi :** un article sans titre ne peut ni être lu ni être regroupé par thème au TD 5.
- **Exemple réel :** aucun pour l'instant ; le contrôle C02 surveille qu'il n'en passe pas.
- **Garde :** un titre court qui contient des lettres (`Jeu 2`).

### R02_encodage_casse
- **Écarte :** un titre ou un résumé qui contient encore `Ã©`, `â€` ou `�` après la tentative de
  réparation automatique.
- **Pourquoi :** du texte illisible dans l'édition ; les mots abîmés faussent aussi les
  comparaisons de titres.
- **Exemple réel :** aucun `Ã©` vu pour l'instant. Le `﻿` invisible trouvé dans un titre
  Ouest-France (« SaintéLyon 2026. ﻿Plusieurs participants… ») n'est pas rejeté : il est
  **retiré** au nettoyage, et l'article est gardé.
- **Garde :** les accents normaux (`Décision`), et le texte qu'on a su réparer.

### R03_date_future
- **Écarte :** un article daté de plus de 60 min (`tolerance_minutes`) après sa collecte.
- **Pourquoi :** l'horloge ou le fuseau de l'éditeur est faux ; l'article se retrouverait en tête
  de toutes les éditions à venir.
- **Exemple réel :** aucun pour l'instant ; le contrôle C01 le surveille.
- **Garde :** un petit décalage d'horloge (45 min), et les articles sans date (on prend alors la
  date de collecte, avec `date_estimee = vrai`).

### R04_perime
- **Écarte :** un article publié plus de 7 jours (`jours`) avant sa collecte.
- **Pourquoi :** la gazette répond à « de quoi parlent les rédactions **aujourd'hui** ». Les
  éditeurs remettent de vieux contenus dans leur flux.
- **Exemples réels :** la carte des prix des carburants de La Dépêche (17/09/2026, collectée le
  30/11) ; « La Dépêche du Midi lance son espace jeux » (16/10/2025) ; un quiz CO₂ du Monde
  (février 2025).
- **Garde :** un article de 6 jours, et les articles sans date.

### R05_publi
- **Écarte :** publi-reportage, « contenu sponsorisé », « contenu partenaire », « en partenariat
  avec », chemin `/partenaire/` ou `/partenaires/`. Regardé dans le titre, la rubrique et le chemin.
- **Pourquoi :** de la publicité, pas de l'information.
- **Exemple réel :** aucun dans le brut actuel ; la règle vient de la consigne.
- **Garde :** « Un sondage **publié** lundi », et tous les liens `?utm_source=fluxpublicactu`.

### R06_horoscope
- **Écarte :** horoscope, astrologie (titre, rubrique, chemin).
- **Pourquoi :** contenu de service récurrent, pas une actualité.
- **Exemple réel :** aucun dans le brut actuel ; la règle vient de la consigne.
- **Garde :** « astronomie ».

### R07_programme_tv
- **Écarte :** les sites `programmetv.*` et `tvmag.*`, « programme TV », « résumés en avance des
  épisodes ».
- **Pourquoi :** guides et feuilletons télé : ils n'ont rien à faire dans une revue de l'actualité.
- **Exemples réels :** « « Un si grand soleil » : les résumés en avance des épisodes du feuilleton
  de France 3 » (`programmetv.ouest-france.fr`) ; « « Canon français » : … Pascal Praud félicite
  Sonia Mabrouk… » (`tvmag.lefigaro.fr`).
- **Garde :** « Le programme de la gauche pour 2027 ».

### R08_jeux_concours
- **Écarte :** mots fléchés, mots croisés, sudoku, quiz, jeu-concours, « espace jeux », chemin
  `/jeux/` (mots entiers seulement).
- **Pourquoi :** des jeux, pas des articles.
- **Exemple réel :** « La Dépêche du Midi lance son espace jeux : à vos neurones, prêts, jouez ! »
  (également périmé : R04, placée avant, l'attrape en premier).
- **Garde :** « Les **jeunes** et l'emploi », et la rubrique « Jeux olympiques » du Figaro (chemin
  `/sports/jeux-olympiques/…`, qui ne contient pas `/jeux/`).

### R09_meteo
- **Écarte :** les titres qui **commencent** par « Météo ».
- **Pourquoi :** bulletins quotidiens répétitifs, sans valeur pour « de quoi parle-t-on ».
- **Exemple réel :** « Météo en Bretagne : un ciel couvert, quelques rafales jusqu'à 50 km/h… »
  (Le Télégramme).
- **Garde :** un vrai article sur une tempête, même rangé dans `/meteo/` : « Grèce : ferries à
  l'arrêt, coupures de courant… » (Sud Ouest).

### R10_doublon_exact
- **Écarte :** un article dont le titre a **exactement les mêmes mots** (accents, ponctuation, ordre
  et mots vides ignorés) qu'un article déjà gardé, toutes sources, à moins de 48 h.
- **Pourquoi :** la même dépêche recopiée par plusieurs titres ; on n'en garde qu'une.
- **Trace :** le rejet garde `doublon_de` (l'id de l'article gardé), pour pouvoir compter toutes
  les sources qui en ont parlé.
- **Exemples réels :** Ouest-France reprend mot pour mot le titre du Monde sur la condamnation de
  Rima Hassan ; La Dépêche reprend celui de La Croix.
- **Garde :** le plus ancien des deux.

### R11_doublon_approche
- **Écarte :** un titre presque identique à un article déjà gardé (à moins de 48 h). La mesure est
  l'indice de Jaccard : mots en commun ÷ mots distincts des deux titres. Seuils : **0.85** entre
  sources différentes, **0.6** dans une même source. Chaque article déjà gardé est jugé à **son**
  seuil, et l'article est rattaché au plus ressemblant de ceux qui le dépassent (au plus ancien en
  cas d'égalité) : un article d'une autre source à 0.8 ne masque pas un doublon de la même source
  à 0.7 (`test_r11_meme_source_pas_masque_par_une_autre_source`).
- **Pourquoi :** une reprise à peine retouchée. Le seuil est **haut** exprès : deux rédactions qui
  écrivent chacune leur titre sur le même sujet restent toutes les deux (c'est l'information « six
  titres en parlent »), et le TD 5 les regroupera.
- **Trace :** `doublon_de` et le détail (`Jaccard 0.92 avec Le Monde`).
- **Exemples réels :** Le Monde et La Croix sur Rima Hassan sont à 0.82 : **gardés tous les deux**.
  Les deux titres « Législatives en Espagne » de La Croix sont à 0.45 : deux articles différents,
  gardés.

## Journal des ajustements

Après avoir lu le rapport (`rapports/qualite-AAAA-MM-JJ.md`) trois matins de suite, noter chaque
règle modifiée dans `regles.toml` :

| Date | Règle | Ce que j'ai changé | Pourquoi (ce que le rapport montrait) |
|---|---|---|---|
| | | | |

## Alerte déclenchée pour de vrai

La consigne demande d'avoir vu l'alerte sonner une fois. Méthode : `taux_rejet_max = 0.05` dans
`regles.toml`, un passage (🔴 reçu sur Discord), puis remettre `0.8` (✅ au passage suivant).

| Date | Contrôle | Message reçu | Retour à la normale |
|---|---|---|---|
| | | | |
