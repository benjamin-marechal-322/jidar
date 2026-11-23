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
  autorisés et on les renormalise.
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

## 4. Attentes envers le service

Exigences :

- probabilités de tokens choisis (les numéros d'action) au premier token de
  réponse — indispensables au calibrage ;
- prompt sous forme de numéros de tokens, sans gabarit ni raisonnement ajouté
  par le serveur ;
- réutilisation d'un préfixe quelconque, y compris pour des requêtes arrivant
  ensemble ;
- traitement simultané des n × M requêtes courtes d'un lot (n participants
  LLM, lots de M ticks) et d'une génération en cours ;
- assez de mémoire pour garder résidents les contextes des n participants,
  plus une réserve de reconstruction (§ 5) ;
- arrêt sur le token de fin de tour, annulation d'une génération (avec
  SGLang, le token de fin de tour doit faire partie des tokens de fin du
  modèle servi : conception 7.2) ;
- génération contrainte à un jeu de caractères (expression régulière) ;
- frais fixes par requête faibles (§ 6).

Souhait : sessions côté serveur permettant de revenir à une position de token
et d'y brancher plusieurs suites (évite de renvoyer le contexte).

Contraintes de la machine de Benjamin : RTX 5090 (32 Go, architecture
SM120), 64 Go de RAM, Windows ; serveur sous Docker (WSL2).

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
  gabarit, variante de consignes, forme de
  `<agir>`, libellés des actions, réglages de tirage, exposant correctif,
  contrainte de caractères. Les consignes peuvent différer d'un modèle à
  l'autre.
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

### Probabilités dépendantes de l'état du cache (20 novembre 2026)

Constaté avec Gemma 4 26B A4B sur SGLang (`exps/cache_probas/`, chiffres et
commandes dans son README). Les probabilités rendues pour un même prompt
dépendent de la manière dont son préfixe a été calculé : d'un coup, en
plusieurs fois (les coupures du cache), et un peu des requêtes qui tournent en
même temps. À historique du cache égal, le résultat est exactement
reproductible.

- Ampleur, sur une question à deux réponses presque à égalité : p = 0,90 à
  froid, 0,78 avec le préfixe en cache, 0,25 quand une partie seulement du
  préfixe était en cache. Or le cache partiel est notre cas normal : le
  contexte d'un participant grandit par morceaux.
- Le cache en fp8 amplifie les écarts sans en être la seule cause : en bf16,
  ils restent nets (0,90 à 0,58). Avec ce modèle, `--kv-cache-dtype auto`
  reprend le fp8 déclaré par l'export NVIDIA : il faut `bfloat16`.
- `--enable-deterministic-inference` les supprime tous, mais un lot devient
  sept fois plus lent (1 090 ms contre 149 à 12 000 tokens) et la génération
  2,5 fois plus lente : hors du budget du temps réel. SGLang n'offre ce mode
  que pour tout le serveur.
- Le cache en bf16 seul divise la capacité par deux (159 000 tokens) : la
  cible de cinq contextes de 30 000 tokens ne tient plus.

Première mesure sur les vraies décisions (23 novembre,
`exps/format_durees/`, passage témoin) : les tests de discipline, rejoués à
l'identique, cache vidé puis cache rempli par un passage précédent,
diffèrent sur 59 lignes de résultat sur 184, avec des bascules franches
(Walter lève la main en D1b avec 0,11 puis 0,99 ; Zorro en D1d avec 1,00
puis 0,79). À cache vidé, un même passage se reproduit exactement. L'effet
sur le jeu n'est donc pas négligeable.

Ce qui reste à faire — **la priorité de la suite** (décision de Benjamin,
23 novembre) : d'abord savoir si c'est un comportement normal ou un bug, et
dans ce cas de quoi (SGLang, Gemma 4, ou les deux ensemble). Le diagnostic se
fait dans `exps/cache_ecarts/`, avec des scripts indépendants du code de jidar
(hypothèses, critères et étapes dans son README).

Premier constat (étape A, 23 novembre) : le calcul n'est pas faux (écarts sans
biais, sans lien avec la place de la coupure, et reprendre un préfixe du cache
donne exactement le calcul des morceaux de préremplissage), et le cache n'a
rien de particulier : à état du cache égal, les seules requêtes voisines
écartent autant. C'est un bruit d'arrondi normal, mais amplifié environ cent
fois (log-probabilités décalées de 0,1 en moyenne, jusqu'à 1,9, dans les tours
du modèle ; bien plus dans les tours utilisateur, hors de son domaine). Reste
à trouver l'amplificateur (quantification, cache en fp8, noyaux, modèle).
Étapes suivantes du même jour : le cache en fp8 n'y est pour rien ; Qwen3.6
(experts en NVFP4 aussi) a le même bruit ; Gemma 4 12B dense en bf16, sur la
même machine, dix fois moins. L'amplificateur est du côté des modèles aux
experts quantifiés en NVFP4. Enfin, vLLM sur le même checkpoint a le même
bruit (et n'est même pas reproductible à froid) : ce n'est pas un bug de
SGLang ni de Gemma 4, mais le comportement de ces modèles quantifiés, qu'aucun
serveur ne corrigera ; un mode déterministe le rend seulement reproductible.
Enfin, Qwen3.8-27B, dense mais en NVFP4, est presque aussi bruité : c'est la
quantification en FP4 suffit à amplifier, sans experts (README de
`exps/cache_ecarts/`, « Où en est-on »). Le choix qui en
découle (accepter ce bruit, un modèle dense, une autre quantification, le
mode déterministe) revient à Benjamin. Piste essayée le même soir : Gemma 4
26B A4B en W4A16 (poids seuls en 4 bits) ne réduit le bruit que d'un tiers,
n'est pas reproductible à froid et ne tourne que sur vLLM ; les experts
amplifient aussi. Seul un modèle dense en bf16 est calme (Gemma 4 12B : 0,01,
sur SGLang comme sur vLLM).

1. Mesurer finement l'ampleur sur les vraies décisions du participant
   (prompts `<agir>`, distance en variation totale entre états du cache,
   par situation), en configuration de référence. `discipline.py` et le
   passage témoin de `exps/format_durees/compare.py` s'y prêtent ; un état
   du cache qui ressemble à celui d'une partie (contexte calculé par
   morceaux) est le cas qui compte.
2. Selon le résultat, chercher des solutions : une autre quantification du
   modèle (le MoE en NVFP4 rend peut-être le calcul sensible), un autre
   modèle ou un autre serveur, le mode déterministe restreint à certaines
   requêtes ou plus rapide dans une version future de SGLang, des facteurs
   d'échelle pour le cache en fp8 (l'export n'en a pas).
3. Tester tout nouveau candidat (modèle, serveur, quantification) avec
   `exps/cache_probas/mesure.py`, comme pour la performance et la qualité.

Le même effet a sans doute déjà été vu en jeu : dans `exps/qualite_jeu`,
une même question `<agir>` a donné 0,31 puis 0,93 d'un lancement à l'autre,
avec les mêmes textes (13 novembre).

Observations annexes, non expliquées :

- Une fois, en fp8, une charge de huit générations a changé durablement le
  résultat d'un prompt long déjà en cache (piste : éviction partielle des
  couches à fenêtre glissante, `--swa-full-tokens-ratio 0.15`).
- Lors des vérifications de l'adaptateur (`exps/sglang_verifs/`), la première
  mesure, sans cache, différait aussi des suivantes : même phénomène.
