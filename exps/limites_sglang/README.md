# Expérience : les limites de SGLang face à une partie entière

But : trouver ce qui fait mourir le serveur SGLang (Gemma 4 26B A4B, commande
de `doc/serveurs.md`) sous la charge soutenue d'une partie.

Ce que l'on sait au 30 novembre 2026 :

- le banc d'essai des lots (`exps/sglang_lot/`) tient à cinq participants et
  30 000 tokens (lots de 200 à 270 ms), sans régularité de durée : dix lots par
  taille, quelques secondes de charge ;
- les essais d'optimisation 1 à 3 : le serveur mourait après environ deux
  minutes de jeu, avec un contexte de 10 000 à 15 000 tokens par participant
  (mesuré dans l'enregistrement
  `essai3/candidats/g00-conteur/parties/train-de-minuit.json.gz` : prompts de
  8 000 à 11 000 mots à la frontière 81) — loin de la capacité du cache
  (318 000 tokens) : probablement pas une simple pression mémoire ;
- essai4 (29 novembre 23 h 56 → 30 novembre 0 h 41, environ 45 minutes de
  serveur) : les corrections passent — la partie « ValueError » (NBSP) est jouée
  et jugée, l'arrêt propre et la reprise fonctionnent — mais le serveur meurt
  quand même, après avoir beaucoup ralenti : 257 s de réel pour 48 s de jeu,
  puis 558 s pour 84 s, puis 848 s pour 83 s ;
- premier lancement de ce script (`--duree 150`, nuit du 29 au 30 novembre) :
  le serveur **survit** (415 tours, contextes finaux 12 826 tokens, latences de
  l'ordre de 40 ms, aucune panne) : la mort met plus de deux minutes ;
- lancement du 30 novembre à 0 h 13 (`--duree 3000 --cap 20000`, premier
  lancement avec le journal du serveur conservé, `serveur.log`) : coupé au
  bout de 840 s par un défaut de l'expérience elle-même — le juge, ajouté la
  veille, tournait **en concurrence** des participants avec une priorité par
  défaut : le planificateur (`retraction_policy: 'length'`) rétractait sa
  génération de 3 000 tokens dès qu'une requête des participants arrivait, si
  bien qu'elle ne pouvait pas finir dans le délai client de 120 s ; la
  retentation, avec le même identifiant, a été refusée (HTTP 400 « Duplicate
  request ID »). **Le serveur n'est jamais mort** : la console Docker montre
  qu'il répondait normalement jusqu'à la fin (décode stable à 80–100 tokens/s,
  file vide, 47 % du cache utilisé) ;
- la charge des cinq participants et de l'enregistrement, à des contextes de
  30 000 tokens — plus lourde que le jeu réel à l'heure de la mort
  (10 000 à 15 000) — **tient 14 minutes sans dégradation** : la question des
  45 minutes reste ouverte ;
- le 400 « Duplicate request ID » est un comportement réel de SGLang : une
  requête abandonnée garde son identifiant un instant ; la retentation doit
  changer d'identifiant (corrigé dans le script ; le client du jeu ne retente
  jamais une requête coupée) ;
- facteur environnemental connu (`doc/serveurs.md`, 13 novembre 2026) : la
  carte coincée en état P1 a divisé la vitesse par quatre ; un redémarrage du
  PC a rétabli. Une lenteur anormale (le banc `exps/sglang_lot/bench.py` donne
  la référence) doit d'abord y faire penser ;
- lancement du 30 novembre à 1 h 50 (`--duree 3000 --cap 20000`, script
  corrigé — juge en solo, nouvel identifiant à la retentation, plafond dur) :
  **le serveur meurt après 2 025 s** (33 min 45 s), sur une double panne de
  temps (participants 0 et 4 à 2 h 24 : 03). Les corrections tiennent :
  contextes bornés à 20 000, plus aucun 400 « Duplicate request ID », plus de
  concurrence du juge. L'analyse du journal du serveur (`serveur.log` ;
  l'horloge du conteneur est en retard d'une heure sur l'hôte) montre :
  - 18 minutes normales : décode 20 à 90 tokens/s, cache de préfixes très
    utilisé (19 000 à 318 000 tokens en cache par lot) ;
  - à 2 h 08 : 43, au moment où les cinq contextes atteignent le plafond de
    20 000 : **le cache disparaît en une seconde** (usage du pool 31 % →
    1 %, environ 99 500 tokens), les requêtes en cours sont rétractées
    (5 en vol → 0), et le planificateur passe quatre secondes sans émettre
    aucun batch ;
  - ensuite le serveur tourne à ~1 % de sa vitesse : préchargement ~500
    tokens/s (un bloc de 2 048 tokens toutes les 4 s), décode 0,4 token/s
    (÷ 100), file de 16 à 20 requêtes, 330 000 à 417 000 tokens en attente,
    jusqu'aux délais client ;
  - **aucune erreur dans le journal** : pas d'erreur CUDA, pas de mémoire
    épuisée, pas de retraction, pas de NaN ; l'usage du pool reste bas
    (11 à 31 %) ; après l'arrêt du script, le serveur continue de répondre
    (200 OK) — il est au ralenti, pas mort ;
- (conclusion invalidée par la correction de 16 h 40, plus bas) **la taille
  des contextes n'est pas le facteur déclenchant** : le run de
  0 h 13 a tenu 14 minutes à des contextes de 30 200 tokens (sans
  dégradation), celui de 1 h 50 est tombé à 20 000 en 18 minutes, et essai4
  est tombé à 12 000–15 000 en 45 minutes. Le facteur commun des morts est
  la durée de charge soutenue (20 minutes ou plus), pas la taille ;
- signature du stall : le décode s'effondre à ÷ 100 alors que les graphes
  CUDA du décode sont captés au démarrage (le décode ne compile rien à
  l'exécution) — ce qui incrimine l'état de la carte ou du pilote avant un
  défaut du planificateur ; rappel de l'incident du 13 novembre (carte
  coincée en P1, ÷ 4, redémarrage du PC réparateur) ;
- avertissement au démarrage du conteneur : « Triton kernel '_fwd_kernel'
  took 1.36 s to compile after serving started. Serving-time compilation can
  stall the engine » — l'attention de Gemma 4 est un noyau Triton compilé à
  l'usage (le bench de référence : `exps/sglang_lot/bench.py`) ;
- **la pièce qui manquait est en main** : le journal d'une mort réelle
  (`serveur.log` du run de 1 h 50). La question ouverte est devenue : que
  fait la carte au moment du stall ?

- **correction du 30 novembre, 16 h 40** (`telemetrie.py`, `--duree 3000
  --cap 20000`) : l'effondrement se reproduit en 4 minutes, à l'instant
  exact où les contextes touchent le plafond — et c'est un artefact de
  l'expérience. Le « plafond dur » coupait le **début** des contextes :
  chaque requête avait un préfixe neuf, le cache de préfixes ne servait plus
  (`#cached-token: 0`), et chaque requête demandait 20 000 tokens de
  précalcul : 495 000 tokens en attente, une file de 24 requêtes, le tour des
  participants bloqué. Le serveur, lui, allait bien : précalcul à
  7 000–10 000 tokens/s (normal), carte à 98 % et 380 W, mémoire partagée
  stable vers 330 Mo. L'« usage du cache qui tombe en une seconde » du run
  de 1 h 50 est l'éviction des préfixes devenus inutiles. Le plafond garde
  maintenant le début du contexte et ne fait changer que sa fin
  (`TAIL_CHURN`, 1 000 tokens), comme le prompt d'une partie. Restent
  inexpliqués : les plantages du conteneur des essais 1 à 3 (connexion
  coupée en deux minutes de jeu) et les ralentissements de l'essai 4 — à
  observer sur une vraie partie, sous télémétrie.

- **la cause des « morts » des vraies parties (30 novembre, 17 h 12, essai5
  sous télémétrie)** : le serveur ne meurt pas. Son journal continue de
  répondre 200 OK aux requêtes pendant que le client reçoit des
  `ConnectionResetError` ; aucune erreur côté serveur, carte normale. Le
  client (`SGLangService`) ouvrait une connexion TCP par requête : 150 à
  190 par seconde pendant une partie enregistrée (surtout les détokenisations
  de l'enregistrement), soit environ 15 000 en 95 s — l'ordre de la plage de
  ports éphémères de Windows (16 384), chaque connexion fermée y restant
  réservée deux minutes — et derrière le relais de ports de Docker, les
  connexions finissent coupées. `limites.py`, lui, gardait une connexion par
  fil : il ne pouvait pas reproduire ces « morts ». Corrigé dans le client
  (conception 7.2) : d'abord par des connexions gardées, mais le relais de
  ports de Docker leur ajoute 44 ms par requête (`connexions.py` : 1,4 ms
  pour une connexion neuve, 44 ms gardée, TCP_NODELAY ou non ; `127.0.0.1`
  coupé, `localhost` passant par ::1) ; puis par une connexion neuve par
  requête, fermée par une réinitialisation pour ne pas réserver le port.

La partie réelle envoie, en permanence et pendant des dizaines de minutes :

- par tour (une demi-seconde de jeu), **une requête groupée par participant**
  (cinq branches, `token_ids_logprob`, `top_logprobs_num` 20, priorité
  croissante) ;
- **des générations de 16 tokens contrainte par expression régulière** (le jeu
  de caractères de la fiche) pour la parole et les pensées — la contrainte par
  expression régulière n'est testée par aucun banc d'essai ;
- **le fil d'enregistrement** (`recording.py`) : une vingtaine de
  détokenisations par seconde, en grande partie courtes, de loin en loin le
  prompt entier ;
- **le juge de partie**, entre deux parties : une génération libre de 3 000
  tokens sur un contexte de 3 500 à 4 500 tokens (`JUDGE_TOKENS` de la boucle
  d'optimisation) ; le générateur de candidats (12 000 tokens libres, contexte
  d'environ 13 000) n'intervient qu'après les dix-huit parties des départs.

Le script `limites.py` reproduit cette charge (cinq participants, contextes
qui croissent de 70 tokens par tour à partir de 3 000 et restent bornés par le
plafond `--cap`, générations contrainte, fil de détokenisations, un appel du
juge en solo toutes les 300 secondes — les participants s'arrêtent pendant
l'appel, comme entre deux parties) et la soutient jusqu'à `--duree` secondes.
Une requête coupée est retentée une fois avec un nouvel identifiant (le
serveur refuse un identifiant encore vu) ; les pannes du juge ne déclarent pas
la mort du serveur, les participants assurant la charge continue. Il note :

- l'instant de la mort du serveur, s'il meurt (connexions refusées ou coupées,
  ou cinq pannes consécutives), et l'état de la charge à cet instant (tour,
  taille des contextes, requêtes en vol) ;
- la latence de la fenêtre des dix dernières secondes, toutes les dix secondes
  (min, médiane, pire) : une dégradation se voit avant la mort ;
- les latences par phase (lot, génération, enregistrement, juge) : médiane et
  pire cas ;
- les pannes, horodatées, et l'issue (code de sortie 1 si mort, 0 sinon, 2 si
  le prévol échoue).

Le rapport est écrit dans `resultats/limites-<horodatage>.json` (non commité).

## Lancer

Serveur Gemma lancé (commande de `doc/serveurs.md`), ninfer coupé. Le
journal du serveur et l'état de la carte sont recueillis par `telemetrie.py`
(plus bas), qui lance l'épreuve.

```powershell
python exps/limites_sglang/limites.py --url http://localhost:30000
```

La charge par défaut dure dix minutes (`--duree 600`). L'épreuve qui cadre la
mort de l'essai4 (45 minutes) :

```powershell
python exps/limites_sglang/limites.py --duree 3000 --cap 20000
```

(le plafond de 20 000 tokens garde les contextes dans l'ordre de grandeur
réel — 10 000 à 15 000 — au lieu de les monter à la capacité du cache).

Variantes utiles :

- `--duree 150` : vérifier vite si la mort se reproduit aux deux minutes des
  essais 1 à 3 ;
- `--sans-enregistrement` : sans le fil de détokenisations (pour savoir si
  c'est lui qui déborde le serveur) ;
- `--segments 0` : sans les générations contrainte (pour savoir si c'est la
  contrainte qui le tue) ;
- `--juge 0` : sans les générations longues libres ;
- `--contexte 10000 --croissance 0` : contextes fixes, pour isoler la charge
  répétée de la croissance.

Le script ne lance jamais le serveur : il suppose qu'il tourne sur le port
donné. S'il meurt pendant l'épreuve, le conteneur Docker s'arrête ; le journal
conservé par `telemetrie.py` fait foi de la cause : à conserver pour chaque
mort, avec le rapport JSON.

### Observer la carte pendant l'épreuve

`telemetrie.py` enregistre, sur l'horloge de l'hôte, tout ce qu'il faut pour
dater un effondrement et le confronter à l'état de la carte : nvidia-smi
chaque seconde (état de performance, fréquences, consommation, température,
mémoire dédiée, raisons de bridage), la mémoire dédiée et **partagée** de
chaque adaptateur selon Windows, la mémoire du conteneur, et le journal du
conteneur du serveur (`docker logs -f -t`, un fichier neuf à chaque épreuve :
il ne peut plus être écrasé par un `docker run` raté). Elle lance la commande
donnée après `--` et s'arrête avec elle :

```powershell
python exps/limites_sglang/telemetrie.py -- python exps/limites_sglang/limites.py --duree 3000 --cap 20000
```

Tout va dans `resultats/telemetrie-<horodatage>/` (voir la docstring). La
télémétrie elle-même est dans `jidar.telemetrie` (2 décembre) : quand le
conteneur du port change, le journal du nouveau suit celui de l'ancien ; les
lignes d'accès HTTP et de précalcul n'y sont plus que comptées, par minute,
dans `requetes.csv` (3 décembre : elles faisaient 1,2 Go sur une nuit).
L'optimiseur la tient lui-même pendant une optimisation, dans
`<dossier>/telemetrie/` : plus besoin de le lancer par ce script.

**Hypothèse à tester en premier** (30 novembre) : le débordement de la
mémoire de la carte dans la mémoire partagée de Windows. Quand la mémoire
dédiée est pleine, le pilote place le surplus en mémoire vive sans aucune
erreur, et le calcul ralentit d'un facteur de l'ordre de cent — la signature
de l'effondrement (décode ÷ 100, aucune erreur dans le journal). Déjà vu avec
Qwen à `--mem-fraction-static` 0,88 (`doc/serveurs.md`), la valeur de la
commande Gemma. Ce qui la confirmerait : la mémoire partagée qui monte au
moment de l'effondrement, la mémoire dédiée au plafond. Ce qui la trancherait
ensuite : le réglage « CUDA – Sysmem Fallback Policy » du panneau NVIDIA à
« Prefer No Sysmem Fallback » (le serveur doit alors tomber en erreur de
mémoire au lieu de ralentir), puis `--mem-fraction-static` plus bas. Autres
pistes, que la télémétrie départage aussi : la carte bloquée en état P1 (13
novembre : fréquences et consommation basses), un bridage thermique ou de
puissance (raisons de bridage), un autre programme qui occupe la carte
(ninfer, un navigateur : mémoire dédiée déjà haute au départ).

## Ce qui n'est pas reproduit

Le contenu des prompts (du texte synthétique, pas un vrai transcript), le
gabarit de chat (les contextes sont envoyés en tokens tels quels, sans
l'ouverture de réponse), les pensées (pas de reprise de flux), et le
générateur de candidats (12 000 tokens libres : il n'intervient qu'après les
départs). La charge réseau, la forme des requêtes, la croissance des contextes
et le rythme du juge le sont.
