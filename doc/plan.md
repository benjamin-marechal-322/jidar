# Plan de projet — JIDAR

Source de vérité du découpage en phases. La spécification fonctionnelle
est `doc/specification.md`, la conception `doc/conception.md`, les
comportements du moteur cas par cas `doc/moteur-cas.md` ; ce plan
organise leur implémentation.

Un principe traverse tout le plan : chaque phase est démontrable par une
démo ou une table jouable ; les tests restent déterministes, sans LLM ni
réseau, même dans les phases qui branchent un LLM.

## Phase 1 — Transcript (terminée)

Module `jidar.transcript` : le modèle de données commun (conception 2).
Événements (locution, silence, apartés, documents), ticks et points de
coupure, normalisation, rythme, présent partagé et commit, troncature,
copies denses par participant, présentation, état du jeu porté par le
cœur. Interfaces des participants (`jidar.protocol`, conception 3) et
participants scriptés. Démo déterministe `demos/demo_transcript.py`.

## Phase 2 — Le moteur, participants scriptés (terminée)

Le moteur (`jidar.engine`) tourne en temps réel avec des participants —
humains **et** LLM — **scriptés** : pas de LLM, pas de réseau, pas d'IHM.

État : le moteur, le pilote en temps virtuel et le pilote temps réel sont
écrits, apartés compris ; les cas de `doc/moteur-cas.md` et l'exemple
d'échange (conception 3.7) sont des tests ; démos `demos/demo_exchange.py`
et `demos/demo_speculation.py` (temps virtuel), `demos/demo_engine.py`
(une table en temps réel : coupure, main levée, aparté). Le pilotage des
documents est reporté (spec annexe C). Le moteur suit le modèle du tick
d'ouverture (spec I.3) : requêtes humaines numérotées, traitées à la
frontière du présent et suivies de réponses (spec II.5), priorités des
coupures (spec I.6) ; un test joue des parties tirées au hasard et en
vérifie les invariants.

Livrables :
- Moteur (conception 4, `doc/moteur-cas.md`) : unique écrivain du
  transcript ; partie réactive (présent, diffusion tick par tick au
  rythme de la `PacingPolicy`, requêtes humaines et leurs réponses) et partie
  spéculative (marqueur d'anticipation, lots, prolongement du silence,
  segments, actions LLM) ; protocole de la conception 3 sur les deux
  voies ; validation et arbitrage des actions (spec I.6) ; moteur sans
  entrées-sorties, pilote en temps virtuel et pilote temps réel.
- Participants scriptés (humain et LLM) derrière les interfaces de la
  phase 1 (`jidar.participants`) : comportements
  déterministes qui honorent le protocole — valident bout-en-bout
  l'échange moteur/participants.

Critères d'acceptation :
- Table en temps réel : Alice (MJ) + participants scriptés, avec
  coupure de parole, main levée, aparté observables.
- Démo déterministe reproductible (scénario type de l'exemple
  d'échange, conception 3.7) ; les cas de `doc/moteur-cas.md` sont des
  tests.
- Pas de LLM, pas de réseau ; tests déterministes ; ruff propre.

## Phase 3 — Participants humains avec IHM

La table devient jouable par des humains réels (les LLM restent scriptés
ou absents).

Livrables :
- IHM du participant humain : saisie réelle (spec II.1 — différé de
  frappe, mots complets, espaces insécables, perte de parole), main levée
  (II.2), attente pendant un aparté (II.3), rendu de la copie (I.1,
  conception 2.9), consultation des documents (II.4).
- Tranchement du point ouvert II.4 (accès aux documents), et du pilotage
  des documents par le protocole (spec annexe C) : création, octroi,
  révocation, gestion des accès.
- Convertisseur de nombres pour le texte des humains : le passage
  contextuel LLM (conception 2.3) remplace le convertisseur factice. Il
  utilise le service d'inférence de la phase 4a (`doc/service-llm.md`) ;
  les générations des participants LLM, elles, n'ont pas de chiffres
  (contrainte de caractères). Si la phase 3 passe avant la 4a, un
  convertisseur sans LLM peut tenir lieu d'étape.
- Deux points encore ouverts de la voie réactive (conception 3.4), à
  fixer avec le transport et l'interface : le délai d'un message dont le
  numéro manque, et ce que fait le moteur si l'interface ne renvoie pas ;
  la reconnexion d'une interface (elle donne le dernier numéro reçu ; le
  moteur renvoie la suite, ou reconstruit la copie entière à partir du
  transcript).

Critères d'acceptation :
- Plusieurs humains jouent une table réelle via l'IHM ; le protocole
  de la voie réactive (conception 3.4) est honoré en conditions réelles
  (latence de frappe, interruption en cours de phrase).

## Phase 4a — Participant LLM réel, sans mémoire

Premier branchement d'un LLM (inférence locale). Pas de concept de
mémoire : le contexte du participant est le rendu de sa copie du
transcript (conception 2.7) + consignes de base. **Limite assumée : quand le contexte
atteint la taille maximale, le participant n'est plus fonctionnel** —
c'est la borne de la phase ; la gestion du contexte arrive en 4b.

Livrables :
- Implémentation de `SpeculativeParticipant` : génération par
  segments de N tokens, le dernier terminé par le token de fin de tour (spec III.1) ; lots de M ticks, score
  et tirage des actions (III.2) ; pensée (III.4) ; le pilote temps réel
  porte les appels concurrents et le rejet des réponses obsolètes
  (conception 4.6).
- Choix du backend d'inférence, reporté à cette phase : rien dans les
  phases 1 à 3 n'en dépend. Attentes, choix arrêtés (forme des requêtes,
  interface de type `fork`, taille des contextes, deux régimes) et
  configurations étudiées : `doc/service-llm.md`. Choix provisoire :
  Gemma 4 26B A4B sur SGLang (performance : `exps/sglang_lot/` ; qualité :
  `exps/qualite_jeu/`). D'autres modèles et serveurs seront essayés : le
  participant passe par une interface indépendante du serveur et une fiche
  par modèle (`doc/service-llm.md`, § 8).

État (23 novembre 2026, complété le 27) : participant, service et adaptateur SGLang codés
(conception 7) ; fiche du modèle validée au chargement, token de fin de
tour vérifié au démarrage sur le serveur. Démo `demos/demo_llm.py` : deux
joueurs LLM face à une MJ scriptée, ou une table entièrement LLM
(`--mj-llm` : Vera, MJ LLM avec sa section de consignes et le scénario du
Sanglier Roux, et quatre joueurs) ; tests de discipline de la table
(`exps/qualite_jeu/discipline.py`). Reste : une table avec de vrais
humains (IHM, phase 3) pour les critères ci-dessous, et le pilotage des
apartés par un MJ LLM (conception 6). Question ouverte : la qualité de la
table à 5 LLM — avec les
textes de `data/`, elle tombe dans une boucle de coupures ; la meilleure
configuration d'essai (série `coupures`, forme `question`, exposant 0,1)
n'est pas passée dans `data/`, et la piste « penser avant de parler »
toucherait la spec (`exps/qualite_jeu/README.md`, « Vers une table à 5 LLM
qui se tient ») ; ces deux points attendent, décision de Benjamin du 23
novembre.

Du 24 au 25 novembre : **règle de tokenisation** (les prompts assemblés
par morceaux sont tokenisés comme le texte entier ; réglage `saut_de_ligne`
de la fiche ; conception 7.3) et **génération continue** de la parole et de
la pensée (chaque génération reprend le prompt de départ et les tokens bruts
déjà générés ; le mot inachevé attend en réserve ; un caractère coupé en
octets repart de sa famille ; validité des flux par version de la copie ;
pensée en ticks de tokens générés, annotation à la fin du mot ; spec III.1,
III.4, III.9 ; conception 7.4). Muse Glimmer 30B, essayé comme serveur
candidat, est écarté pour sa qualité de jeu ; Gemma 4 26B A4B reste le
choix provisoire.

Du 25 au 27 novembre, d'autres couples serveur et modèle (`doc/service-llm.md`
§ 7, `exps/cache_ecarts/` étapes K à P) : Ministral 3 14B, Nemotron 3.5
Lightning (calcul faux de SGLang 0.5.23 avec le cache ou en lot), gpt-oss-20b
et Mistral Small 3.1 24B sont écartés. Un cache en NVFP4 multiplie la
capacité par 3 à 4 pour un bruit modéré, mais SGLang 0.5.23 ne le sert qu'aux
modèles à attention ordinaire (et calcule faux pour Qwen3.8, hybride).
**Qwen3.8-27B**, réessayé avec le participant actuel, dans sa version W4A16
(cache en fp8) : 168 049 tokens, temps réel tenu à deux participants LLM (pas
à quatre), bruit du même ordre que Gemma, et les meilleures décisions
mesurées dans la configuration d'essai du 15 novembre (série `coupures`,
forme `question`, exposant 0,1), où sa parole tient (elle reste vide ou
coupée avec les textes de `data/`). Le choix entre Gemma et Qwen3.8 attend
la démo à cinq LLM. La démo finit désormais par une vue d'ensemble de la
partie, pensées comprises (`render_overview`, conception 2.9 ; `--vue F`
l'écrit au fil de la partie).

Le 28 novembre : **enregistrement des parties et visionneuse** (conception
8) — la démo enregistre la partie (`--enregistrement`) : vue d'ensemble en
morceaux datés, et pour chaque LLM ses prompts et les sorties brutes du
modèle ; `demos/visionneuse.html` la fait revoir frontière par frontière.
C'est l'outil pour comprendre Gemma et Qwen3.8 et itérer sur les consignes
et les profils ; le choix entre eux, et la configuration d'essai à passer
dans `data/`, attendent ces parties. Une partie enregistrée se **reprend**
(conception 4.7, 8.5 ; spec, annexe C) : là où elle s'était arrêtée, ou à
une frontière choisie dans la visionneuse, pour rejouer un moment suspect,
consignes et profils changés au besoin. Mesure du même jour
(`exps/cout_enregistrement/`) : l'enregistrement ne coûte presque rien au
serveur ; une partie à 5 LLM sur Qwen3.8 reste très lente (10 s de jeu en 20
minutes, avec les textes de `data/` et leur boucle de coupures).

Le 29 novembre : **optimisation des réglages de jeu par le modèle**
(conception 9, `exps/optimisation/`). Préalables : un exposant correctif par
action et par situation (spec III.2), des réglages de jeu complets dans un
fichier à part de la fiche du modèle (conception 7.5), cinq scénarios et la
table LLM en bibliothèque (`jidar.table`). Puis la boucle : des candidats de
départ — six variantes de styles éloignés et les réglages existants —, et à
chaque génération des candidats écrits par le modèle au vu des meilleurs,
joués sur les mêmes scénarios, jugés par le modèle critère par critère,
classés par impression d'ensemble (par fronts de Pareto jusqu'au 1er décembre) ; un carnet d'enseignements récrit à chaque
génération. Premiers essais sur Gemma le 29 novembre : le juge est précis,
mais toutes les parties tournent au ping-pong de coupures, Gemma avance à un
tiers du temps réel, et le serveur s'effondre sous la charge (cause en cours
d'étude : `exps/limites_sglang/`). Le 30 novembre : exposant de « couper » à
0,01 dans toutes les configurations de départ (`exps/calibrage_coupures/`),
parties de deux à cinq participants (scénarios pour un à quatre joueurs),
borne en temps réel contrôlée à chaque événement. Le 1er décembre : réponses
du générateur contraintes à leur format, et génération en deux temps (un
appel pour les intentions, puis les candidats en parallèle ; conception 9.4),
juge averti que la partie est coupée à durée fixe, vue du juge arrêtée au
présent, et rejugement d'une optimisation sans la rejouer (conception 9.6).

**Dépendance des probabilités à l'état du cache** : diagnostic clos le 23
novembre (`exps/cache_ecarts/`, `doc/service-llm.md` § 9) : ni bug de SGLang
ni de Gemma 4, mais le bruit de calcul des modèles fortement quantifiés ;
défaut accepté pour l'instant (il allonge les expériences, qui doivent répéter
leurs mesures). Le cahier des charges du service LLM est au § 4 de
`doc/service-llm.md`.

Review complète du code et de la doc, du 16 au 22 novembre 2026, en huit
étapes : tous les constats sont corrigés ou reportés dans la doc (chantiers
de la spec, annexe C ; points ouverts de la phase 3 ci-dessus ; § 9 de
`doc/service-llm.md`) ; ses documents de travail, temporaires, sont
supprimés. La suite se fait sur la branche `phase4a-llm`.

Critères d'acceptation :
- Cas d'usage 1 : un MJ humain teste un one-shot avec des joueurs LLM.
- Latence perçue raisonnable (pari optimiste de l'III.3) ; l'interruption
  d'un LLM par un humain et l'inverse fonctionnent.

## Phase 4b — Participant LLM, mémoire à court terme

Piste étudiée et non retenue (13 novembre 2026) : générer le segment suivant
d'une locution pendant que les lots du segment en cours sont réglés. Gain
estimé : environ 600 ms de calcul par segment (3 lots d'environ 140 ms, puis
une génération d'environ 170 ms) ramenées vers 420 ms ; utile seulement sans
humain (avec des humains, l'anticipation garde déjà plus de 3 fois d'avance
sur la diffusion, d'après les durées mesurées dans `exps/participant_llm/` :
environ 600 ms de calcul pour un segment de 16 tokens, qui se diffuse en
plusieurs secondes), et le gain fond quand les requêtes
de la mémoire occupent le serveur. Coût : le moteur accepterait une
génération avec un lot en attente, le participant des appels concurrents, et
un segment anticipé serait jeté à chaque action pendant le segment courant.

La session longue devient possible : le contexte est géré, plus seulement
borné.

Livrables :
- Graphes de souvenirs et de connaissance (III.5.a/b/c) ; création de
  souvenirs (III.5.b).
- Sélection par pertinence et rappels en cours de session (III.6),
  scoring et rebuild au seuil S_max (III.6) — remplace la limite de
  4a ; prise de note (III.7) ; processus de fond (III.8) ; calibrage
  des paramètres N/M/P/Q/R/S_max/S_cible (III.9).
- Points ouverts de l'annexe C : seuils de scoring, reformulation des
  expressions clés, fractionnement au rebuild, consolidation légère.

Critères d'acceptation :
- Une session de jeu longue (plusieurs heures de contenu) reste
  cohérente : le participant se souvient des événements antérieurs de la
  session sans dérive ni perte.

## Phase 4c — Participant LLM, mémoire long terme

La mémoire traverse les sessions : un personnage conserve qui il est
d'une partie à l'autre.

Livrables :
- Persistance de la mémoire entre sessions (export/import des graphes de
  souvenirs et de connaissance).
- Normalisation de la mémoire entre deux sessions : consolidation
  lourde (III.5.a — principe acté, mise en œuvre à spécifier),
  ré-agrégation des portions récentes (point ouvert annexe C).

Critères d'acceptation :
- Deux sessions de jeu consécutives : le personnage reprend sa
  connaissance (et uniquement elle) — ni amnésie, ni contamination par
  des sessions étrangères.

## Phase 5 — Écriture et validation autonomes de scénario

L'activité complète du §0.4 : le MJ LLM conçoit, teste et maîtrise.

Livrables :
- Écriture de scénario : production du graphe de connaissance d'un MJ
  (traçabilité §0.4, III.5.c).
- Validation de scénario : boucle écrite → simulée avec des joueurs LLM
  → révisée ; mécanisme d'analyse et de révision post-partie
  (point ouvert annexe C).
- Maîtrise devant des joueurs humains (réutilisation de la phase 3).

Critères d'acceptation :
- Cas d'usage 2 complet : un MJ LLM conçoit un one-shot, le joue seul
  avec des joueurs LLM jusqu'à ce qu'il le juge solide, puis le
  maîtrise en direct devant des humains.

## Conventions du projet

Elles sont dans `CLAUDE.md` (outils, langue, tests, personnages, git,
expériences). La documentation décrit l'état courant, sans historique :
l'historique est dans git.
