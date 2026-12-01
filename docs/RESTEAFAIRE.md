# Reste à faire

État au 01/12/2026, branche `td6-evaluation` (PR #5, CI verte). Référence : la consigne des TD
(`Sujet/consigne.md`) et la fiche d'épreuve du bloc 3. Cocher au fur et à mesure.

Ce qui tourne déjà : collecte toutes les 30 min (TD 3), tri, contrôles et rapport de qualité
(TD 4), thèmes du jour tracés dans MLflow (TD 5), verdict, registre, promotion par la CI et retour
arrière (TD 6). Ce qui n'existe pas encore : l'édition, la production sur Azure, la supervision,
l'IaC de prod.

---

## 0. Tout de suite

- [ ] Relire puis merger la PR #5 (`td6-evaluation` → `main`).
- [ ] Ruleset de `main` (admin du dépôt) : passer `required_approving_review_count` de 0 à 1, comme
      l'annoncent `CONTRIBUTING.md` et `docs/ci-cd.md`.
- [ ] **Demander le crédit Azure for Students** (GitHub Student Developer Pack, adresse efrei.net,
      école « French School of Electronics and Computer Science ») : la validation prend plusieurs
      jours et le TD 7 en a besoin. Un abonnement pour l'équipe, ouvert par un·e membre qui invite
      les autres.
- [ ] Mettre à jour son dossier local : `git checkout main && git pull` (le `main` local avait 5 PR
      de retard).

## 1. Reliquats des TD 1 à 6

| TD | Fichier | À faire |
|---|---|---|
| 1 | `docs/cadrage.md` | Remplir « Équipe » et « Dépôt ». Remettre le schéma à jour : brut en un fichier JSON par article (pas JSONL gzip), noms des thèmes par mots-clés (pas de LLM), MLflow, pas encore de Caddy ni de Prometheus |
| 2 | `CONTRIBUTING.md` | Aligner sur la pratique (branches `tdN-…`, commits « TD n : … », merge commits) ou l'inverse |
| 3 | `docs/qualite.md` | Les dix pollueurs de chaque membre (seul Liam a rempli sa liste, « à valider ») |
| 4 | `docs/qualite.md` | « Journal des ajustements » : au moins une règle ajustée après trois matins de rapports |
| 4 | `docs/qualite.md` | « Alerte déclenchée pour de vrai » : faire sonner l'alerte Discord et la consigner |
| 5 | `docs/mlops.md` § 8 | Relecture des thèmes de deux journées (bon, absurde, hypothèse) |
| 6 | `docs/mlops.md` § 12 | Exécuter un retour arrière sur la stack de l'équipe et le consigner (date, versions, raison) |
| 6 | table `relectures` | Une relecture humaine enregistrée (`gazette relire`) |

Points faibles repérés pendant l'analyse, à traiter si on a le temps :

- [ ] `par_qui` vaut `inconnu` pour `retour-arriere` et `promouvoir` lancés dans le conteneur :
      passer `--par` ou définir `USER` dans le worker.
- [ ] Une nouvelle version passe en `production` avant d'avoir été évaluée. Si elle est recalée sur
      les vraies données, elle reste en service : la garder `candidat` jusqu'à son premier run
      accepté, ou revenir en arrière automatiquement.
- [ ] Deux numérotations pour une même version (registre en base v1 = MLflow v3) : afficher les deux
      dans `gazette versions`.
- [ ] Exactement 4 PQR et 4 PQN actives : une source en sommeil et on passe sous le minimum. Ajouter
      une source de secours de chaque type.
- [ ] `bin/test` saute les tests PostgreSQL et le job `evaluer` : le faire tourner avec un Postgres
      jetable, comme la CI.
- [ ] Image de 2,9 Go (torch CPU) : ça compte pour le coût et le temps de déploiement sur Azure.

## 2. TD 7 — l'édition, publiée à 7 h depuis Azure

**À préparer avant la séance**
- [ ] Choisir le format de l'édition (un seul en v1 : HTML statique, markdown, mail ou JSON) et en
      faire une maquette à la main sur les thèmes d'hier, commitée dans le dépôt.

**Génération**
- [ ] Gabarit de l'édition : la date, les thèmes classés par taille, pour chacun son nom et 3 à
      5 titres avec leur source et leur lien. En pied : nombre d'articles, de sources PQR et PQN,
      heure de génération, version du modèle.
- [ ] Archive : chaque édition conservée (`editions/AAAA-MM-JJ.html` ou une table `editions`) ;
      l'édition du jour a une URL stable.

**Contrôles en sortie, bloquants**
- [ ] Fraîcheur (aucun article de plus de 24 h), aucun thème vide, aucun lien en double, au moins
      N articles et M sources, génération terminée avant 7 h 30.
- [ ] Chaque contrôle testé avec une édition fabriquée pour être refusée. Une édition refusée n'est
      pas publiée, et le refus est écrit dans un journal.
- [ ] Schéma de l'édition documenté et versionné dans `docs/donnees.md` (le contrat de sortie).

**Enchaînement planifié**
- [ ] Un flow Prefect dédié, planifié à 7 h : regroupement évalué → édition → contrôles →
      publication. Aujourd'hui les thèmes se déclenchent au « premier passage après 7 h » de la
      collecte : en faire un déploiement à part.
- [ ] La collecte et le nettoyage continuent toute la journée (toutes les 30 à 60 min).
- [ ] Premières métriques : durée de chaque étape, volumes, heure de publication.

**Azure, décrit dans `infra/`**
- [ ] Comparer au moins deux options par besoin (enchaînement quotidien, base, édition publique :
      coût mensuel, effort d'exploitation, ce qu'on sait faire) et écrire le choix dans
      `docs/infra.md`. Vérifier dans le portail les régions autorisées par l'abonnement.
- [ ] Choisir l'outil d'IaC (Bicep ou Terraform/OpenTofu) et déployer depuis `infra/` : rien de
      cliqué.
- [ ] Budget sur l'abonnement et alerte de coût, posés en code. Estimer le coût mensuel **avant**
      de déployer : le crédit de 100 $ doit tenir jusqu'au jury.
- [ ] Déploiement du code sans geste manuel. Aujourd'hui seuls les réglages arrivent tout seuls
      (`CONFIG_DEPUIS`) ; le code demande un `git pull` puis `docker compose up --build`. Il faut
      aller de l'image `ghcr.io` publiée par la CI jusqu'à la prod.
- [ ] Prefect et MLflow n'ont pas d'authentification : ils ne doivent pas être exposés sur Internet.
- [ ] Délai commit → édition mesuré une fois (un commit anodin, suivi jusqu'à l'édition qui
      l'embarque) et écrit dans `docs/ci-cd.md`.
- [ ] Inventaire des ressources dans `docs/infra.md` : région, taille (CPU, mémoire, disque),
      réseau, coût estimé et coût réellement consommé.

**Exploitation**
- [ ] `docs/journal.md` (journal de bord) ouvert, avec sa première entrée : la mise en service.
      Une entrée par incident ou geste d'exploitation : date, ce qui s'est passé, ce qu'on a fait,
      ce qu'on a changé.
- [ ] `docs/exploitation.md` : comment relancer, où sont les journaux, un·e responsable par semaine
      qui lit chaque matin le rapport de qualité, l'édition et le coût consommé.

**Fin de séance** : demain à 7 h, une édition publiée depuis Azure sans geste humain, ou refusée
par les contrôles avec une trace qui dit pourquoi.

## 3. TD 8 — la supervision

- [ ] Choisir cinq métriques métier en équipe : articles par source, taux de rejet par règle,
      nombre de thèmes, heure de publication, âge du plus vieil article de l'édition…
- [ ] Les exposer sur un endpoint `/metrics` (ou en push), avec les durées par étape et les
      compteurs par source et par règle, et un collecteur qui les ramasse. Comparer les outils
      d'Azure et les nôtres déployés sur Azure (l'ingestion de journaux se paie), et noter le choix
      dans `docs/infra.md`.
- [ ] Journaux JSON avec un identifiant de run de bout en bout (le journal JSON Lines de la
      collecte existe ; l'étendre à toutes les étapes).
- [ ] Tableau de bord **exporté et provisionné en code**, avec ces lignes :
  - la gazette aujourd'hui : publiée ? à quelle heure ? combien d'articles et de thèmes ?
  - une ligne par étape, une par source ;
  - la machine : CPU, mémoire, disque, taille de la base, coût consommé du crédit ;
  - le modèle sur 30 jours : silhouette, part de bruit, nombre de thèmes, verdict, version en
    service ;
  - les SLO et les indicateurs de sécurité et de conformité.
- [ ] SLO écrits et mesurés : « édition publiée avant 7 h 30 au moins 95 % des jours », « articles
      de moins de 24 h ». Au TD 10, il faudra dire s'ils ont été tenus.
- [ ] Indicateur de sécurité : secrets détectés = 0 (GitGuardian tourne déjà sur les PR) ou images
      avec une CVE critique = 0 (scan d'image dans la CI, par exemple Trivy).
- [ ] Indicateur de conformité : items bruts au-delà de la rétention = 0 (la purge à 90 jours
      existe), extraits plus longs que la limite = 0.
- [ ] Au moins deux alertes en règles versionnées, avec destinataire (le webhook Discord existe) et
      runbook, déclenchées pour de vrai : « pas d'édition à 7 h 30 », « aucune collecte réussie
      depuis 2 h », « plus de 50 % de rejets sur une source ». En bonus : « run recalé ou dérive
      deux jours de suite ».
- [ ] `docs/runbook.md` : pour chaque alerte, le symptôme, les vérifications, les gestes, qui
      prévenir.
- [ ] Sauvegarde : dump quotidien planifié de la base et des éditions, puis une restauration sur une
      base vide, consignée au journal (durée, ce qui manquait).
- [ ] Panne simulée, une seule et courte (couper la base ou faire échouer le modèle) : chronométrer
      le temps avant l'alerte et le retour à la normale ; consigner.
- [ ] Limites CPU et mémoire posées à partir des mesures, justifiées dans `docs/exploitation.md`.
- [ ] Accès restreint : secrets injectés, base non exposée, tableau de bord derrière un mot de
      passe, un rôle de base par usage (la collecte écrit, l'édition lit). Aujourd'hui tout passe
      par le seul utilisateur `gazette`.
- [ ] Pendant l'intersession : chaque alerte reçue va dans le journal. Lister tout ce qui a été
      cliqué : c'est la matière du TD 9.

## 4. TD 9 — tout en code, reconstruction de zéro

- [ ] Chaque élément cliqué trouve sa description : base, ordonnancement, tableau de bord en JSON,
      alertes, stockage, DNS… Plus un `infra/README.md`.
- [ ] Secrets :
  - inventaire, sortie du dépôt (et de l'historique Git si besoin, avec rotation), injection
    documentée, `.env.example` à jour ;
  - aujourd'hui `docker-compose.yml` met `gazette` comme mot de passe Postgres par défaut : en prod,
    aucun défaut ;
  - en prod, les secrets dans Key Vault ou dans les secrets GitHub ;
  - la CI se connecte à Azure par fédération d'identité (OIDC), sans secret stocké longtemps.
- [ ] Chiffrement en transit (TLS vers les sources, l'édition, la base) et au repos (base,
      sauvegardes) : vérifié, pas supposé, et écrit dans `docs/infra.md`.
- [ ] Une commande reconstruit tout (`bin/deploy`, `make deploy` ou `tofu apply`), et
      `docs/deploiement.md` est écrit pour quelqu'un qui ne connaît rien au projet.
- [ ] Reconstruction de zéro sur un **deuxième groupe de ressources** (pas la prod), chronométrée
      par un·e membre qui ne l'a pas écrite ; compter ce qu'elle coûte pendant qu'elle tourne.
      Faire aussi suivre `docs/deploiement.md` à une autre équipe.
- [ ] Dev et prod ne diffèrent que par des variables.
- [ ] Dérive vérifiable en une commande (`terraform plan` ou `az deployment what-if`) ; la revue de
      la dérive et des secrets planifiée (fréquence, qui) dans `docs/exploitation.md`.
- [ ] Inventaire mis à jour avec le coût réel lu dans la gestion des coûts, et une optimisation
      proposée et chiffrée (en euros, en minutes de reconstruction, en ports fermés) dans
      `docs/infra.md`.

## 5. TD 10 et évaluation

D'après la fiche d'épreuve du bloc 3 : dossier écrit 40 % (dont 15 % pour la certification DP-700
et 25 % pour le rapport, compétences C7.1 à C8.2), jury 60 %.

- [ ] **Rapport technique**, remis à la fin du TD 10 : choix méthodologiques, outils utilisés,
      résultats obtenus. Suivre le plan de la page Évaluation de la plateforme et partir des
      `docs/` : le commencer dès le TD 9.
- [ ] **Démo de bout en bout en 8 min, chronométrée** : une édition publiée, un retour arrière, une
      alerte, une reconstruction, depuis la prod.
- [ ] **Jury** : 30 min (15 min de présentation, 15 min d'échange), présentation collective et note
      individuelle. Chacun·e doit pouvoir défendre les choix et les résultats, y compris les SLO
      tenus ou non, les coûts et les incidents du journal de bord.
- [ ] Certification DP-700 : à passer à part (15 % de la note).

## 6. Où on en est, TD par TD

| TD | Sujet | État |
|---|---|---|
| 1 | Cadrage, sources, architecture | ✅ (entête et schéma à mettre à jour) |
| 2 | Socle, conteneurs, CI | ✅ |
| 3 | Collecte planifiée | ✅ |
| 4 | Nettoyage, qualité | ✅ code ; 🟠 alerte et ajustements à consigner |
| 5 | Thèmes, runs tracés | ✅ code ; 🟠 relectures |
| 6 | Évaluation, registre, retour arrière | ✅ code et CI ; 🟠 retour arrière et relecture à consigner |
| 7 | Édition à 7 h sur Azure | ⬜ |
| 8 | Supervision, alertes, sauvegarde | ⬜ |
| 9 | IaC, secrets, reconstruction | ⬜ (seul `docker-compose.yml` existe) |
| 10 | Rapport, démo, jury | ⬜ |
