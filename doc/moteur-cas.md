# Le moteur — cas de comportement

Document de travail : les comportements attendus du moteur, cas par cas —
le contrat comportemental du paquet `jidar.engine`. Il s'appuie sur
`doc/specification.md` et sur la conception du moteur
(`doc/conception.md`, section 4) ; chaque cas est un test
(`tests/test_jidar/test_engine/test_cases.py`, `test_case_<n>_…`).

Règle de description : on se place **uniquement du point de vue du moteur**
et de ses interfaces avec les participants — ce que le moteur reçoit, ce
qu'il fait au transcript, ce qu'il envoie. On ne décrit pas ce que font les
participants.

Valeurs des exemples : un silence est créé par blocs de X = 10 ticks, les
lots comptent M = 5 ticks, et un tick dure une période de rythme de 0,1 s
(`PacingPolicy`).

## Vocabulaire : ticks et frontières

- Un **tick** est une portion atomique d'un événement (une syllabe d'une
  locution, un pas de silence). Les ticks d'un événement sont numérotés
  **à partir de 0** : un événement de n ticks a les ticks 0 à n − 1.
- Le tick 0 de tout événement est son **tick d'ouverture**, sans durée
  (spec I.3) : une locution de n ticks de texte compte n + 1 ticks, et un
  silence est créé avec X ticks, son ouverture comprise.
- Une **frontière** est le moment entre deux ticks successifs. Les
  frontières d'un événement de n ticks sont numérotées de 0 à n : la
  frontière b est entre le tick b − 1 et le tick b (la frontière 0 est le
  début de l'événement, la frontière n sa fin).
- Un **marqueur** (le présent, le marqueur d'anticipation, un point
  d'action) désigne une frontière : `(i, b)` est la frontière b de
  l'événement i — b ticks de l'événement i sont avant lui.
- Un **lot** est un intervalle de ticks `[a, b[` ; une action sur ce lot
  se joue à une frontière de `]a, b]` (à l'issue d'un tick du lot). Les
  demandes et les traces l'écrivent par ses frontières : le lot `]a, b]`.

Exemple : la locution « Bonjour. » a 4 ticks — tick 0 d'ouverture, tick 1
`B`, tick 2 `onj`, tick 3 `our.` ; une action à la frontière 3 se joue à
l'issue du tick 2 (après `onj`), et le marqueur `(1, 3)` signifie que les
ticks 0 à 2 de l'événement 1 sont avant lui.

## Les deux parties du moteur

Le moteur est décrit comme deux parties qui travaillent de concert,
chacune avec son marqueur ; la conception (sections 4.1 à 4.3) fait
référence :

- la **partie réactive** tient le **présent** : elle diffuse le
  transcript tick par tick en temps réel et traite les requêtes humaines
  (texte, fin de parole, prise de parole, gestes). Les requêtes sont
  mises en file et traitées à la frontière du présent une fois celle-ci
  résolue — attente de rythme finie, réponses LLM connues ; une coupure
  humaine clôt la frontière, et les requêtes suivantes attendent la
  frontière suivante. Chacune reçoit une réponse (`REPLY`) : recevable ou
  irrecevable à son traitement, puis achevée (spec II.5) ;
- la **partie spéculative** tient le marqueur d'**anticipation** : tout ce
  qui le précède est entièrement anticipé — elle prolonge le silence, pose
  les lots de M ticks aux participants spéculatifs, un lot après l'autre,
  et matérialise leurs actions.

**Règle** : le marqueur d'anticipation est la dernière frontière réglée
— les actions des LLM y sont connues. Un tick est diffusé dès que la
frontière qui le précède est réglée : le présent peut avoir un tick
d'avance sur l'anticipation, et s'arrêter sur la première frontière non
réglée, jamais la franchir. La fin d'un événement n'est jamais diffusée
seule : elle part avec le tick d'ouverture du suivant, une fois réglée la
frontière qui les sépare ; le présent passe de (i, durée) à (i + 1, 1),
il n'est jamais nommé (i + 1, 0). L'initialisation crée le silence
d'ouverture (X ticks) et place les deux marqueurs à (0, 0).

Dans les tableaux, les lignes ordonnent les événements ; les deux colonnes
montrent le travail en parallèle (case « — » : la partie ne fait rien à
cette ligne). Les requêtes d'un humain sont numérotées à partir de 1
(« n° 1 »).

## Cas 1 — Aucun participant

**Dispositif**

- Aucun participant dans la conversation.
- Transcript : vide. Marqueur présent à (-1, 0).

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0).

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Avance le présent en temps réel : à t = 0, le tick d'ouverture, sans durée, puis aussitôt le premier tick de silence → (0, 2) ; ensuite un tick par période de rythme (`PacingPolicy`) ; le présent ne franchit jamais une frontière non réglée | Anticipe selon l'`AnticipationPolicy` : `extend_silence` (X ticks chacune) — le silence s'étend indéfiniment ; le marqueur d'anticipation avance par à-coups, à la fin de chaque bloc anticipé, quelques longueurs devant le présent |

**Points confirmés**

- Sans participant, l'attente du moteur consomme le temps réel :
  l'attente de rythme a lieu après chaque tick de silence.
- Aucune `OPERATION` n'est envoyée (personne pour la recevoir) : la
  diffusion se réduit à l'avancement du présent.
- L'anticipation a lieu à zéro participant : le cas n'est pas un cas
  spécial.

## Cas 2 — Un seul participant réactif

**Dispositif**

- Un seul participant dans la conversation : Alice, MJ, participant
  réactif.
- Transcript : vide. Marqueur présent à (-1, 0).

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse le tick d'ouverture du silence (`ADD_SILENCE(0)`, visibility=tous) → (0, 1), puis aussitôt son premier tick (`EXTEND_SILENCE(1)`) → (0, 2) ; ensuite un tick par période de rythme | Anticipe : `extend_silence` (X ticks chacune) tant que la policy le demande |
| 2 | Reçoit la requête n° 1, `TAKE_FLOOR` d'Alice, pendant le tick 3 ; la traite à la fin de son attente, au présent (0, 4) : `REPLY` recevable ; diffuse dans le même mouvement la fin du silence (`END_EVENT` : take_floor, alice) et l'ouverture de la locution 1 (`ADD_LOCUTION` : speaker=alice, visibility=tous) → (1, 1) ; `REPLY` achevée | Coupe au présent : le silence est tronqué à (0, 4) — son ouverture et trois ticks —, extensions anticipées comprises, et reçoit sa fin ; la locution 1 d'Alice est ouverte, sans texte ; l'anticipation s'arrête à (1, 1) : elle attend le texte |
| 3 | Reçoit n° 2, `LOCUTION` « Bonjour. » : la frontière (1, 1) est résolue — l'ouverture n'a pas de durée —, `REPLY` recevable ; diffuse les ticks de texte, un par période (`EXTEND_LOCUTION` : `B`, `onj`, `our.`) → (1, 4) ; `REPLY` achevée avec le dernier tick : 3 ticks diffusés, 0 jeté, 3 au total ; puis attend indéfiniment (il ne crée pas de silence de lui-même) | Prolonge la locution 1 (ticks 1 à 3) ; le marqueur d'anticipation passe à (1, 4) |
| 4 | Reçoit n° 3, `STOP_SPEAKING`, après la diffusion du dernier tick ; le traite à la fin de son attente : `REPLY` recevable ; diffuse dans le même mouvement la fin de la locution (`END_EVENT` : stop_speaking, alice) et l'ouverture du silence 2 → (2, 1) ; `REPLY` achevée ; puis aussitôt le premier tick du silence → (2, 2) | Fixe la fin de la locution 1 ; crée le silence 2 (X ticks) ; anticipe |

**Points confirmés**

- Dans ce cas, le moteur crée des silences à deux moments :
  l'initialisation (silence d'ouverture, événement 0) et la fin de parole
  d'Alice (événement 2) ; pendant une attente, il n'en crée pas. Sans
  `STOP_SPEAKING`, le présent reste à (1, 4).
- La diffusion est une séquence d'`OPERATION`, une par tick, chacune
  portant le contenu du tick (cuts) ; la visibilité est portée par
  l'ouverture de l'événement. Noms et formes des opérations : voir
  `jidar/protocol/operation.py`.
- Le présent avance à l'envoi de chaque tick : au moment de l'envoi, il
  est déjà à la fin du tick diffusé. L'attente de rythme suit l'envoi et
  dure le temps du tick ; un tick d'ouverture n'en a pas : le tick
  suivant est diffusé aussitôt, dès qu'il existe et que sa frontière est
  réglée. Seules les requêtes déjà en file à cet instant sont traitées
  entre les deux, à la frontière 1 (cas 11).
  L'attente de rythme est distincte de l'attente indéfinie qui peut
  suivre (attente du texte, de la fin de parole).
- Pas de `HAS_FLOOR` : Alice voit qu'elle a la parole à l'ouverture de sa
  locution dans sa copie, et n'envoie son texte qu'ensuite. Si le texte
  n'arrive jamais, le présent reste à (1, 1) : rien n'est diffusé.
- Chaque événement terminé porte sa fin (spec I.2) : le silence
  d'ouverture, coupé par la prise de parole d'Alice (take_floor, alice) ;
  la locution, achevée (stop_speaking, alice). La copie la reçoit avec le
  tick d'ouverture de l'événement suivant.
- L'anticipation est déclenchée et arrêtée par la policy d'anticipation,
  dont le critère est hors sujet. Si le présent atteint la fin du silence
  alors que la policy ne demande plus d'`extend_silence`, le moteur
  attend : comportement de robustesse, qui ne devrait pas arriver.

## Cas 3 — `STOP_SPEAKING` reçu avant la fin de la diffusion

**Dispositif**

- Un seul participant dans la conversation : Alice, MJ, participant
  réactif.
- Transcript : vide. Marqueur présent à (-1, 0).

Le cas est identique au cas 2, sauf que le moteur reçoit `STOP_SPEAKING`
avant la fin de la diffusion de la locution.

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1–2 | Comme au cas 2 | Comme au cas 2 |
| 3 | Reçoit n° 2, « Bonjour. » : `REPLY` recevable ; diffuse `B` → (1, 2) ; reçoit n° 3, `STOP_SPEAKING`, pendant ce tick ; le traite à la fin de l'attente, au présent (1, 2) : `REPLY` recevable — la diffusion n'est pas interrompue : `onj` → (1, 3), `our.` → (1, 4) | Prolonge la locution 1 ; au traitement du `STOP_SPEAKING` : fixe la fin de la locution, à la fin du texte, et crée le silence 2 en avant du présent ; anticipe au-delà |
| 4 | Après l'attente du dernier tick, diffuse aussitôt la fin de la locution et l'ouverture du silence 2 → (2, 1) ; `REPLY` n° 3 achevée ; puis le premier tick du silence → (2, 2) | L'anticipation continue |

**Points confirmés**

- Une fin de parole reçue pendant la diffusion d'une locution ne
  l'interrompt pas : la locution se termine à la fin du texte transmis,
  et tous ses ticks sont diffusés, avec leurs attentes de rythme.
- La diffusion de la locution terminée, le silence commence aussitôt,
  sans attente indéfinie : la fin et l'ouverture du silence partent une
  période de rythme après le dernier tick.
- Le silence 2 est créé au traitement de la fin de parole, en avant du
  présent, et la partie spéculative anticipe au-delà — même mécanisme que
  le cas 6, où le silence suit la locution de Zorro.
- La fin de parole reçoit `REPLY` recevable à son traitement, achevée
  quand sa fin est diffusée.

## Cas 4 — Relais entre deux participants réactifs

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Benjamin
  (joueur, réactif).
- Transcript : vide. Marqueur présent à (-1, 0).

**Comportement du moteur**

Lignes 1–4 : déroulement identique au cas 2 ; ligne 5 et suivantes :
Benjamin prend la parole pendant la diffusion du silence 2. Benjamin
reçoit les mêmes opérations qu'Alice ; les réponses ne vont qu'à
l'auteur de la requête.

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1–4 | Comme au cas 2 ; le silence 2 se diffuse | Comme au cas 2 |
| 5 | Reçoit la requête n° 1 de Benjamin, `TAKE_FLOOR`, pendant le tick 2 du silence ; la traite au présent (2, 3) : `REPLY` recevable ; diffuse la fin du silence (take_floor, benjamin) et l'ouverture de la locution 3 (speaker=benjamin) → (3, 1) ; `REPLY` achevée | Coupe au présent : le silence 2 est tronqué à (2, 3), extensions anticipées comprises, et reçoit sa fin ; ouvre la locution 3 de Benjamin ; l'anticipation attend son texte |
| 6 | Reçoit n° 2, « Bonjour ! » (4 ticks de texte : `B`, `onj`, `our`, ` !`) : `REPLY` recevable ; diffuse les ticks → (3, 5) ; `REPLY` achevée : 4 ticks diffusés | Prolonge la locution 3 |
| 7 | Reçoit n° 3, `STOP_SPEAKING` ; le traite à la fin de l'attente du dernier tick : `REPLY` recevable ; diffuse la fin de la locution et l'ouverture du silence 4 ; `REPLY` achevée ; le silence se diffuse | Fixe la fin de la locution 3 ; crée le silence 4 ; anticipe |

**Points confirmés**

- « Le moteur attend » signifie qu'il ne diffuse rien : le présent ne
  s'avance pas, aucune `OPERATION` n'est envoyée.
- Le MJ demande la parole comme les autres, y compris à l'ouverture.
- Une prise de parole coupe toujours au présent. Traitée à la frontière
  (1, 4), avant que la fin d'Alice soit diffusée — reçue pendant le
  dernier tick d'Alice, avant ou après son `STOP_SPEAKING` —, elle coupe
  la locution d'Alice à sa fin, qui devient « take_floor, benjamin »
  (spec I.2, I.6) : aucun silence n'est créé entre les deux locutions (la
  locution de Benjamin est l'événement 2). Le `STOP_SPEAKING` d'Alice,
  traité avant, est recevable puis achevé sans effet ; traité après, il
  est irrecevable (`not_speaking`).
- Sans LLM, une prise de parole humaine ne tombe pas à la frontière
  (2, 1) du silence : reçue avant la fin d'Alice, elle est traitée à
  (1, 4) ; reçue après, elle trouve l'ouverture du silence et son premier
  tick déjà diffusés, partis dans le même traitement, et coupe au plus
  tôt à (2, 2). Avec un LLM, elle peut y tomber (cas 8).
- Indices des événements après coupure : l'événement tronqué garde son
  indice, le nouvel événement prend l'indice suivant — ici : silence
  d'ouverture (0), locution d'Alice (1), silence (2), locution de
  Benjamin (3), nouveau silence (4).

## Cas 5 — Un participant spéculatif passif

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Zorro
  (spéculatif, LLM).
- Zorro n'agit pas : il répond « rien » à chaque demande.
- Transcript : vide. Marqueur présent à (-1, 0).

Le cas définit l'échange moteur ↔ participant spéculatif pendant un
déroulement normal (conception 3, exemple en 3.7) : Zorro porte une copie
du transcript ; le moteur y envoie des opérations et lui demande s'il
souhaite agir, sur des lots de M ticks, un lot après l'autre. La demande
précède la diffusion aux humains : Zorro voit le texte entier d'un
événement dès qu'il est ajouté, avant que les humains l'aient entendu.
Les opérations et les demandes d'un LLM lui parviennent dans l'ordre,
une demande à la fois.

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | — | Fournit le silence d'ouverture à Zorro, en une opération (`ADD_SILENCE(9)` : l'ouverture et 9 ticks) ; demande sur le lot ]0, 5] |
| 2 | Diffuse le silence d'ouverture comme au cas 2, sans jamais franchir une frontière non réglée | Zorro répond « rien » sur chaque lot : le marqueur d'anticipation avance à la fin du lot, et le lot suivant est demandé (]5, 10], puis ]10, 15] après l'extension, portée à sa copie) |
| 3 | Reçoit n° 1, `TAKE_FLOOR` d'Alice ; la traite au présent (0, 4) : `REPLY` recevable ; diffuse la fin du silence et l'ouverture de la locution 1 → (1, 1) ; `REPLY` achevée | Coupe au présent : `TRUNCATE((0, 4))`, `END_EVENT` et `ADD_LOCUTION` à Zorro ; la demande en cours est annulée si possible, sa réponse ignorée dans tous les cas (elle porte sur une anticipation qui n'est plus) ; demande sur le lot ]0, 1], l'ouverture de la locution |
| 4 | Reçoit n° 2, « Bonjour. » : `REPLY` recevable ; diffuse chaque tick de texte dès que la frontière qui le précède est réglée, au rythme de la diffusion | Prolonge la locution ; envoie le texte entier à Zorro (`EXTEND_LOCUTION`) et demande sur le lot ]1, 4] ; « rien » : le marqueur d'anticipation passe à (1, 4) |
| 5 | Reçoit n° 3, `STOP_SPEAKING` ; diffuse la fin de la locution et l'ouverture du silence 2 | Fixe la fin, crée le silence 2 ; les fournit à Zorro (`END_EVENT`, `ADD_SILENCE(9)`) et demande sur ses lots ; anticipe |

**Points confirmés**

- Le moteur demande à Zorro s'il souhaite agir sur **chaque bloc ajouté**
  à sa copie, par lots de M ticks : événements initiaux, ouvertures,
  contenu humain ajouté, blocs ajoutés par l'anticipation — la demande
  précède la diffusion aux humains.
- La réponse « rien » n'a d'effet que l'avancement du marqueur
  d'anticipation, à la fin du lot réglé ; l'anticipation reste pilotée
  par la policy.
- Le LLM ne connaît pas la position du présent : aucun marqueur ne lui
  est envoyé. Il reçoit tout ce qu'il voit du transcript, annotations
  comprises, par opérations sur sa copie, dès qu'elles sont inscrites —
  souvent avant leur diffusion aux humains.
- Les actions d'un LLM sont des réponses aux demandes, pas des requêtes :
  pas de `REPLY` au LLM.

## Cas 6 — Un LLM prend la parole pendant un silence

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Zorro
  (spéculatif, LLM, 0,25 s par réponse).
- Transcript : vide. Marqueur présent à (-1, 0).

Le déroulement est identique au cas 5 jusqu'au silence 2 ; la différence :
Zorro répond à la demande sur le lot ]5, 10] du silence par une prise
de parole à la frontière 7. Zorro n'envoie pas de requête `TAKE_FLOOR` :
son action est une **réponse à la demande**, ancrée sur une frontière du
lot demandé.

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| A | Comme au cas 5, lignes 1 à 5 ; le silence 2 se diffuse | Comme au cas 5 ; demande sur ]0, 5] du silence 2 (« rien »), puis sur ]5, 10] |
| B1 | Poursuit la diffusion du silence ; si le présent atteint (2, 7) avant la réponse de Zorro, il attend | Reçoit la réponse : prendre la parole à 7 ; tronque le silence à (2, 7) (`TRUNCATE` à Zorro), lui donne sa fin (take_floor, zorro), ouvre la locution 3 de Zorro (`ADD_LOCUTION`) ; pose le lot ]0, 1], son ouverture, puis demande à Zorro de la remplir (`generate()`) ; le marqueur d'anticipation passe à (2, 7), puis à (3, 1) quand Zorro a répondu |
| B2 | Le présent atteint (2, 7), réglée : diffuse dans le même mouvement la fin du silence 2 (take_floor, zorro) et l'ouverture de la locution 3 → (3, 1) ; attend que le premier tick de texte existe et que la frontière (3, 1) soit réglée | Attend le segment de Zorro |
| B3 | — | Reçoit le segment de Zorro, « Je m'appelle Zorro, je suis un LLM. » (14 ticks de texte), final : prolonge la locution 3 et lui donne sa fin (stop_speaking, zorro) ; les envoie à Zorro (`EXTEND_LOCUTION`, `END_EVENT`) ; demande sur les lots ]1, 6], ]6, 11], ]11, 15] — l'auteur est interrogé sur sa propre locution |
| B4 | Diffuse le texte de Zorro, tick par tick, à mesure que les lots sont réglés → (3, 15) | Zorro répond « rien » sur chaque lot ; le marqueur d'anticipation atteint la fin du transcript, la fin de la locution est connue : crée le silence 4 en avant du présent, le fournit à Zorro et demande sur ses lots ; anticipe |
| B5 | Diffuse la fin de la locution 3 et l'ouverture du silence 4 ; le silence se diffuse | L'anticipation continue |

**Points confirmés**

- Les demandes sont **asynchrones** : la réponse peut arriver pendant la
  diffusion du lot visé. Le présent ne franchit jamais une frontière non
  réglée : si Zorro tarde, il attend au point d'action.
- L'ouverture de la locution de Zorro est diffusée sans attendre sa
  génération ; son premier tick de texte attend d'être généré et que sa
  frontière soit réglée : plus d'une période de rythme passe entre les
  deux si la génération est lente.
- Le texte d'un LLM arrive par segments ; le dernier est marqué final, et
  tient lieu de fin de parole : la locution reçoit la fin `stop_speaking`.
  Quand le marqueur d'anticipation atteint la fin d'une locution
  terminée, la partie spéculative crée le silence qui suit, en avant du
  présent.
- Une intervention **humaine** remet en cause la suite anticipée au-delà
  de sa frontière. Une prise de parole humaine coupe au présent : la
  prise de parole de Zorro, à une frontière plus loin, est jetée ; à la
  même frontière, elle cède à celle de l'humain, de même priorité (cas
  10). Une main levée est inscrite à la première frontière permise (spec
  II.1) et remet en cause ce qui la suit (cas 9) ; si c'est la frontière
  même où Zorro prend la parole, la prise de parole tient — les actions
  d'une même frontière sont indépendantes (spec I.3) — et sa locution est
  régénérée, la main levée dans son contexte (spec III.1).
- **L'auteur est demandé sur son propre bloc**, dès son ouverture : il
  pourrait lever la main ou commencer un silence sur sa propre locution.
- Le silence tronqué n'est pas redemandé : le lot ]5, 10] est réglé
  jusqu'au point d'action, et rien n'est posé au-delà dans le silence.

## Cas 7 — Un LLM prend la parole en pleine locution

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Zorro
  (spéculatif, LLM, 0,25 s par réponse).
- Transcript : vide. Marqueur présent à (-1, 0).

Le déroulement est identique au cas 6 jusqu'à la prise de parole
d'Alice ; la différence : sur le lot ]1, 4] de sa locution « Bonjour. »,
Zorro répond par une prise de parole à la frontière 3, après `onj`. Le
contenu tronqué est entièrement du contenu humain : seul le tick non
diffusé, `our.`, est supprimé.

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| A | Comme au cas 6 jusqu'à l'ouverture de la locution 1 d'Alice → (1, 1) ; reçoit n° 2, « Bonjour. » : `REPLY` recevable | Pose le lot ]0, 1] (l'ouverture) ; puis envoie le texte à Zorro et pose le lot ]1, 4] |
| B1 | La frontière (1, 1) est réglée : diffuse `B` → (1, 2) ; attend que (1, 2) soit réglée | Reçoit la réponse sur ]1, 4] : prendre la parole à 3 ; tronque la locution d'Alice à (1, 3) (`TRUNCATE` à Zorro), lui donne sa fin (take_floor, zorro), ouvre la locution 2 de Zorro, pose le lot ]0, 1] et demande `generate()` ; le marqueur d'anticipation passe à (1, 3) |
| B2 | Diffuse `onj` → (1, 3) ; reçoit n° 3, `STOP_SPEAKING` d'Alice, envoyé après `onj` ; le traite à la fin de l'attente, au présent (1, 3) : `REPLY` recevable ; diffuse la fin de la locution d'Alice (take_floor, zorro) et l'ouverture de celle de Zorro → (2, 1) ; `REPLY` n° 3 achevée sans effet ; `REPLY` n° 2 achevée : 2 ticks diffusés, 1 jeté, 3 au total | La fin naturelle d'Alice, arrivée après la coupure de Zorro à la même frontière, lui cède (spec I.6) |
| B3 | Comme au cas 6, lignes B3 à B5 : le texte de Zorro, puis le silence 3 | Comme au cas 6 |

**Points confirmés**

- Le point d'action est en avant du présent au moment où l'action est
  traitée : le présent ne franchit pas la frontière (1, 2) avant que le
  lot ]1, 4] soit réglé, et la locution tronquée est diffusée seulement
  jusqu'au point d'action.
- Le tick non diffusé (`our.`) ne l'est jamais : la voie humaine ne
  défait rien, pas de `TRUNCATE` aux humains ; la troncature n'est
  envoyée qu'à la copie de Zorro. La vue humaine de la locution s'arrête
  à la frontière 3, après `onj`.
- La prise de parole n'implique aucune annotation : la locution coupée
  porte sa fin, que les humains reçoivent avec l'ouverture de la locution
  de Zorro. Pas de message « perte de la parole » à Alice : sa copie le
  montre ; la rendre visible, y compris si elle continue de taper, est un
  point de l'IHM.
- L'action du LLM est une réponse à la demande, traitée sans réponse
  `REPLY` (cas 5). Aucun lot n'est posé au-delà du point d'action dans la
  locution d'Alice.
- Indices des événements après coupure : silence d'ouverture (0),
  locution tronquée d'Alice (1), locution de Zorro (2), silence (3).

## Cas 8 — Ouverture d'une locution ; fin et ouverture dans le même mouvement

Le cas 2 vu sous l'angle du tick d'ouverture, avec un second humain
qui prend la parole au début du silence qui suit.

**Dispositif**

- Deux participants : Alice (MJ) et Benjamin, réactifs.
- Transcript : vide. Marqueur présent à (-1, 0).

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0 : X ticks,
ouverture comprise) et place les marqueurs présent et d'anticipation à
(0, 0).

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse le tick d'ouverture du silence (`ADD_SILENCE(0)`, visibility=tous) → (0, 1), sans attente de rythme ; puis les ticks de silence (`EXTEND_SILENCE(1)`), attente de rythme entre chaque tick | Anticipe : `extend_silence` (X) tant que la policy le demande |
| 2 | Reçoit la requête `TAKE_FLOOR` d'Alice pendant le tick k − 1 ; la traite à la fin de son attente, au présent (0, k) : `REPLY` recevable ; dans le même mouvement, diffuse la fin du silence (`END_EVENT` : take_floor, alice) et le tick d'ouverture de la locution 1 (`ADD_LOCUTION` : speaker=alice) → (1, 1) ; `REPLY` achevée | Coupe au présent : le silence est tronqué à (0, k), reçoit sa fin ; la locution 1 d'Alice est ouverte, sans texte ; le marqueur d'anticipation passe à (1, 1) ; l'anticipation s'arrête là : elle attend le texte |
| 3 | Reçoit la requête `LOCUTION` « Bonjour. » d'Alice : `REPLY` recevable ; diffuse les ticks de texte (`EXTEND_LOCUTION` : `B`, `onj`, `our.`) → (1, 4) ; `REPLY` achevée quand le présent dépasse le dernier tick : 3 ticks diffusés, 0 jeté, 3 au total | Prolonge la locution 1 (ticks 1 à 3) ; le marqueur d'anticipation passe à (1, 4) |
| 4 | Reçoit `STOP_SPEAKING` d'Alice après la diffusion de son dernier tick ; le traite à la fin de l'attente : `REPLY` recevable ; diffuse dans le même mouvement la fin de la locution (`END_EVENT` : stop_speaking, alice) et l'ouverture du silence 2 (`ADD_SILENCE(0)`) → (2, 1) ; `REPLY` achevée ; puis aussitôt le premier tick du silence (`EXTEND_SILENCE(1)`) → (2, 2) | Fixe la fin de la locution 1 ; crée le silence 2 (X ticks, ouverture comprise) |
| 5 | Reçoit `TAKE_FLOOR` de Benjamin pendant ce premier tick ; le traite au présent (2, 2) : `REPLY` recevable ; diffuse la fin du silence 2 (take_floor, benjamin) et l'ouverture de la locution 3 (speaker=benjamin) → (3, 1) ; `REPLY` achevée | Tronque le silence 2 à (2, 2) : un silence d'un tick, 0,1 s ; ouvre la locution 3 de Benjamin |

**Points confirmés**

- Pas de `HAS_FLOOR` : un humain voit qu'il a la parole à l'ouverture de
  sa locution dans sa copie, et n'envoie son texte qu'ensuite ; il la perd
  quand sa copie reçoit la fin de sa locution.
- La fin d'un événement n'est jamais diffusée seule : elle part avec le
  tick d'ouverture du suivant, une fois réglée la frontière qui les
  sépare, et aucune requête n'est traitée entre les deux. Le présent passe
  de (i, durée) à (i + 1, 1) ; il n'est jamais nommé (i + 1, 0).
- Une locution terminée par son locuteur est toujours suivie d'un
  silence. Il dure 0 s si quelqu'un prend la parole dès son ouverture,
  à la frontière 1 : un LLM, qui y est interrogé ; un humain, si sa
  requête est en file quand cette frontière est résolue. Sans LLM, elle
  l'est dans le même traitement que la diffusion de l'ouverture : aucune
  requête ne peut arriver entre les deux, et le premier tick part
  aussitôt (ligne 5). Avec un LLM, la frontière 1 attend sa réponse sur
  le premier lot du silence : une prise de parole reçue pendant cette
  attente y est traitée, et le silence dure 0 s. Un silence de 0 s ne
  s'affiche pas : `[MJ Alice parle] Bonjour.` puis `[Benjamin parle] …`.
- Si le `TAKE_FLOOR` de Benjamin est traité à la frontière (1, 4), avant
  que la fin d'Alice soit diffusée — reçu pendant le dernier tick d'Alice,
  avant ou après son `STOP_SPEAKING` —, Benjamin coupe la locution à sa
  fin, qui devient « take_floor, benjamin » (spec I.2, I.6), et le
  silence 2 anticipé est jeté ; le `STOP_SPEAKING` est achevé sans effet,
  ou irrecevable s'il est traité après.
- Si Alice reprend la parole (`TAKE_FLOOR`) avant que sa fin soit
  diffusée, sa fin est annulée : sa locution continue (spec II.1) ; le
  `STOP_SPEAKING` est achevé sans effet, la reprise effectuée aussitôt.
  Une coupure LLM déjà réglée à la frontière de cette fin a lieu quand
  même : la reprise prolonge la locution, elle ne coupe personne et
  n'est pas arbitrée.
- Deux `TAKE_FLOOR` reçus pendant le même tick sont traités l'un après
  l'autre : le premier clôt la frontière et ouvre sa locution ; le second
  est traité à la frontière suivante, la frontière 1 de cette locution,
  et la coupe — `[MJ Alice parle] [Benjamin coupe la parole]` (spec
  II.5).
- Un `STOP_SPEAKING` sans texte termine une locution sans texte, suivie
  d'un silence : la vue montre `[MJ Alice parle] [MJ Alice s'interrompt]`.

## Cas 9 — Un geste humain jette une coupure LLM anticipée

**Dispositif**

- Alice (MJ) et Benjamin, réactifs ; Zorro, spéculatif.
- Alice a la parole et transmet d'un coup « Bonjour, comment allez-vous
  aujourd'hui mes amis ? » : 17 ticks de texte, locution de 18 ticks ;
  frontières entre mots de la locution : 1, 4, 7, 10, 14, 16, 18.
- Zorro prend la parole à la frontière 7 (après « comment »).

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse la locution 1, tick par tick, jusqu'à (1, 3) | Pose à Zorro le lot ]0, 1], l'ouverture, puis ]1, 6] (rien), puis ]6, 11] : Zorro prend la parole à 7. Le moteur **garde** le texte d'Alice au-delà de 7 ; tronque la locution à 7 (`TRUNCATE` à Zorro), lui donne sa fin (take_floor, zorro), ouvre la locution 2 de Zorro et demande `generate()` ; le marqueur d'anticipation passe à (1, 7) — le lot est réglé jusqu'à l'action —, puis à (2, 1) quand Zorro a répondu sur le lot ]0, 1], le tick d'ouverture de sa propre locution |
| 2 | Reçoit `RAISE_HAND` de Benjamin au présent (1, 3), au milieu de « Bonjour, » : `REPLY` recevable ; la première frontière entre mots est 4 | Agit à (1, 4) : troncature (`TRUNCATE((1, 4))` à Zorro) — la coupure de Zorro est jetée avec sa locution, la génération annulée ; la locution d'Alice, raccourcie, n'a plus de fin : **Alice a de nouveau la parole** ; annotation `hand_raise` de Benjamin à 4 ; puis remise de la fin du texte d'Alice, de 4 à 7, et du texte gardé au-delà de 7 ; nouveau lot ]4, 9] |
| 3 | Diffuse l'annotation juste après le tick 3, puis la suite du texte d'Alice ; `REPLY` achevée du geste quand le présent atteint l'annotation | La locution d'Alice se poursuit comme si Zorro n'avait jamais agi |

**Points confirmés**

- Le texte d'un humain n'est jamais perdu à cause d'une action anticipée
  qui n'a pas eu lieu : tant que le présent n'a pas atteint la coupure de
  Zorro, le moteur garde ce qu'Alice a transmis au-delà — y compris les
  morceaux et la fin de parole qui arrivent ensuite (requêtes recevables,
  pas encore achevées).
- La parole se lit sur le transcript : jeter la coupure de Zorro suffit à
  la rendre à Alice. Même chose si c'est un LLM que Zorro coupait : sa
  locution, raccourcie, perd sa fin, et la suite est générée.
- Si le présent atteint (1, 7) avant tout geste, la coupure de Zorro est
  diffusée (`END_EVENT` : take_floor, zorro, puis l'ouverture de sa
  locution) et le texte gardé est jeté : les requêtes `LOCUTION` d'Alice
  sont achevées avec leurs ticks jetés ; ses requêtes suivantes sont
  irrecevables (`not_speaking`).
- Si le geste tombe à la frontière même de la coupure (7), la coupure
  tient (actions d'une même frontière, spec I.3) : la locution de Zorro
  est rouverte vide et régénérée, l'annotation dans son contexte.

## Cas 10 — Une coupure humaine à une frontière en attente

**Dispositif**

- Alice (MJ) et Benjamin, réactifs ; Zorro, spéculatif et lent (0,5 s par
  réponse).
- Alice parle ; le présent a rattrapé l'anticipation : il est à (1, k),
  une frontière entre mots dont la réponse de Zorro est attendue.

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Reçoit `TAKE_FLOOR` de Benjamin ; la frontière du présent (1, k) n'est pas réglée : la requête reste en file, rien n'est diffusé | Le transcript ne change pas : le lot en cours, dont k est la première frontière, attend la réponse de Zorro |
| 2a | La frontière est résolue : traite la requête de Benjamin, `REPLY` recevable ; diffuse, dans le même mouvement, la fin de la locution d'Alice et l'ouverture de celle de Benjamin ; `REPLY` achevée | Zorro répond « rien » ; la coupure de Benjamin est appliquée — troncature à (1, k), fin (take_floor, benjamin), locution de Benjamin ouverte |
| 2b | Idem | Zorro répond « prendre la parole à k » : sa coupure, inscrite au règlement du lot, cède à celle de Benjamin, de même priorité (spec I.6) ; la coupure de Benjamin est appliquée comme en 2a |
| 2c | Idem, en diffusant d'abord l'annotation de Zorro | Zorro répond « lever la main à k » : l'annotation `hand_raise` de Zorro est inscrite à k, puis la coupure de Benjamin est appliquée comme en 2a |

**Points confirmés**

- Le présent ne franchit jamais une frontière dont les réponses LLM sont
  attendues, coupure humaine ou non ; l'humain attend le LLM pour voir sa
  locution s'ouvrir. Son interface peut le laisser taper, et envoie le
  texte à l'ouverture.
- La coupure humaine est réglée avec les réponses LLM de sa frontière,
  comme une action de plus du lot : une coupure LLM de priorité égale ou
  inférieure lui cède, une insertion LLM s'applique avec elle, les
  réponses au-delà de k sont jetées. Les requêtes qui la suivent dans la file attendent avec elle,
  puis la frontière suivante : une seconde prise de parole, reçue au même
  instant, coupera la locution de Benjamin à sa frontière 1. (L'option où
  la coupure humaine abandonne ces réponses est notée dans la spec III.2,
  non retenue.)
- Si c'est un MJ LLM qui pilote un aparté à k, l'aparté a lieu (spec
  I.6) ; la prise de parole de Benjamin reste en tête de file, examinée
  à la frontière 1 du silence de l'aparté : recevable s'il en est
  membre, irrecevable (`frozen`) sinon.

## Cas 11 — Un aparté : la fin, l'événement et le silence dans le même mouvement

**Dispositif**

- Alice (MJ), Benjamin et Charlie, réactifs.
- Silence d'ouverture en cours ; Alice déclenche un aparté avec Benjamin
  au présent (0, k).

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Reçoit `ASIDE_START` (participants : alice, benjamin) : `REPLY` recevable ; dans le même mouvement, diffuse la fin du silence (aside_start, alice), l'événement d'aparté (`ADD_EVENT`, à tous) et l'ouverture du silence 2 (`ADD_SILENCE(0)` à Alice et Benjamin, `SKIP_EVENT` à Charlie) → (2, 1) ; `REPLY` achevée | Tronque le silence 0 à (0, k), lui donne sa fin ; ajoute l'événement d'aparté 1 et le silence 2 (X ticks, ouverture comprise, visible des membres), créés ensemble |
| 2 | Reçoit `RAISE_HAND` de Charlie, envoyé avant qu'il connaisse l'aparté : `REPLY` recevable ; l'état déclaré de Charlie a la main levée | Rien à inscrire : Charlie est gelé ; le transcript s'y conformera à la première frontière où il ne l'est plus |
| 3 | Reçoit `TAKE_FLOOR` de Benjamin pendant le même tick que l'`ASIDE_START`, après lui : la coupure d'Alice a clos la frontière, la requête de Benjamin est traitée à la suivante, au présent (2, 1) : `REPLY` recevable ; diffuse aux membres la fin du silence 2 et l'ouverture de la locution 3 ; `SKIP_EVENT` à Charlie | Tronque le silence 2 à (2, 1) : 0 s ; ouvre la locution 3 de Benjamin, visible des membres |

**Points confirmés**

- Aucune requête n'est traitée entre la fin de l'événement coupé,
  l'événement d'aparté et l'ouverture du silence : il n'y a pas d'instant
  où le présent serait au début de l'événement d'aparté.
- Le geste d'un absent, à tout moment de l'aparté — parti avant que son
  interface connaisse l'aparté, par exemple —, n'est pas perdu : il est inscrit à la fin de l'aparté, à la
  frontière 1 du silence qui suit — `[Fin d'aparté] [Charlie lève la
  main]` — et achevé quand le présent l'atteint (spec II.1). Une prise de
  parole d'un absent est refusée (`frozen`).
- Un aparté commence et finit par un silence, éventuellement de 0 s :
  la vue de Benjamin montre `[Aparté : MJ Alice, Benjamin]` puis
  `[Benjamin parle] …`. De même, un `ASIDE_START` juste après un
  `ASIDE_END` laisse entre eux un silence de 0 s, dont le tick
  d'ouverture est le tick de flux principal de la spec I.8.

## Cas 12 — Un LLM coupé avant son premier mot

**Dispositif**

- Alice (MJ) et Benjamin, réactifs ; Zorro, spéculatif.
- Alice transmet « Bonjour. » (locution 1 : ouverture et 3 ticks de
  texte) ; Zorro prend la parole à la frontière 4, la fin du texte ; sa
  génération est lente.

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse la locution d'Alice jusqu'à (1, 4) ; la frontière 4 est réglée : diffuse dans le même mouvement la fin (take_floor, zorro) et l'ouverture de la locution 2 de Zorro → (2, 1) | Tronque à (1, 4) — rien à jeter —, fixe la fin, ouvre la locution 2 de Zorro, pose le lot ]0, 1] sur son ouverture et demande `generate()` |
| 2 | Le présent attend à (2, 1) : la frontière est réglée quand les LLM ont répondu sur l'ouverture, mais le tick suivant n'existe pas encore (génération en cours) | Attend le segment de Zorro |
| 3 | Reçoit `TAKE_FLOOR` de Benjamin au présent (2, 1) : `REPLY` recevable ; diffuse la fin de la locution de Zorro (take_floor, benjamin) et l'ouverture de celle de Benjamin | Tronque à (2, 1) : la locution de Zorro reste réduite à son ouverture et reçoit sa fin ; la génération est annulée (`Cancel`) ; ouvre la locution 3 de Benjamin |

**Points confirmés**

- La vue montre `[MJ Alice parle] Bonjour. [Zorro coupe la parole]`, puis
  `[Zorro parle] [Benjamin coupe la parole]`, puis la locution de
  Benjamin : chacun voit que Zorro avait pris la parole, sans événement
  de durée nulle et sans que Benjamin attende la première syllabe de
  Zorro.
- La demande sur l'ouverture part avant la génération : Zorro, qui traite
  ses demandes l'une après l'autre, y répond d'abord, et la frontière 1
  est réglée sans attendre son premier segment. Si les réponses des LLM
  sur l'ouverture sont encore attendues à la ligne 3, la diffusion les
  attend (cas 10).
