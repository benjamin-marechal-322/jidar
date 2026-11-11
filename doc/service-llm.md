# Service LLM — attentes et choix

Ce que le participant LLM (spec partie III) attend du service d'inférence, et
les choix arrêtés avec Benjamin pendant la préparation de la phase 4a
(novembre 2026). Les mesures qui les étayent sont dans `exps/` ; les notions
générales (KV cache, préfixe, batching) dans `references/inference-llm.md`.

## 1. Les deux usages du LLM

- **Génération** (III.1) : le participant qui a la parole produit la suite de
  sa locution, par segments de N tokens terminés par `<STOP>` s'il a fini.
  Génération de texte ordinaire.
- **Décision d'action** (III.2) : sur un lot de M ticks, M requêtes
  indépendantes par participant, une par frontière. Chacune se termine par la
  consigne `<act>` et les actions envisageables, numérotées ; on lit la
  probabilité des numéros au premier token de réponse, puis on tire.

Les M requêtes d'un lot ne diffèrent que par leur fin : le contexte du
participant jusqu'au début du lot, puis le texte du lot jusqu'au tick k, puis
la consigne. Tout l'enjeu est de ne calculer le contexte commun qu'une fois.

## 2. Forme des requêtes

- **Contexte qui ne fait que s'allonger** : rien de ce qui est écrit ne change
  ensuite (pas d'horodatage, durée figée d'un silence terminé, ajouts en fin) ;
  seul le dernier événement, en cours, évolue. Les reconstructions (III.6) sont
  les seuls moments où l'on recalcule.
- **Consigne de tâche en fin de contexte** : `<generate>` ou `<act>`, expliquées
  dans les consignes de début.
- **Forme A, en tokens** : le gabarit de chat du modèle est appliqué de notre
  côté (fichiers du tokenizer du modèle), la tokenisation est faite par nous,
  de façon incrémentale, morceau par morceau, et le serveur reçoit des numéros
  de tokens en complétion brute. Raisons : contrôle exact de ce que voit le
  modèle, stabilité du préfixe par construction, changement de modèle par une
  simple fiche de configuration, et coût : un serveur qui reçoit du texte
  retokenise tout le contexte à chaque requête (mesuré : 543 ms par lot à
  50 000 tokens en texte contre 221 ms en tokens).
- **Interface de type `fork`** entre le participant LLM et le service : « voici
  le tronc, voici M fins, donne-moi les probabilités de ces tokens ». Chaque
  serveur l'implémente à sa façon ; le participant ne dépend d'aucun serveur.

Restent à trancher, avec le format des prompts : génération signalée par
`<generate>` ou par simple continuation du transcript ; liste des actions
complète à chaque requête, ou numérotation fixe dans les consignes et seuls
les numéros autorisés en fin.

## 3. Attentes envers le service

Exigences :

- probabilités de tokens choisis (les numéros d'action) au premier token de
  réponse — indispensables au calibrage ;
- prompt sous forme de numéros de tokens, sans gabarit ni raisonnement ajouté
  par le serveur ;
- réutilisation d'un préfixe quelconque, y compris pour des requêtes arrivant
  ensemble ;
- traitement simultané des P × M requêtes courtes d'un lot et d'une génération
  en cours ;
- assez de mémoire pour garder résidents les contextes des P participants,
  plus une réserve de reconstruction (§ 4) ;
- arrêt sur `<STOP>`, annulation d'une génération ;
- frais fixes par requête faibles (§ 5).

Souhait : sessions côté serveur permettant de revenir à une position de token
et d'y brancher plusieurs suites (évite de renvoyer le contexte).

Contraintes de la machine de Benjamin : RTX 5090 (32 Go, architecture
SM120), 64 Go de RAM, Windows ; serveur sous Docker (WSL2).

## 4. Taille des contextes

Contexte d'un participant LLM, en quatre parties :

1. consignes et personnalité du joueur, éventuellement connaissances du monde
   et des règles — fixe, en tête ;
2. sélection de souvenirs, issue de la dernière reconstruction ;
3. sélection de documents, issue de la dernière reconstruction ;
4. conversation récente, entremêlée de souvenirs (créés ou rappelés), de
   documents et de pensées.

Une reconstruction a lieu quand la conversation récente atteint environ
30 minutes ; elle la ramène à environ 15 minutes. Elle ne recalcule que les
parties 2 à 4, la partie 1 restant en cache.

Ordres de grandeur estimés (à mesurer sur une vraie partie) : 150 à 250 tokens
par minute de jeu, balisage compris ; contexte de 15 000 à 33 000 tokens au
moment d'une reconstruction.

Hypothèse de travail retenue : **30 000 tokens au plus par participant,
20 000 après reconstruction**. Pendant le passage à la version reconstruite,
le participant a deux contextes quelques secondes ; on compte donc **30 000
tokens par participant plus une réserve de 20 000**, et deux participants ne
font jamais ce passage en même temps. Le contexte du MJ sera peut-être plus
gros (scénario, secrets).

## 5. Deux régimes

- **Avec des humains** : temps réel. Un lot n'est diffusé qu'une fois réglé
  par tous les participants LLM, et il est soumis pendant la diffusion du lot
  précédent (III.3) : ses réponses doivent arriver avant la fin de cette
  diffusion, soit en moins de M ticks (0,5 s pour M = 5), sans quoi la
  diffusion s'arrête en attendant.
- **Sans humain** (cible : 5 LLM, un MJ et quatre joueurs) : pas de temps
  réel, la partie peut tourner en temps virtuel ; l'anticipation n'y est
  jamais démentie. Contraintes : durée totale raisonnable, et pas de recalcul
  de contexte (cache).

Le serveur peut être configuré différemment selon le régime : pour la
latence, ou pour le débit et la tenue du cache.

**Loi de charge** : un participant pose une question par frontière, soit une
requête par participant et par tick, quelle que soit la taille M des lots. Le
coût mesuré dépend surtout du nombre de requêtes, peu de la taille du
contexte (environ 15 ms par requête sur la configuration de § 6) : 5
participants à des ticks de 0,1 s occupent environ 80 % du GPU.

## 6. Configurations étudiées

Serveur retenu pour les essais : **SGLang**. C'est le seul qui coche toutes
les exigences et qui sauvegarde l'état des modèles hybrides tous les 64
tokens (vLLM : blocs de 784 tokens pour Qwen3.8, cache de préfixe hybride
expérimental ; llama.cpp : une copie du contexte par requête parallèle ;
ninfer : endpoints de chat seulement et probabilités refusées dans la version
lue). Probabilités des tokens choisis par `token_ids_logprob`, prompt en
tokens, cache de préfixes en arbre, sessions avec retour en arrière.

Ce qui départage les modèles, à cinq participants : le cache KV par token, et,
pour les modèles hybrides (couches d'attention linéaire), les emplacements
d'état réservés par requête en cours, qui limitent les requêtes simultanées et
évincent les contextes du cache quand ils manquent.

Mesures (`exps/sglang_lot/`, détail et commandes dans son README), cinq
participants, M = 5 :

| | Qwen3.8-27B | Qwen3.6-35B-A3B | Gemma 4 26B A4B |
|---|---|---|---|
| Type | dense hybride | MoE hybride, 3 Md actifs | MoE à fenêtre glissante, 4 Md actifs |
| Cache disponible | 86 000 tokens | 334 000 | 318 000 |
| Lot à 30 000 tokens | ne tient pas | 248 ms | 209 ms |
| Contextes recalculés | oui | oui, à 30 000 | aucun |
| Génération seule | 68 tok/s | 97 à 109 tok/s | 125 à 129 tok/s |

- Qwen3.8-27B tient le temps réel avec 2 participants à 40 000 tokens, pas la
  cible à cinq.
- Gemma 4 26B A4B tient la cible (5 × 30 000 + 20 000) avec une large marge et
  sans recalcul, et les lots restent sous le budget du temps réel, sauf
  pendant une reconstruction.
- Qwen3.6-35B-A3B tient la cible en mémoire, mais sa réserve d'états a encore
  provoqué un recalcul ; davantage d'emplacements (peu coûteux pour ce modèle)
  reste à essayer.

Le choix du modèle dépend désormais de la qualité de jeu, à évaluer sur nos
propres prompts (à concevoir). Classements publiés, à titre indicatif :
Qwen3.8-27B suit le mieux les règles ; Gemma 4 31B est apprécié en jeu de rôle
mais cède trop au joueur ; rien de précis sur les deux MoE.
