# Fiche modèle : les thèmes du jour

*Version de la fiche : 01/12/2026 (TD 6). Détails techniques : [`mlops.md`](mlops.md).*

## Ce que fait le modèle

Chaque matin (premier passage après 7 h, heure de Paris), il range les articles de presse des
24 dernières heures en **thèmes** (« grève du 1er décembre », « législatives en Espagne »…) et
donne à chaque thème un nom fait de ses mots les plus distinctifs. Les articles qui n'entrent dans
aucun thème restent dans le **bruit**. Ces thèmes sont la matière de l'édition quotidienne de la
gazette (TD 7).

Ce n'est **pas** un classifieur entraîné sur des catégories fixes : les thèmes sont découverts
chaque jour sur les articles du jour. Il n'y a pas de « bonne réponse » connue d'avance.

## Comment

1. **Vecteurs** : chaque article (titre + extrait) devient 384 nombres avec
   `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, révision figée
   `e8f8c211226b894fcb81acc59f3b34ba3efd5f42` (multilingue, léger, sur CPU). Mis en cache en base.
2. **Regroupement** : BERTopic = UMAP (réduction à 5 dimensions, graine 42) puis HDBSCAN
   (groupes d'au moins 4 articles).
3. **Nommage** : c-TF-IDF ; nom = 3 premiers mots-clés, sans accents ni mots vides.

Le modèle est **réentraîné chaque jour** : ce qui est versionné et mis en service, ce sont les
**paramètres** (`clustering.yaml`), pas un modèle figé.

## Les données

- **10 sources** (`sources.csv`) : 5 nationales (Le Monde, Libération, Le Figaro, Les Échos,
  La Croix) et 5 régionales (Ouest-France, La Voix du Nord, Sud Ouest, Le Télégramme, La Dépêche
  du Midi), par leurs flux RSS publics, toutes les 30 min.
- **Nettoyage** (TD 4, `regles.toml`) : HTML et caractères invisibles retirés, onze règles
  d'exclusion (titres vides, hors sujet, trop courts…), doublons exacts et approchés retirés.
- **Fenêtre** : articles propres publiés dans les 24 h avant le run ; au moins 20, sinon pas de
  run. Volume observé : 330 à 540 articles par jour.
- Rien n'est envoyé hors de nos machines ; le dépôt public ne contient que des vecteurs
  (`evaluation/instantane.npz`), aucun texte de presse.

## Les métriques et les seuils

Sans vérité terrain, on juge avec des métriques internes, des garde-fous et une relecture humaine
(`config/evaluation.yaml`, détails : `mlops.md` § 9) :

| Métrique | Repère (01/12/2026) | Recalé si | Alerte si |
|---|---|---|---|
| part de bruit | 12–14 % | > 40 % | > 25 % |
| part du plus gros thème | ≈ 10 % | > 25 % | > 15 % |
| nombre de thèmes | 25–47 | < 5 | écart > 50 % de la médiane sur 7 jours |
| silhouette (cosinus, sans le bruit) | 0,16 | < 0 | < 0,08 |
| relecture humaine (10 articles) | — | — | moins de 6 bien placés → revue |

Une alerte deux jours de suite → verdict `revue` (à regarder). Un run `recale` n'écrit pas ses
thèmes : ceux de la veille restent.

## Limites connues

- **Fourre-tout** : des thèmes qui mélangent des sujets sans rapport (vu le 01/12 : « who · lego
  · edition », 20 articles ; « visage · main · cours »). La silhouette ne les voit pas toujours :
  c'est le rôle de la relecture humaine.
- **Un sujet coupé en deux** : la présidentielle 2027 a donné deux thèmes (11 et 6 articles).
- **Noms parfois creux** : « acquitte · malade · avait » ; un mot vide qui manque à la liste suffit.
- **Bruit sous-estimé** : UMAP rattache souvent un article isolé au groupe le plus proche plutôt
  que de le laisser dans le bruit.
- **Titre + extrait seulement** : pas le corps des articles (non collecté), donc un article au
  titre vague est mal placé.
- **Thèmes d'une journée** : aucun lien d'un jour à l'autre (un sujet qui dure a un nouveau thème
  chaque jour).
- **Déploiement** : seuls les paramètres sont mis en service sans geste ; un changement de code
  demande de reconstruire l'image sur le serveur.

## Qui décide d'une promotion

| Étape | Qui |
|---|---|
| proposer un changement de réglages | n'importe quel membre de l'équipe, par une PR qui modifie `config/clustering.yaml` (avec un instantané à jour) |
| vérifier | la CI (job `evaluer` : seuils sur l'instantané d'hier) |
| approuver | un autre membre de l'équipe (relecture exigée par la protection de `main`) |
| promouvoir | **le merge** : le serveur met la nouvelle version en service au run suivant, l'auteur du commit est noté dans le registre |
| revenir en arrière | n'importe quel membre de l'équipe, à tout moment : `gazette retour-arriere --raison "…"` (la raison est écrite dans l'historique) |
| changer les seuils | l'équipe, par une PR qui modifie `config/evaluation.yaml` |

La version en service et son historique : `gazette versions`, ou la requête de `mlops.md` § 10.
