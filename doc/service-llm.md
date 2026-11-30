# Service LLM — attentes et choix

Ce que le participant LLM (spec partie III) attend du service d'inférence, et
les choix arrêtés avec Benjamin pendant la préparation de la phase 4a
(novembre 2026). Les mesures qui les étayent sont dans `exps/` ; les notions
générales (KV cache, préfixe, batching) dans `references/inference-llm.md`.

## 1. Les deux usages du LLM

- **Génération** (III.1) : le participant qui a la parole produit la suite de
  sa locution, par segments de N tokens ; le dernier se termine par le token
  de fin de tour du modèle.
  Génération de texte ordinaire.
- **Décision d'action** (III.2) : sur un lot de M ticks, M requêtes
  indépendantes par participant, une par frontière. Chacune se termine par la
  consigne `<agir>` et les actions envisageables, numérotées ; on lit la
  probabilité des numéros au premier token de réponse, puis on tire.

Les M requêtes d'un lot ne diffèrent que par leur fin : le contexte du
participant jusqu'au début du lot, puis le texte du lot jusqu'au tick k, puis
la consigne. Tout l'enjeu est de ne calculer le contexte commun qu'une fois.

## 2. Forme des requêtes

- **Contexte qui ne fait que s'allonger** : rien de ce qui est écrit ne change
  ensuite (pas d'horodatage, durée figée d'un silence terminé, ajouts en fin) ;
  seul le dernier événement, en cours, évolue. Les reconstructions (III.6) sont
  les seuls moments où l'on recalcule.
- **Consigne de tâche en fin de contexte** : `<parler>`, `<penser>` ou `<agir>`,
  expliquées dans les consignes de début (§ 3).
- **Forme A, en tokens** : le gabarit de chat du modèle est appliqué de notre
  côté, et le serveur reçoit des numéros de tokens en complétion brute. Le
  prompt est tokenisé de façon incrémentale, morceau par morceau, pour éviter
  les tokenisations redondantes ; le service d'inférence en a la charge —
  avec SGLang, par son `/tokenize`, qui sert aussi à découvrir le gabarit (un
  serveur qui n'en offrirait pas demanderait un fichier de tokenizer dans son
  adaptateur). Raisons : contrôle exact de ce que voit le
  modèle, stabilité du préfixe par construction, changement de modèle par une
  simple fiche de configuration, et coût : un serveur qui reçoit du texte
  retokenise tout le contexte à chaque requête (mesuré : 543 ms par lot à
  50 000 tokens en texte contre 221 ms en tokens).
- **Interface de type `fork`** entre le participant LLM et le service : « voici
  le tronc, voici M fins, donne-moi les probabilités de ces tokens ». Chaque
  serveur l'implémente à sa façon ; le participant ne dépend d'aucun serveur.

## 3. Format des prompts

Arrêté avec Benjamin le 12 novembre 2026 ; premier jet des textes et
comparaison des variantes dans `exps/qualite_jeu/`.

- **Trois niveaux distincts** : l'assistant (le modèle), le participant qu'il
  anime (Yoko, par exemple) et le personnage que ce participant joue. Les
  participants LLM se savent IA et l'assument : leur profil ne leur prête
  aucune vie hors de la table. Les personnages sont attribués en cours de
  partie, dans la conversation, comme à une vraie table.
- **Message système : consignes génériques**, identiques pour tous les
  participants d'un même rôle — tronc commun (transcript, rythme, tâches,
  savoir-vivre de la table), puis section propre au rôle (joueur ; MJ à
  écrire ; séparation non arrêtée). Identique pour tous, ce début de contexte
  n'est gardé qu'une fois dans le cache du serveur.
- **Message utilisateur** : le profil du participant (personnalité, manière de
  jouer, rien de propre à une partie), puis le transcript, puis la balise de
  tâche.
- **Balises de tâche en français** (spec 0.3) : `<parler>`, `<penser>`,
  `<agir>`.
- **`<parler>` et `<penser>`** : le transcript complet, balises comprises, est
  côté utilisateur ; sa dernière ligne est la locution (ou la pensée) en cours,
  au moins son en-tête `[Zorro parle]`, suivie du marqueur `<ta parole>` (ou
  `<ta pensée>`) qui dit où s'insère la réponse. La réponse de l'assistant est
  pré-remplie avec les douze derniers mots ou balises du transcript, à travers
  les lignes, retours à la ligne gardés ; la consigne demande de les reprendre
  puis de continuer, sans balise. Le pré-remplissage finit à la fin d'un mot,
  sans espace : le tokenizer de Gemma (comme la plupart) attache l'espace au
  début du token suivant (`exps/tokenisation/`), et une espace finale isolée
  dégrade la génération. Symétriquement, une parole générée doit commencer
  par une espace : la contrainte l'impose, pour qu'elle ne prolonge pas le
  dernier mot du pré-remplissage. Pré-remplir avec la seule locution en cours faisait
  répéter mot pour mot une phrase précédente (`exps/qualite_jeu/`, T11). Les tokens
  générés sont contraints à un jeu de caractères autorisé : ni crochets, ni
  chevrons, ni symboles, ni chiffres. La locution se termine par le token de
  fin de tour du modèle (spec III.1).
- **`<agir>`** : la réponse est un numéro ; on lit les probabilités des numéros
  autorisés, telles quelles : une réponse hors de la liste vaut « ne rien
  faire » (spec III.2 ; renormalisées jusqu'au 30 novembre 2026).
- **Pas de marque de la position du présent** pour `<agir>` : le transcript
  s'arrête au présent, ce que disent les consignes.
- **Le rythme des questions** (une dizaine par seconde) est indiqué dans les
  consignes (spec III.2).

Variantes à comparer dans l'expérience de qualité : forme de `<agir>` (liste
complète avec libellés et « ne rien faire » en premier ; numéros autorisés
seuls, la numérotation étant fixée dans les consignes ; balise seule) ;
pré-remplissage avec ou sans les balises.

Conséquences :

- les nombres des locutions LLM sont écrits en toutes lettres par
  construction ; le convertisseur de nombres (conception 2.3) ne sert qu'au
  texte des humains ;
- phase 4b : l'attribution du personnage vit dans la conversation ; après une
  reconstruction, elle doit survivre par les souvenirs, ou par une fiche de
  personnage remise comme document.

## 4. Attentes envers le service : cahier des charges

La grille pour juger tout couple modèle et serveur (établie avec Benjamin le
23 novembre 2026). Pour chaque attente : le critère, ce qui le mesure, et
l'état de la configuration provisoire (§ 8 : Gemma 4 26B A4B en NVFP4 sur
SGLang).

**Capacité**

- **Contexte** : 30 000 tokens par participant LLM, plus une réserve de
  20 000 pour une reconstruction (une à la fois, § 5), MJ compris. La table
  sans humain (ci-dessous) fixe le nombre : 110 000 tokens pour 3
  participants LLM (minimum), 170 000 pour 5 (cible). Mesure : `exps/sglang_lot/` (cache disponible, contextes
  recalculés). Configuration provisoire : 318 000 tokens, aucun recalcul.

**Vitesse**

- **Temps réel, dès qu'un humain est à la table** : au moins 2 participants
  LLM (pour que la partie ne soit pas un face-à-face entre un joueur et un
  MJ), quels que soient leurs rôles ; si possible 4. Les réponses aux
  questions d'un lot arrivent avant la fin de la diffusion du lot précédent,
  qui dure M ticks (0,5 s pour M = 5), et la génération va plus vite que la
  diffusion (§ 6). Mesure : `exps/sglang_lot/`. Configuration
  provisoire : lots de 209 ms à 5 × 30 000 tokens, génération à 125 tokens/s ;
  le budget est dépassé pendant une reconstruction.
- **Sans humain** : au moins 3 participants LLM en temps virtuel, 5 en cible ;
  durée totale raisonnable, sans recalcul de contexte.

**Interface du serveur** (toutes tenues par SGLang)

- probabilités de tokens choisis (les numéros d'action) au premier token de
  réponse ;
- prompt sous forme de numéros de tokens, sans gabarit ni raisonnement ajouté
  par le serveur ;
- réutilisation d'un préfixe quelconque, y compris pour des requêtes arrivant
  ensemble ;
- traitement simultané des n × M requêtes courtes d'un lot (n participants
  LLM, lots de M ticks) et d'une génération en cours, avec des priorités sans
  préemption ;
- arrêt sur le token de fin de tour, annulation d'une génération (avec
  SGLang, le token de fin de tour doit faire partie des tokens de fin du
  modèle servi : conception 7.2) ;
- génération contrainte à un jeu de caractères (expression régulière) ;
- frais fixes par requête faibles (§ 6) ;
- souhait : sessions côté serveur permettant de revenir à une position de
  token et d'y brancher plusieurs suites (évite de renvoyer le contexte).

**Probabilités**

- **Reproductibilité** : à état du cache égal, le même résultat, au bit près
  (tests, débogage, rejouer une situation). Mesure : `exps/cache_ecarts/`
  (variantes `froid` et `froid-bis`). Configuration provisoire : tenue. vLLM
  ne la tient pas avec des modèles quantifiés.
- **Stabilité** (souhait) : les écarts dus à l'état du cache et aux requêtes
  voisines restent petits devant ceux qui changent une décision. Pas de
  valeur cible pour l'instant : on mesure l'écart moyen en log-probabilité sur
  les récits de `exps/cache_ecarts/` (environ 0,01 pour un modèle dense en
  bf16, 0,1 pour les modèles fortement quantifiés mesurés). Un bruit sans biais ne fausse pas le modèle (la
  moyenne des probabilités reste pertinente), mais il rend une réponse isolée
  moins pertinente et oblige à beaucoup plus de répétitions pour mesurer :
  les expériences sont plus longues. Configuration provisoire : non tenue
  (environ 0,1, sans biais, § 9) : défaut accepté pour l'instant.

**Qualité du modèle** (mesures : `exps/qualite_jeu/`, `discipline.py`)

- **Répondre par des numéros** : des distributions exploitables, dans le bon
  ordre, ni trop tranchées ni à côté de la question. Configuration
  provisoire : ordre juste, distributions très tranchées (exposant correctif
  peu efficace sur une question isolée).
- **Comportement humain** : français oral naturel, paroles variées, discipline
  de table (main levée, pas de boucle de coupures), rôle tenu (joueur ou MJ),
  conduite conforme au profil, IA qui s'assume. Configuration provisoire :
  paroles justes mais courtes et peu variées ; boucle de coupures dans une
  table à 5 LLM.

**Matériel** : inférence locale sur la machine de Benjamin : RTX 5090 (32 Go,
architecture SM120), 64 Go de RAM, Windows ; serveur sous Docker (WSL2). Cette
contrainte écarte beaucoup de modèles et de quantifications (le noyau d'une
quantification peut manquer pour SM120, ou pour l'architecture du modèle).

**Usages à venir**, sur le même GPU : le convertisseur de nombres du texte des
humains (phase 3), les processus de la mémoire et les reconstructions
(phase 4b, débit de préremplissage), l'écriture et la révision de scénarios
(phase 5, longues générations).

## 5. Taille des contextes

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

## 6. Deux régimes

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
contexte (environ 15 ms par requête sur la configuration de § 7) : 5
participants à des ticks de 0,1 s occupent environ 80 % du GPU.

## 7. Configurations étudiées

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

Qualité de jeu, mesurée sur nos prompts (`exps/qualite_jeu/`, détail et
synthèse dans son README) :

| | Gemma 4 26B A4B | Qwen3.6-35B-A3B | Qwen3.8-27B |
|---|---|---|---|
| Moment d'agir | ordre juste ; distributions très tranchées, exposant correctif peu efficace sur une question isolée (en partie, k = 0,1 éteint la boucle de coupures) | trop prompt ; répond à la place de celui qu'on interroge | ordre juste ; exposant efficace |
| Locutions | justes, courtes, peu variées | riches, variées | souvent coupées ou vides, en partie à cause de la précision réduite |

### Candidats à étudier (recherche du 23 novembre 2026)

Repérés sur le web pour la grille du § 4 ; rien n'est mesuré ici, sauf
mention. Deux leçons du § 9 orientent le tri : l'arrondi des activations sur
4 bits et les experts amplifient le bruit des probabilités ; un modèle dense
en bf16 est calme. Un modèle dense dont seuls les poids sont quantifiés
(W4A16), ou quantifié en 8 bits, devrait donc l'être aussi : c'est à
vérifier. Pour chaque candidat, la mémoire de contexte par token se calcule
d'après sa configuration (couches, têtes, fenêtre glissante) avant tout essai.

**Serveurs**

| Serveur | Ce qui nous intéresse | À vérifier, limites |
|---|---|---|
| SGLang 0.5.23 (référence) | toute l'interface du § 4 ; reproductible à état du cache égal ; optimisations dédiées aux cartes SM120 (Muse Glimmer) | un seul noyau d'experts NVFP4 sur SM120 ; pas de Gemma 4 26B A4B en W4A16 (experts GELU refusés) |
| vLLM 0.34 | sert les checkpoints que SGLang refuse (W4A16 de Gemma) ; mode invariant au lot (`VLLM_BATCH_INVARIANT`, cartes de capacité 8.0 et plus) ; calcul interne de probabilités de tokens choisis (API de scoring) | l'API d'une requête ne rend que les meilleurs tokens ; pas reproductible à froid avec des noyaux quantifiés ; cache hybride grossier (Qwen3.8 : blocs de 784 tokens) |
| TensorRT-LLM | rétention du cache par plages de tokens, avec priorités (garder les consignes) ; tourne sur RTX 5090 | plus lent que vLLM sur un banc d'octobre 2026 (Qwen3.8 NVFP4, 32 requêtes) ; probabilités de tokens choisis et prompt en tokens à vérifier |
| llama.cpp (`llama-server`) | cache unique partagé entre requêtes (`--kv-unified`), cache de prompts en mémoire centrale ; redémarrages reproductibles au bit près ; toute la gamme GGUF (Q8_0, Q6_K, Q4_0 des QAT de Gemma) ; grammaires | débit avec beaucoup de requêtes courtes simultanées ; `n_probs` ne rend que les meilleurs tokens |
| ExLlamaV3 + TabbyAPI | batching continu, attention paginée ; quantification EXL3 de 2 à 8 bits, cache quantifié | probabilités, prompt en tokens, cache partagé entre requêtes : à vérifier ; projet en publication continue |
| LMDeploy (TurboMind) | cartes RTX 50 prises en charge ; AWQ et cache de préfixe ensemble | TurboMind ne gère pas l'attention à fenêtre glissante (exclut Gemma 4, gpt-oss, Muse Glimmer ; reste le moteur PyTorch) |
| TokenSpeed (LightSeek, MIT) | conçu pour les charges agentiques, cache de préfixe hybride | pensé pour les grands déploiements ; carte grand public à vérifier |
| imp | moteur écrit pour la seule RTX 5090, NVFP4 natif, mode déterministe | expérimental, un seul auteur ; point de comparaison seulement |

Ollama (bâti sur llama.cpp) est écarté : il tient mal les requêtes
concurrentes.

**Modèles denses** (bruit attendu faible avec une quantification douce ou des
poids seuls ; plus lents, contexte plus coûteux par token)

- **Gemma 4 31B et 12B, versions QAT de Google** (entraînées pour la
  quantification, juin 2026) : W4A16 au format compressed-tensors pour vLLM
  (31B, 12B, E4B, E2B ; 17 à 19 Go pour le 31B), Q4_0 en GGUF pour toute la
  famille. **Mesuré (23 novembre, `exps/cache_ecarts/`, étape F)** : Gemma 4
  31B QAT W4A16 sur vLLM est calme (écart moyen de 0,003 à 0,013, comme un
  dense en bf16) et reproductible à froid. **Mais sa capacité ne tient pas** :
  vLLM annonce 17 280 tokens de cache. Estimation d'après la configuration
  (5 couches à fenêtre glissante de 1 024 tokens pour une globale ; clés et
  valeurs communes dans les couches globales) : 31B, 60 couches dont 10
  globales, 16 têtes de clés et valeurs (256 dimensions) dans les couches à
  fenêtre, 4 (512) dans les globales, soit environ 800 Kio par token de fenêtre
  et 40 à 80 Kio par token de contexte en bf16, pour 6 à 7 Go libres après les
  poids (une vingtaine de Go) : même en fp8, 3 participants LLM tiennent tout
  juste au mieux. 12B, 48 couches dont 8 globales, 8 têtes (256) et 1 (512) :
  environ 320 Kio et 8 à 16 Kio, pour environ 18 Go libres (poids d'environ
  8 Go) : 5 participants LLM tiennent largement, même en bf16. **Gemma 4 12B
  QAT W4A16, mesuré le 24 novembre** (`exps/cache_ecarts/`, étape G) : calme
  (écart moyen de 0,010 à 0,017) et reproductible à froid sur vLLM ; 139 583
  tokens de cache annoncés par vLLM en bf16, au-dessus du minimum de 3
  participants LLM (le fp8 doublerait la capacité). Premier candidat à tenir
  la stabilité et la mémoire. SGLang 0.5.23 ne charge pas ce checkpoint
  (tailles de poids incompatibles). **Vitesse sur vLLM, mesurée le 24
  novembre** (`exps/sglang_lot/`) : 249 536 tokens de cache en bf16 avec
  `--max-model-len 32768` (au-dessus de la cible de 170 000) ; aucun contexte recalculé, génération à
  120-130 tok/s, mais des lots trop lents pour le temps réel à 30 000 tokens
  (436 ms à 2 participants pour un budget de 0,5 s, 760 ms à 4, 951 ms à 5 ;
  387 ms à 5 × 12 000) : il conviendrait à la table sans humain, pas encore
  à la table avec humains. Le noyau d'attention que vLLM impose à Gemma 4
  (`TRITON_ATTN`, faute de FA4 pour des têtes de 256 et 512) en est la cause ;
  `--max-num-batched-tokens 8192` n'y change rien. **Gemma 4 12B quantifié en
  FP8 au chargement sur SGLang** (étape I, 24 novembre) : 207 765 tokens, lots
  rapides (218 ms à 2 × 30 000, 313 ms à 4), mais bruit presque égal à celui
  du NVFP4 (0,06 à 0,09), génération à 35-40 tok/s et contextes évincés dès 4
  participants à 30 000 tokens. Écarté : les activations en 8 bits amplifient
  aussi. Les quantifications des poids seuls ne se chargent pas dans SGLang
  0.5.23 pour ce modèle : QAT de Google (tailles de poids), torchao (option
  retirée de cette version), bitsandbytes (chargeur de Gemma 4) ; l'AWQ
  `mattbucci/gemma-4-12B-AWQ` annonce des correctifs du chargeur nécessaires.
  **Gemma 4 12B en bf16 sur SGLang, mesuré le 24 novembre** (étape H, et
  `exps/sglang_lot/`) : 2,6 Go de cache seulement ; le cache en fp8 triple le
  bruit (0,03 à 0,05) ; à `--swa-full-tokens-ratio 0.06`, 156 000 tokens
  globaux mais 9 400 de fenêtre, trop peu pour garder cinq contextes : chaque
  lot les recalcule (10 s) ; génération à 57 tok/s. Écarté. Gemma 4 31B : 4e des modèles ouverts au classement français
  d'EuroEval (septembre 2026), meilleur de sa taille en écriture créative
  (EQ-Bench Creative Writing v3) ; environ 120 000 tokens de contexte en
  4 bits sur la carte (3 participants LLM, tout juste). Gemma 4 12B : calme en
  bf16 (§ 9), bien placé en écriture créative, contexte large en 4 bits.
- **Ministral 3 14B** (Mistral, décembre 2025, Apache 2.0) : français, poids
  en FP8 (tient sur 24 Go) ; variante de raisonnement en tête du classement
  européen de BenchLM (août 2026). La variante sans raisonnement est celle qui
  nous concerne.
  **Mesuré le 25 novembre** (poids chargés en bf16 par SGLang, qui ignore le
  FP8 annoncé ; `exps/cache_ecarts/` étape K, `exps/qualite_jeu/`) : pas de
  fenêtre glissante, environ 160 Kio de cache par token, 73 723 tokens
  seulement ; bruit intermédiaire (0,02 à 0,05) ; décisions qui ne
  distinguent pas celui à qui l'on s'adresse (Xéna parle à 0,99 quand le MJ
  s'adresse à Walter) et guerre de coupures en partie ; MJ meilleur que Muse.
  **Écarté.** L'adaptateur a appris à cette occasion le gabarit de Mistral
  (conversation finie par une réponse refusée) et ses tokens spéciaux, que
  le serveur ne reconnaît pas écrits en texte (conception 7.3).
- **Mistral Small 3.2 24B, Magistral Small 24B** : références locales pour le
  français (Small 3.2 : 7e sur EuroEval) ; en 4 bits pour tenir.
- **Muse Glimmer 30B** (Meta, août 2026, Apache 2.0) : dense, trois couches à
  fenêtre glissante pour une globale, plus de 100 langues ; en tête des
  modèles de taille « bureau » en écriture créative avec Qwen3.8-27B ; SGLang
  le sert avec des optimisations pour SM120 (NVFP4, GGUF, bf16 fournis). **Mesuré le 24 novembre en INT4 W4A16**
  (`RedHatAI/Muse-Glimmer-30B-INT4`, SGLang 0.5.23, cache en bf16 ;
  `exps/cache_ecarts/`, étape J, et `exps/sglang_lot/`) : calme (0,009 à
  0,016) ; 274 516 tokens globaux et 41 177 de fenêtre (poids : 21,4 Go, tour de
  vision comprise ; cache : environ 13 Kio par token global, 39 Kio par token de
  fenêtre) ; lots de 140 ms à 2 × 30 000 et de 221 ms à 4 × 30 000, génération
  comprise (mode `groupe`) ; génération à 71-73 tok/s. Avec
  `--language-model-only` (tour de vision non chargée) et
  `--swa-full-tokens-ratio 0.35` : 349 403 tokens globaux, 122 291 de fenêtre,
  et **5 participants à 30 000 tokens tiennent le temps réel** (lots de 268 à
  321 ms, génération comprise, aucun recalcul). Premier couple à réunir
  stabilité, capacité et temps réel. Limites : troncs froids lents (environ 3 000 tokens/s) ; le modèle raisonne par défaut
  (canal `to=self`), une réponse directe s'obtient en commençant la réponse par
  `<|start|>assistant to=user<|message|>` (fiche,
  `suite_ouverture`). **Qualité de jeu, premiers essais du 24 novembre**
  (`exps/qualite_jeu/`, section Muse Glimmer) : texte vivant et dans le
  caractère quand il parle ; mais 0 à 41 % de débuts de parole vides (il
  voudrait ouvrir une balise ou une ligne de transcript), des répétitions
  après une interruption, et des décisions moins tranchées que celles de
  Gemma (exposant 0,03 au lieu de 0,1 ; forme `liste_etat` mal comprise).
  **Écarté le 25 novembre** pour la qualité de jeu, après une comparaison à
  code égal (règle de tokenisation et génération continue pour les deux ;
  `exps/qualite_jeu/`, « Après la règle de tokenisation ») : décisions
  d'agir peu tranchées (D11b : Zorro, dont c'est le tour, 0,22 comme les
  autres, quand Gemma donne 0,97 contre 0), MJ qui ne crée jamais d'espace
  pour Zorro ni ne reprend Xéna (Gemma : 5 sur 5 pour Zorro), mots étranges,
  et une partie 2,6 fois plus longue que le temps de jeu (Gemma : 1,2) dans
  la même configuration.
- **Qwen3.8-27B** (mesuré : capacité insuffisante sur SGLang, bruit d'environ
  0,07 en NVFP4) : 5e sur EuroEval en français. **Réessayé le 27 novembre**
  avec le participant actuel (`exps/qualite_jeu/`) : dans la configuration
  du 15 novembre, les meilleures décisions mesurées (au niveau de Gemma), un
  MJ qui reprend et donne la parole, une parole juste (les répliques vides
  et coupées du 13 novembre persistent avec les consignes de `data/`). En
  W4A16 (`RedHatAI/Qwen3.8-27B-INT4`, cache en fp8 ; `exps/cache_ecarts/`
  étape P, `exps/sglang_lot/`) : **168 049 tokens**, bruit du même ordre
  qu'en NVFP4 (0,05 à 0,17), **temps réel tenu à 2 participants LLM**, pas à
  4. Le cache en NVFP4 calcule faux pour ce modèle hybride.

**Modèles à experts** (rapides, contexte léger ; bruit attendu fort une fois
quantifiés)

- **Gemma 4 26B A4B** (configuration provisoire) : une version QAT en Q4_0
  existe (GGUF, llama.cpp) ; son bruit reste à mesurer.
- **Qwen3.6-35B-A3B** (mesuré).
- **Nemotron 3.5 Lightning 30B-A3B** (NVIDIA, août 2026) : hybride à couches
  Mamba, environ 6 Kio de cache par token (la capacité ne poserait aucun
  problème) ; versions bf16, NVFP4, W4A16 ; français annoncé.
  **Mesuré les 25 et 27 novembre** (export NVFP4, experts en W4A16, sur
  SGLang 0.5.23 ; `exps/cache_ecarts/` étape L) : 263 164 tokens de cache,
  mais calcul à froid non reproductible (0,13 à 0,20) et, surtout, **calcul
  faux** dès qu'il reprend un état du cache à une position quelconque ou
  s'exécute dans un lot (la décision la plus probable devient « </think> »
  ou la fin de tour) ; aucune des deux stratégies de cache des états n'y
  échappe. Jugé ensuite sur un serveur qui calcule juste (sans cache de
  préfixes, une requête à la fois ; `exps/qualite_jeu/`) : décisions qui ne
  distinguent pas celui à qui l'on s'adresse, MJ qui recommence la soirée au
  lieu de reprendre Xéna ou de s'adresser à Zorro, fautes de français.
  **Écarté**, pour sa qualité de jeu autant que pour le serveur.
- **gpt-oss-20b** (OpenAI) : 21 milliards de paramètres, 3,6 actifs, experts
  en MXFP4, fenêtre glissante de 128 tokens une couche sur deux (cinq
  contextes de 128 000 tokens tiennent sur la carte) ; modèle à raisonnement,
  format de chat propre.
  **Mesuré le 27 novembre** (SGLang 0.5.23, experts en Marlin avec des
  activations en bf16 ; `exps/cache_ecarts/` étape M, `exps/qualite_jeu/`) :
  247 220 tokens de cache ; bruit calme (0,02 à 0,03, comme Muse) ; mais
  décisions figées (tout le monde lève la main, ou personne n'agit selon les
  consignes) et MJ qui recommence la soirée au lieu de reprendre Xéna ou de
  s'adresser à Zorro. **Écarté.** Réponse forcée sur le canal final, sans
  raisonnement préalable : inhérent à l'usage de JIDAR.
- **GLM-4.7-Flash** (Z.ai, janvier 2026, MIT) : 30 milliards, 3 actifs ;
  fiche en anglais et chinois.
- **LFM2-24B-A2B** (Liquid AI) : hybride, 2 milliards actifs, français
  annoncé. Son successeur LFM2.5-24B-A2B raisonne toujours avant de répondre :
  écarté.

**Spécialisés**

- **Hy-Memory-30B-A3B** (Tencent, octobre 2026) : entraîné pour écrire la
  mémoire à long terme d'applications ; à regarder pour la phase 4b.
- Réglages fins communautaires pour le jeu de rôle (dérivés de Mistral Small
  24B, notamment) ; Hemmingway-1 (27B, licence non commerciale, anglais
  d'abord) : qualité en français inconnue.

**Écartés** : Kolibri-1 (78 milliards de paramètres, allemand et anglais
seulement), Mistral Small 4 (119 milliards), GLM-5.3-Flash (320 milliards),
Qwen3.8-Flash-Next (125 milliards) ; Qwen 4 de 27 milliards, annoncé mais
pas publié.

**Repères pour le français** : le classement français d'EuroEval, l'arène
compar:IA de l'État (votes en aveugle, données publiées), le classement
européen de BenchLM.

**Ordre d'essai proposé** : d'abord les modèles denses aux poids seuls
quantifiés, qui pourraient tenir à la fois la stabilité et la mémoire
(Gemma 4 31B et 12B QAT W4A16, sur vLLM ; Ministral 3 14B en FP8) ; puis les
modèles à experts au contexte le plus léger (Nemotron 3.5 Lightning,
gpt-oss-20b) ; puis Muse Glimmer 30B (fait : écarté le 25 novembre). Ministral 3 14B (25 novembre), Nemotron 3.5 Lightning et gpt-oss-20b (27 novembre) : faits, écartés. Chacun passe par `exps/cache_ecarts/`
(bruit), `exps/sglang_lot/` (performance, écrit pour SGLang) et
`exps/qualite_jeu/` (qualité, par le participant et son adaptateur SGLang) :
un serveur autre que SGLang demande d'abord un adaptateur.

## 8. Choix provisoire et conséquences pour la conception

**Choix provisoire (12 novembre 2026) : Gemma 4 26B A4B sur SGLang**, pour la
suite de la phase 4a. Rien n'est arrêté : d'autres modèles et d'autres
serveurs seront très probablement essayés ensuite.

Configuration retenue pour Gemma (`exps/qualite_jeu/README.md`) : consignes v2
(`exps/qualite_jeu/variantes/consignes_v2.md`) ; `<agir>` avec l'état présent
dit en clair et « Réponds par un seul chiffre. » ; « penser » libellé
« Réfléchir longuement en silence, sans parler pendant plusieurs secondes » ;
pré-remplissage des douze derniers mots ou balises du transcript, marqueur de
réponse (13 novembre 2026, T11-T12) ; génération à température 1,0, top-k 64 ;
contrainte de caractères admettant apostrophes et guillemets typographiques.
Serveur : commande dans `doc/serveurs.md`. Ces mesures ont été
faites avec des durées écrites avec un point (`[Silence 2.3 s]`) ; le
transcript les écrit depuis le 21 novembre avec une virgule
(`[Silence 2,3 s]`, comme l'état présent de `<agir>`). Mesuré le 23
novembre (`exps/format_durees/`) : l'effet de ce changement sur les tests
de discipline ne se distingue pas de celui du seul état du cache (§ 9).

Conséquences pour la conception : changer de modèle ou de serveur ne doit
toucher ni au moteur, ni au participant LLM.

- **Interface de type `fork`** entre le participant LLM et le service (§ 2) :
  le participant ne connaît pas le serveur ; un adaptateur par serveur
  (SGLang d'abord).
- **Fiche par modèle**, en données : modèle servi, options du gabarit de chat
  (raisonnement désactivé), token de fin de tour s'il ne se déduit pas du
  gabarit, contrainte de caractères. À part, des **réglages de jeu**
  complets (depuis le 29 novembre, conception 7.5) : consignes, profils,
  forme de `<agir>`, libellés et exposants correctifs des actions, réglages
  de tirage. Les réglages peuvent différer d'un modèle à l'autre.
- **Textes des prompts hors du code** (consignes, profils), comme dans
  l'expérience.
- **Expériences rejouables** pour tout nouveau candidat : `exps/sglang_lot`
  (performance) et `exps/qualite_jeu` (qualité), avec le relais
  (`exps/relai.py`). Dans `exps/qualite_jeu`, `discipline.py` pose les
  questions du vrai participant ; `qualite.py` assemble les siennes au format
  du 13 novembre, qui a évolué depuis.

Mise en œuvre (13 novembre 2026) : conception, section 7. La configuration
de Gemma est la fiche `data/modeles/gemma-4-26b-a4b.toml` ; consignes v2 et
profils sont dans `data/`. Démo : `demos/demo_llm.py` (lançable par le relais :
`exps/participant_llm/demo.py`).

## 9. Questions ouvertes

### Probabilités dépendantes de l'état du cache (diagnostic clos le 23 novembre 2026)

Le phénomène : avec Gemma 4 26B A4B en NVFP4 sur SGLang, les probabilités
rendues pour un même prompt dépendent de la manière dont son préfixe a été
calculé (d'un coup, en plusieurs fois, en partie repris du cache) et des
requêtes qui tournent en même temps. Exemples : sur une question presque à
égalité, 0,90 à froid et 0,25 avec une partie du préfixe en cache
(`exps/cache_probas/`) ; dans les tests de discipline rejoués à l'identique,
Walter lève la main avec 0,11 puis 0,99 (`exps/format_durees/`) ; dans
`exps/qualite_jeu`, une même question `<agir>` a donné 0,31 puis 0,93 d'un
lancement à l'autre. À état du cache égal, SGLang reproduit le résultat au bit
près.

Le diagnostic (`exps/cache_ecarts/`, scripts indépendants du code de jidar ;
hypothèses, méthode, résultats et sources dans son README) :

- **Ce n'est pas un bug**, ni de SGLang, ni de Gemma 4 : le calcul est juste
  (écarts sans biais, sans lien avec la place de la coupure ; SGLang reprend
  le cache exactement comme il enchaîne ses morceaux de préremplissage), et
  vLLM donne les mêmes résultats aux écarts d'arrondi près.
- **Le cache n'a rien de particulier** : toute perturbation du calcul
  (requêtes voisines, autre serveur, cache en bf16 plutôt qu'en fp8) écarte
  autant que l'état du cache. Ce sont les écarts d'arrondi ordinaires d'un
  serveur qui regroupe et découpe les calculs. Le cache en fp8 n'y ajoute
  rien de mesurable sur les modèles en NVFP4, dont le bruit le couvre ; sur
  Gemma 4 12B en bf16, il le triple (0,01 à 0,03-0,05).
- **Leur ampleur dépend du modèle** : environ 0,01 en log-probabilité pour
  Gemma 4 12B dense en bf16 (sur SGLang comme sur vLLM) ; environ 0,1, avec des
  décisions qui basculent (0,70 contre 0,36), pour les modèles fortement
  quantifiés : Gemma 4 26B A4B et Qwen3.6-35B-A3B (experts en NVFP4),
  Qwen3.8-27B (dense, NVFP4). Deux amplificateurs se cumulent : l'arrondi des
  activations sur 4 bits, et les experts (Gemma 4 26B A4B en W4A16, poids
  seuls sur 4 bits, reste à 0,07). Les poids en 4 bits seuls n'amplifient
  pas : Gemma 4 31B QAT W4A16, dense, est aussi calme qu'un dense en bf16.
- **Aucun serveur ne le corrigera.** Le mode déterministe de SGLang rend le
  résultat reproductible quel que soit l'état du cache, sans réduire le bruit
  (il en fixe une valeur), et coûte sept fois la durée d'un lot.

Décision (Benjamin, 23 novembre) : défaut accepté pour l'instant ; la
stabilité reste un souhait du cahier des charges (§ 4). Conséquences :

- une expérience qui compare des probabilités avec un vrai LLM répète ses
  mesures (plusieurs états du cache, plusieurs passages) et compare des
  moyennes : un seul passage ne dit rien à 0,1 près ;
- tout nouveau candidat (modèle, quantification, serveur) passe par
  `exps/cache_ecarts/` (`generer_textes.py`, puis `mesure.py --recits`), comme
  par `exps/sglang_lot/` et `exps/qualite_jeu/` ;
- pistes, si le défaut devient gênant : un modèle dense peu quantifié (en
  bf16, Gemma 4 12B est calme mais ses poids, 24 Go, ne laissent pas la place
  des contextes, vérifié le 24 novembre ; en 4 bits QAT, calme sur vLLM) ; le mode déterministe pour des
  expériences hors temps réel.

Cache en 4 bits (NVFP4), mesuré le 27 novembre (`exps/cache_ecarts/`,
étape N) : sur Ministral 3 14B, il multiplie la capacité par 3,4 (250 944
tokens) et le bruit par 1,2 à 3 (0,05 à 0,06), deux fois moins que Gemma 4
26B A4B en NVFP4. Dans SGLang 0.5.23 sur la RTX 5090, il ne sert que les
modèles sans fenêtre glissante ni « sinks » (ni Gemma, ni Muse, ni gpt-oss),
et il a fallu un correctif pour Ministral. Il rouvre la question de la
capacité pour les modèles denses à attention ordinaire.

Défauts de SGLang 0.5.23 relevés du 25 au 27 novembre, à signaler au projet
plus tard (décision de Benjamin, 28 novembre) : le test `if not True:` qui
devait désactiver les additions atomiques des noyaux Marlin
(`marlin_utils.py`) ; le chargement des échelles du cache en NVFP4, qui
cherche les couches un niveau trop haut pour les modèles Mistral 3
(`exps/cache_ecarts/correctif_fp4.py`) ; le cache en NVFP4, qui calcule faux
pour Qwen3.8 (hybride) ; les états Mamba-2 de Nemotron, faux repris du cache
ou en lot (`exps/cache_ecarts/`, étapes L, N et P).

Observations annexes, non expliquées :

- Une fois, en fp8, une charge de huit générations a changé durablement le
  résultat d'un prompt long déjà en cache (piste : éviction partielle des
  couches à fenêtre glissante, `--swa-full-tokens-ratio 0.15`).
- Lors des vérifications de l'adaptateur (`exps/sglang_verifs/`), la première
  mesure, sans cache, différait aussi des suivantes : même phénomène.
