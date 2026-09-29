# Plan de projet — JIDAR

Source de vérité du découpage en phases. La spécification fonctionnelle
est `doc/spec/Spécification v0.12.md` (+ `Amendements.md`, A.1 → A.25) ;
ce plan organise son implémentation.

Un principe traverse tout le plan : chaque phase est démontrable par une
démo ou une table jouable, déterministe tant que la phase ne branchait pas
de LLM (pas de LLM, pas de réseau dans les tests).

## Phase 1 — Transcript (terminée)

Module `jidar.transcript` : le modèle de données commun. Événements
(locution, silence, apartés, documents), ticks et points de coupure
(voyelles, A.1/A.2/A.18), normalisation (A.4/A.7), pacing (A.6/A.16),
présent partagé et commit (A.14), troncature/interruption (I.4, III.3),
répliques denses par participant (A.24), présentation (A.5), état du jeu
porté par le cœur (A.22/A.25), protocole d'échange documenté (A.23).
Squelettes `jidar.participant.{human,llm,reactive}`. Démos déterministes
`demos/demo_transcript.py` et `demos/demo_speculation.py` (jouent le
moteur). 223 tests.

## Phase 2 — Le moteur, participants scriptés

Le moteur (`jidar.engine`) tourne en temps réel avec des participants —
humains **et** LLM — **scriptés** : pas de LLM, pas de réseau, pas d'IHM.

Livrables :
- Moteur : unique écrivain du transcript (A.14) ; horloge réelle +
  `PacingPolicy` (A.6) ; présent partagé (A.14) ; protocole A.23 dans ses
  quatre directions — référence :
  `doc/spec/Exemple d'échange moteur-participants.md` ; diffusion par
  blocs aux répliques LLM + troncature au marqueur du transcript
  (A.23/A.24) ; tampon du mot incomplet (A.17 §2) ; arbitrage (I.6) ;
  silence paramétré du moteur (A.23 §7) ; anticipation
  inter-lots/inter-segments (III.3) et interruption simulée (III.2).
- Participants scriptés (humain et LLM) derrière les interfaces de la
  phase 1 (`participant/reactive`, `participant/llm`) : comportements
  déterministes qui honorent le protocole — valident bout-en-bout
  l'échange moteur/participants.

Critères d'acceptation :
- Table en temps réel : Alice (MJ) + participants scriptés, avec
  coupure de parole, main levée, aparté secret observables.
- Démo déterministe reproductible (scénario type du document
  « Exemple d'échange »).
- Pas de LLM, pas de réseau ; tests déterministes ; ruff propre.

## Phase 3 — Participants humains avec IHM

La table devient jouable par des humains réels (les LLM restent scriptés
ou absents).

Livrables :
- IHM du participant humain : saisie réelle (II.1 — différé de frappe,
  diffusion syllabique), main levée (II.2), signal d'aparté (II.3),
  rendu de la réplique (I.1, A.5), consultation des documents (II.4).
- Tranchement des points ouverts II.4 (accès aux documents) et
  II.5 (différé de frappe / granularité syllabique).

Critères d'acceptation :
- Plusieurs humains jouent une table réelle via l'IHM ; le protocole
  A.23 de la voie humaine est honoré en conditions réelles
  (latence de frappe, interruption en cours de phrase).

## Phase 4a — Participant LLM réel, sans mémoire

Premier branchement d'un LLM (inférence locale). Pas de concept de
mémoire : le contexte du participant est le rendu de sa réplique
(A.14/A.24) + consignes de base. **Limite assumée : quand le contexte
atteint la taille maximale, le participant n'est plus fonctionnel** —
c'est la borne de la phase ; la gestion du contexte arrive en 4b.

Livrables :
- Implémentation de `SpeculativeParticipantInterface` : génération par
  segments de N tokens + `<STOP>` (III.1) ; lots de M ticks, score et
  résolution d'interruption (III.2) ; anticipation (III.3) ; pensée
  (III.4) ; appels asynchrones + rejet des réponses obsolètes (A.23).
- Convertisseur de nombres : le passage contextuel LLM (A.7 §2) remplace
  le convertisseur factice.
- Arbitrage du backend d'inférence (A.9 : vLLM vs ninfer + Qwen 3.8),
  reporté à cette phase.

Critères d'acceptation :
- Cas d'usage 1 : un MJ humain teste un one-shot avec des joueurs LLM.
- Latence perçue raisonnable (pari optimiste de l'III.3) ; l'interruption
  d'un LLM par un humain et l'inverse fonctionnent.

## Phase 4b — Participant LLM, mémoire à court terme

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

- `uv` (Python ≥ 3.13), `pytest`, `ruff` (line-length 100, E/F/W/I).
- Docstrings et commentaires français, normatifs : la spec cite le code.
- Tests et démos déterministes : pas de LLM, pas de réseau.
- Commits : messages français **sans accents**.
- Une branche par phase (`phaseN-...`), merge fast-forward sur `main`,
  push validé par l'utilisateur.
- Les amendements (`doc/spec/Amendements.md`) font foi en cas de
  divergence avec la spec d'origine.
