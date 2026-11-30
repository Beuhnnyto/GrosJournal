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
