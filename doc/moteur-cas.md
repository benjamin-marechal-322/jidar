# Le moteur — cas de comportement

Document de travail : les comportements attendus du moteur, cas par cas —
le contrat comportemental du paquet `jidar.engine`. Il s'appuie sur
`doc/specification.md` et sur la conception du moteur
(`doc/conception.md`, section 4) ; chaque cas deviendra un test.

Règle de description : on se place **uniquement du point de vue du moteur**
et de ses interfaces avec les participants — ce que le moteur reçoit, ce
qu'il fait au transcript, ce qu'il envoie. On ne décrit pas ce que font les
participants.

## Vocabulaire : ticks et frontières

- Un **tick** est une portion atomique d'un événement (une syllabe d'une
  locution, un pas de silence). Les ticks d'un événement sont numérotés
  **à partir de 0** : un événement de n ticks a les ticks 0 à n − 1.
- Une **frontière** est le moment entre deux ticks successifs. Les
  frontières d'un événement de n ticks sont numérotées de 0 à n : la
  frontière b est entre le tick b − 1 et le tick b (la frontière 0 est le
  début de l'événement, la frontière n sa fin).
- Un **marqueur** (le présent, le marqueur d'anticipation, un point
  d'action) désigne une frontière : `(i, b)` est la frontière b de
  l'événement i — b ticks de l'événement i sont avant lui.
- Un **lot** est un intervalle de ticks `[a, b[` ; une action sur ce lot
  se joue à une frontière de `]a, b]` (à l'issue d'un tick du lot).

Exemple : « Bonjour. » a 3 ticks — tick 0 `B`, tick 1 `onj`, tick 2
`our.` ; une action à la frontière 2 se joue à l'issue du tick 1 (après
`onj`), et le marqueur `(1, 2)` signifie que les ticks 0 et 1 de
l'événement 1 sont avant lui.

## Les deux parties du moteur

Le moteur est décrit comme deux parties qui travaillent de concert,
chacune avec son propre marqueur.

Principe : le moteur utilise **dès que possible** les informations dont
il dispose, pour anticiper ou pour annuler des anticipations.

- La **partie réactive** est en charge du marqueur **présent** : elle
  diffuse le transcript tick par tick en temps réel (attentes de rythme
  entre chaque tick), attend indéfiniment les messages humains
  (`STOP_SPEAKING`, `LOCUTION`), gère les demandes de parole
  (`TAKE_FLOOR` / `HAS_FLOOR`).
- La **partie spéculative** est en charge du marqueur
  d'**anticipation** : tout ce qui précède ce marqueur est entièrement
  anticipé (génération + interruption) et géré par elle — en
  particulier l'anticipation (`extend_silence` selon la policy) et tout
  l'échange avec les participants spéculatifs (opérations sur la
  réplique, demandes d'action, `TRUNCATE`, traitement des actions des
  LLMs).
- Les **demandes d'action** aux participants spéculatifs portent sur
  des locutions ou des silences, sur des **lots de M ticks** (M est un
  paramètre du moteur), un lot après l'autre, et non sur le segment
  entier — sauf si le segment est de taille inférieure à M.
- **Avancement du marqueur d'anticipation** : le marqueur
  d'anticipation avance par à-coups, à la fin de chaque lot réglé — un
  lot est réglé quand tous les participants spéculatifs y ont répondu
  (avec un seul participant, à sa réponse). Sans participant
  spéculatif, il avance sans attendre de réponse : à la fin de chaque
  bloc anticipé (silence d'ouverture, puis chaque `extend_silence`) et
  à la fin de chaque locution ajoutée (le contenu étant connu à la
  réception de la `LOCUTION`, personne à demander).
- **Génération de la suite** : la partie spéculative génère la suite
  (silence ou locution d'un participant spéculatif) qu'une fois le
  marqueur d'anticipation arrivé à la fin du transcript — la création
  ou l'extension d'un silence se fait quand le marqueur d'anticipation
  ne peut plus avancer sans la création de ce silence. Après une
  locution humaine, la génération attend le `STOP_SPEAKING` (le moteur
  ne crée pas de silence de lui-même) ; après une locution de LLM, elle
  attend le signal de fin de parole.
- **Pendant l'attente d'une `LOCUTION`** (présent gelé), la région
  spéculative est coupée au présent dès que la décision de donner la
  parole est prise (et non à la réception de la `LOCUTION`) ;
  l'anticipation est en pause — pour anticiper, il est nécessaire de
  connaître le contenu de la locution, et c'est justement ce qui
  bloque. Les demandes de lot déjà posées sont annulées si possible,
  et leurs retours sont dans tous les cas ignorés — ils portent sur
  une anticipation qui n'est plus.
- **L'initialisation** crée le silence d'ouverture (X ticks, paramètre
  du moteur) et place les marqueurs présent et d'anticipation à (0, 0)
  — le silence d'ouverture n'est pas un cas à part : il est géré comme
  les autres silences (génération et anticipation par la partie
  spéculative, diffusion par la partie réactive).
- **Règle** : le présent de la partie réactive n'a pas le droit d'être
  en avance sur le marqueur d'anticipation.

## Cas 1 — Aucun participant

**Dispositif**

- Aucun participant dans la conversation.
- Transcript : vide. Marqueur présent à (-1, 0).

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Avance le présent, tick par tick, en temps réel : le rythme de la diffusion est dicté par la `PacingPolicy` ; le marqueur présent ne précède jamais le marqueur d'anticipation | Anticipe selon l'`AnticipationPolicy` : `extend_silence` (de durée X chacune) — le silence s'étend indéfiniment ; l'anticipation a toujours quelques longueurs d'avance sur le présent, selon ce qui est dicté par l'`AnticipationPolicy` ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé (silence d'ouverture, puis chaque extension) |

**Points confirmés**

- Sans participant, l'attente du moteur consomme le temps réel :
  l'attente de rythme (`PacingPolicy`) a lieu entre chaque tick — un
  tick de silence par période de rythme.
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

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse le silence d'ouverture, tick par tick (nombre strictement positif de ticks) : `ADD_SILENCE` puis `EXTEND_SILENCE` (visibility=tous), le présent avançant avant l'envoi de chaque opération, attente de rythme entre chaque tick ; le marqueur présent ne précède jamais le marqueur d'anticipation | Anticipe : `extend_silence` (de durée X chacune) tant que la policy le demande ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé (silence d'ouverture, puis chaque extension) |
| 2 | Reçoit `TAKE_FLOOR` d'Alice, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (0, k), k ≥ 1) | Dès la décision de donner la parole à Alice, coupe sa région au présent (le silence d'ouverture est tronqué à la frontière du présent, extensions anticipées comprises) et replace le marqueur d'anticipation au présent ; l'anticipation est en pause (anticiper nécessite le contenu de la locution, qui est ce qui bloque) |
| 3 | Reçoit `LOCUTION` « Bonjour. » d'Alice ; place le présent à (1, 0) ; diffuse la locution, tick par tick : `ADD_LOCUTION` (speaker=alice, text/cuts=`B\|`, visibility=tous) → (1, 1), `EXTEND_LOCUTION` (text/cuts=`onj\|`) → (1, 2), `EXTEND_LOCUTION` (text/cuts=`our.\|`) → (1, 3) ; le marqueur présent ne précède jamais le marqueur d'anticipation ; attend indéfiniment (il ne crée pas de silence de lui-même) | Ajoute l'événement locution 1 (3 ticks) juste après le présent ; le marqueur d'anticipation avance à la fin de la locution (contenu connu à la réception de la `LOCUTION`, personne à demander) |
| 4 | Reçoit `STOP_SPEAKING` d'Alice ; place le présent à (2, 0) ; le silence se diffuse (tick par tick, attentes de rythme entre chaque tick) | Crée l'événement silence 2 (X ticks) juste après le présent ; anticipe : `extend_silence` (de durée X chacune) tant que la policy le demande ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé |

**Points confirmés**

- Dans ce cas, le moteur crée des événements silence (X ticks, paramètre
  du moteur) à deux moments : l'initialisation (silence d'ouverture,
  événement 0) et en réponse à `STOP_SPEAKING` (événement 2, ligne 4) ;
  pendant une attente, il n'en crée pas.
- La diffusion est une séquence d'`OPERATION` (une par tick), chaque
  opération portant le contenu du tick (cuts) et la visibilité ;
  noms et formes d'opérations comme dans
  `jidar/participant/operation.py` (`ADD_LOCUTION` / `EXTEND_LOCUTION`,
  `ADD_SILENCE` / `EXTEND_SILENCE`).
- Le présent avance avant l'envoi de chaque opération : au moment de
  l'envoi, il est déjà à la fin du tick diffusé ; à la création d'un
  événement, le présent est placé au début de cet événement ((0, 0) pour
  le silence d'ouverture, (1, 0) pour la locution d'Alice).
- L'attente de rythme est placée après l'envoi de l'opération de chaque
  tick (y compris le dernier) et est calculée sur le tick qui vient
  d'être diffusé ; elle est distincte de l'attente indéfinie qui peut
  suivre (l'attente du `STOP_SPEAKING`) : ce sont deux attentes
  différentes.
- L'anticipation est une tâche parallèle de la partie spéculative : elle
  est déclenchée par la policy d'anticipation (réinterrogée à chaque
  modification du transcript ou avancement du présent) et se termine par
  cette même policy (vérifiée dans la tâche d'anticipation).
- Le critère de la policy d'anticipation est hors sujet : la policy est
  une abstraction/paramètre du moteur, pas quelque chose que le cas
  définit.
- La région spéculative est coupée à la décision de donner la parole
  (ligne 2) et non à la réception de la `LOCUTION` (ligne 3) — la
  `LOCUTION` est alors ajoutée juste après le présent.
- Si le présent atteint la fin de l'événement silence alors que la
  policy d'anticipation ne demande plus d'`extend_silence`, le moteur
  attend indéfiniment — comportement de robustesse, pas un comportement
  attendu de la policy : ça ne devrait pas arriver.

## Cas 3 — `STOP_SPEAKING` reçu avant la fin de la diffusion

**Dispositif**

- Un seul participant dans la conversation : Alice, MJ, participant
  réactif.
- Transcript : vide. Marqueur présent à (-1, 0).

Le cas est identique au cas 2, sauf que le moteur reçoit `STOP_SPEAKING`
avant la fin de la diffusion de la locution.

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse le silence d'ouverture, tick par tick (nombre strictement positif de ticks) : `ADD_SILENCE` puis `EXTEND_SILENCE` (visibility=tous), le présent avançant avant l'envoi de chaque opération, attente de rythme entre chaque tick ; le marqueur présent ne précède jamais le marqueur d'anticipation | Anticipe : `extend_silence` (de durée X chacune) tant que la policy le demande ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé (silence d'ouverture, puis chaque extension) |
| 2 | Reçoit `TAKE_FLOOR` d'Alice, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (0, k), k ≥ 1) | Dès la décision de donner la parole à Alice, coupe sa région au présent (le silence d'ouverture est tronqué à la frontière du présent, extensions anticipées comprises) et replace le marqueur d'anticipation au présent ; l'anticipation est en pause (anticiper nécessite le contenu de la locution, qui est ce qui bloque) |
| 3 | Reçoit `LOCUTION` « Bonjour. » d'Alice ; place le présent à (1, 0) ; diffuse la locution, tick par tick : `ADD_LOCUTION` (speaker=alice, text/cuts=`B\|`, visibility=tous) → (1, 1), `EXTEND_LOCUTION` (text/cuts=`onj\|`) → (1, 2) ; reçoit `STOP_SPEAKING` d'Alice **avant la fin de la diffusion** — la diffusion n'est pas interrompue | Ajoute l'événement locution 1 (3 ticks) juste après le présent ; le marqueur d'anticipation avance à la fin de la locution ; à la réception du `STOP_SPEAKING` : crée l'événement silence 2 dès réception, en avant du présent (juste après la locution, pas encore entièrement diffusée) ; anticipe — le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé, au-delà du présent |
| 4 | Complète la diffusion de la locution : `EXTEND_LOCUTION` (text/cuts=`our.\|`) → (1, 3) ; place le présent à (2, 0) ; le silence se diffuse immédiatement (pas d'attente du `STOP_SPEAKING`, déjà reçu) | L'anticipation continue en parallèle (le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé) |

**Points confirmés**

- Un `STOP_SPEAKING` reçu pendant la diffusion d'une locution n'interrompt
  pas la diffusion : la locution est diffusée en entier (les ticks non
  diffusés le sont comme les autres, avec leurs attentes de rythme).
- La diffusion de la locution terminée, le silence commence
  immédiatement : après l'attente de rythme du dernier tick de la
  locution, le moteur diffuse le silence sans passer par l'état d'attente
  indéfinie — cet état n'existe que tant que le `STOP_SPEAKING` n'a pas
  été reçu.
- L'événement silence 2 est créé à la réception du `STOP_SPEAKING`, en
  avant du présent (juste après la locution, pas encore entièrement
  diffusée), et le marqueur d'anticipation au-delà : le silence est
  généré quand le marqueur d'anticipation est à la fin du transcript
  (ici, dès l'ajout de la locution) et que la génération est autorisée
  (ici, le `STOP_SPEAKING`) — même mécanisme que le cas 6 (le silence 4
  est créé quand le marqueur d'anticipation atteint la fin du
  transcript, en avant du présent).

## Cas 4 — Relais entre deux participants réactifs

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Benjamin
  (joueur, réactif).
- Transcript : vide. Marqueur présent à (-1, 0).

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).
Lignes 1–4 : déroulement identique au cas 2 (ouverture, « Bonjour. »
d'Alice, `STOP_SPEAKING`) ; ligne 5 et suivantes : Benjamin prend la
parole pendant la diffusion du silence 2.

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse le silence d'ouverture, tick par tick (nombre strictement positif de ticks) : `ADD_SILENCE` puis `EXTEND_SILENCE` (visibility=tous), le présent avançant avant l'envoi de chaque opération, attente de rythme entre chaque tick ; le marqueur présent ne précède jamais le marqueur d'anticipation | Anticipe : `extend_silence` (de durée X chacune) tant que la policy le demande ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé (silence d'ouverture, puis chaque extension) |
| 2 | Reçoit `TAKE_FLOOR` d'Alice, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (0, k), k ≥ 1) | Dès la décision de donner la parole à Alice, coupe sa région au présent (le silence d'ouverture est tronqué à la frontière du présent, extensions anticipées comprises) et replace le marqueur d'anticipation au présent ; l'anticipation est en pause (anticiper nécessite le contenu de la locution, qui est ce qui bloque) |
| 3 | Reçoit `LOCUTION` « Bonjour. » d'Alice ; place le présent à (1, 0) ; diffuse la locution, tick par tick : `ADD_LOCUTION` (speaker=alice, text/cuts=`B\|`, visibility=tous) → (1, 1), `EXTEND_LOCUTION` (text/cuts=`onj\|`) → (1, 2), `EXTEND_LOCUTION` (text/cuts=`our.\|`) → (1, 3) ; le marqueur présent ne précède jamais le marqueur d'anticipation ; attend indéfiniment (il ne crée pas de silence de lui-même) | Ajoute l'événement locution 1 (3 ticks) juste après le présent ; le marqueur d'anticipation avance à la fin de la locution (contenu connu à la réception de la `LOCUTION`, personne à demander) |
| 4 | Reçoit `STOP_SPEAKING` d'Alice ; place le présent à (2, 0) ; le silence se diffuse (tick par tick, attentes de rythme entre chaque tick) | Crée l'événement silence 2 (X ticks) juste après le présent ; anticipe : `extend_silence` (de durée X chacune) tant que la policy le demande ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé |
| 5 | Poursuit la diffusion du silence 2, tick par tick (présent (2, 1) → (2, k), k ≥ 1) ; reçoit `TAKE_FLOOR` de Benjamin, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (2, k), k ≥ 1) | Dès la décision de donner la parole à Benjamin, coupe sa région au présent (le silence 2 est tronqué au marqueur (2, k), extensions anticipées comprises) et replace le marqueur d'anticipation à (2, k) ; l'anticipation est en pause (anticiper nécessite le contenu de la locution de Benjamin, qui est ce qui bloque) |
| 6 | Reçoit `LOCUTION` « Bonjour ! » de Benjamin (4 ticks : `B`, `onj`, `our`, ` !`) ; place le présent à (3, 0) ; diffuse la locution, tick par tick (visibility=tous) : `ADD_LOCUTION` (speaker=benjamin, text/cuts=`B\|`) → (3, 1), `EXTEND_LOCUTION` (text/cuts=`onj\|`) → (3, 2), `EXTEND_LOCUTION` (text/cuts=`our\|`) → (3, 3), `EXTEND_LOCUTION` (text/cuts=` !\|`) → (3, 4) ; le marqueur présent ne précède jamais le marqueur d'anticipation ; attend indéfiniment | Ajoute l'événement locution 3 (4 ticks) juste après le présent ; le marqueur d'anticipation avance à la fin de la locution (contenu connu à la réception de la `LOCUTION`, personne à demander) |
| 7 | Reçoit `STOP_SPEAKING` de Benjamin ; place le présent à (4, 0) ; le silence se diffuse (tick par tick, attentes de rythme entre chaque tick) | Crée l'événement silence 4 (X ticks) juste après le présent ; anticipe : `extend_silence` (de durée X chacune) tant que la policy le demande ; le marqueur d'anticipation avance par à-coups à la fin de chaque bloc anticipé |

**Points confirmés**

- « Le moteur attend » signifie que le moteur ne diffuse rien : le présent
  ne s'avance pas pendant une attente (pas d'`OPERATION` envoyée) ; en
  particulier, il n'y a pas de diffusion entre un `HAS_FLOOR` et la
  `LOCUTION` du locuteur.
- Le `HAS_FLOOR` est une concession de demande : le moteur l'envoie à un
  participant après que celui-ci a envoyé `TAKE_FLOOR` et que le moteur a
  décidé de lui donner la parole — y compris à l'ouverture (le MJ demande
  la parole comme les autres).
- Le `TAKE_FLOOR` vient dans tous les cas couper la parole : s'il est reçu
  avant la diffusion du 1er tick du silence qui suit la locution en
  cours, aucun silence n'est créé entre les deux locutions — la nouvelle
  locution suit directement l'antérieure ; s'il est reçu à partir du 1er
  tick diffusé, le silence est tronqué au présent — il ne peut donc pas
  y avoir de silence de durée nulle (le silence tronqué garde au moins
  les ticks déjà diffusés).
- Si le moteur reçoit le `STOP_SPEAKING` d'Alice en même temps que le
  `TAKE_FLOOR` de Benjamin, ou après la décision de donner la parole à
  Benjamin (dans les deux cas avant la diffusion du 1er tick du silence
  que le `STOP_SPEAKING` devrait créer) : le `TAKE_FLOOR` coupe la parole
  dans tous les cas — la parole est donnée à Benjamin, aucun silence
  n'est créé entre les deux locutions, le `STOP_SPEAKING` est ignoré
  (la locution de Benjamin est l'événement 2, et non 3).
- La région spéculative est coupée à la décision de donner la parole
  (ligne 5) et non à la réception de la `LOCUTION` (ligne 6) — la
  `LOCUTION` est alors ajoutée juste après le présent.
- Indices des événements après coupure : l'événement tronqué garde son
  indice, le nouvel événement prend l'indice suivant — ici : silence
  d'ouverture (0), locution d'Alice (1), silence (2), locution de
  Benjamin (3), nouveau silence (4).

## Cas 5 — Un participant spéculatif passif

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Zorro
  (spéculatif, LLM).
- Zorro n'agit pas : il répond « ne souhaite pas agir » aux demandes.
- Transcript : vide. Marqueur présent à (-1, 0).

Le cas définit l'échange moteur ↔ participant spéculatif pendant un
déroulement normal, d'après le protocole d'échange (conception 3,
exemple en 3.7) : Zorro porte une
réplique du transcript ; le moteur y envoie des opérations et demande à
Zorro s'il souhaite agir sur chaque bloc de ticks ajouté, sur des lots de
M ticks, un lot après l'autre. La demande précède la diffusion aux
humains : Zorro voit le texte entier d'un événement dès qu'il est ajouté,
avant que les humains n'aient fini de l'entendre.

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).
Les lignes 1–5 sont identiques aux lignes A1–A5 du cas 6.

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | — | Fournit le silence d'ouverture à Zorro (opération `ADD_SILENCE`, X ticks) ; demande s'il souhaite agir, sur des lots de M ticks, un lot après l'autre |
| 2 | Diffuse le silence d'ouverture, tick par tick (nombre strictement positif de ticks) ; le marqueur présent ne précède jamais le marqueur d'anticipation | En parallèle : Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance à la fin de chaque lot ; l'anticipation se poursuit (extensions portées à la réplique + demandes sur les lots de M ticks ajoutés) |
| 3 | Reçoit `TAKE_FLOOR` d'Alice, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (0, k), k ≥ 1) | Dès la décision de donner la parole à Alice, coupe sa région au présent (le silence d'ouverture est tronqué à la frontière du présent ; `TRUNCATE` sur la réplique) et replace le marqueur d'anticipation au présent ; l'anticipation est en pause (anticiper nécessite le contenu de la locution, qui est ce qui bloque) ; les demandes de lot déjà posées sont annulées si possible, leurs retours dans tous les cas ignorés (ils portent sur une anticipation qui n'est plus) |
| 4 | Reçoit `LOCUTION` « Bonjour. » d'Alice ; place le présent à (1, 0) ; diffuse la locution tick par tick (présent jusqu'à (1, 3)) ; le marqueur présent ne précède jamais le marqueur d'anticipation | Ajoute l'événement locution 1 ; le fournit à Zorro + demande sur les lots de M ticks de la locution (3 ticks) ; Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance à la fin de chaque lot |
| 5 | Reçoit `STOP_SPEAKING` d'Alice ; place le présent à (2, 0) ; le silence se diffuse | Crée l'événement silence 2 (X ticks) ; le fournit à Zorro (`ADD_SILENCE`) + demande sur les lots de M ticks du silence, puis anticipe |

**Points confirmés**

- Le moteur demande à Zorro s'il souhaite agir sur **chaque bloc ajouté**
  à sa réplique, sur des lots de M ticks, un lot après l'autre :
  événements initiaux, contenu humain ajouté et blocs ajoutés par
  l'anticipation (`EXTEND_SILENCE`) — la demande précède la diffusion aux
  humains.
- La réponse « ne souhaite pas agir » n'a aucun effet sur la diffusion ;
  son effet est l'avancement du marqueur d'anticipation, à la fin de
  chaque lot réglé ; l'anticipation reste pilotée par la policy (hors
  sujet du cas).
- Le LLM ne connaît pas la position du marqueur présent : aucun marqueur
  explicite n'est envoyé à Zorro.
- Le LLM ne reçoit pas de `HAS_FLOOR` ; il reçoit toutes les annotations
  du transcript (comme le reste du transcript, par opérations sur sa
  réplique).

## Cas 6 — Un LLM prend la parole pendant un silence

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Zorro
  (spéculatif, LLM).
- Transcript : vide. Marqueur présent à (-1, 0).

Le déroulement est identique au cas 5 jusqu'au tour d'Alice (ouverture,
« Bonjour. », `STOP_SPEAKING`) ; la différence : Zorro répond à la
demande sur le silence suivant par une demande de parole. Zorro n'envoie
pas de message `TAKE_FLOOR` : son action est une **réponse à la
demande**, ancrée sur une frontière du lot demandé (à la différence de la
voie humaine, cas 4).

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).
Lignes A : l'ouverture et le tour d'Alice (déroulement identique au cas 5)
; lignes B : Zorro prend la parole.

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| A1 | — | Fournit le silence d'ouverture à Zorro (opération `ADD_SILENCE`, X ticks) ; demande s'il souhaite agir, sur des lots de M ticks, un lot après l'autre |
| A2 | Diffuse le silence d'ouverture, tick par tick (nombre strictement positif de ticks) ; le marqueur présent ne précède jamais le marqueur d'anticipation | En parallèle : Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance à la fin de chaque lot ; l'anticipation se poursuit (extensions portées à la réplique + demandes sur les lots de M ticks ajoutés) |
| A3 | Reçoit `TAKE_FLOOR` d'Alice, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (0, k), k ≥ 1) | Dès la décision de donner la parole à Alice, coupe sa région au présent (le silence d'ouverture est tronqué à la frontière du présent ; `TRUNCATE` sur la réplique) et replace le marqueur d'anticipation au présent ; l'anticipation est en pause (anticiper nécessite le contenu de la locution, qui est ce qui bloque) ; les demandes de lot déjà posées sont annulées si possible, leurs retours dans tous les cas ignorés (ils portent sur une anticipation qui n'est plus) |
| A4 | Reçoit `LOCUTION` « Bonjour. » d'Alice ; place le présent à (1, 0) ; diffuse la locution tick par tick (présent jusqu'à (1, 3)) ; le marqueur présent ne précède jamais le marqueur d'anticipation | Ajoute l'événement locution 1 ; le fournit à Zorro + demande sur les lots de M ticks de la locution (3 ticks) ; Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance à la fin de chaque lot |
| A5 | Reçoit `STOP_SPEAKING` d'Alice ; place le présent à (2, 0) ; le silence se diffuse | Crée l'événement silence 2 (X ticks) ; le fournit à Zorro (`ADD_SILENCE`) + demande sur les lots de M ticks du silence, puis anticipe |
| B1 | Poursuit la diffusion du silence, tick par tick (présent (2, 1) → (2, 6)) | Reçoit la réponse de Zorro à la demande sur le lot couvrant la frontière 6 (A5) : il souhaite prendre la parole à la frontière 6 du silence (à l'issue du tick 5, 6 < X) ; tronque le silence à la frontière 6 (le point d'action) — les ticks 6 à X − 1 (parties anticipées comprises) sont supprimés (`TRUNCATE` sur la réplique) ; le marqueur d'anticipation est replacé à (2, 6) ; demande de manière asynchrone à Zorro ce qu'il veut dire |
| B2 | Si le marqueur présent atteint (2, 6) : attend | Attend la réponse de Zorro |
| B3 | — | Reçoit la locution de Zorro, avec le texte « Je m'appelle Zorro, je suis un LLM. » (14 ticks) et le signal de fin de parole (son texte est complet) ; ajoute l'événement locution 3 (speaker=zorro) juste après le présent ; fournit la locution à Zorro (`ADD_LOCUTION`, speaker=zorro) + demande sur les lots de M ticks de la locution (14 ticks) — l'auteur est demandé sur son propre bloc |
| B4 | Dès que le marqueur d'anticipation avance (réponse de Zorro sur le premier lot), diffuse la locution, tick par tick (visibility=tous) : le présent avance de (3, 1) à (3, 14) ; le marqueur présent ne précède jamais le marqueur d'anticipation | En parallèle : Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance par à-coups, à la fin de chaque lot, jusqu'à (3, 14) ; quand le marqueur d'anticipation atteint la fin du transcript (fin de la locution 3), la fin de parole ayant été signalée (B3, texte complet) : crée l'événement silence 4 (X ticks) en avant du présent ; le fournit à Zorro + demande sur les lots de M ticks du silence ; l'anticipation continue (extensions + demandes sur les lots de M ticks ajoutés), le marqueur d'anticipation avance par à-coups au-delà de (4, X) |
| B5 | Place le présent à (4, 0) ; le silence se diffuse, tick par tick | L'anticipation continue en parallèle (B4) |

**Points confirmés**

- Les demandes sont **asynchrones** : la réponse peut arriver pendant la
  diffusion du bloc visé. Au point d'action (ici (2, 6)), le marqueur
  d'anticipation a été replacé au point d'action par la troncature : la
  partie réactive ne peut pas le dépasser — si le tick suivant n'est pas
  encore résolu (Zorro met du temps à répondre), elle attend, sinon elle
  diffuse la locution de Zorro.
- Le texte de la locution du LLM peut être **complet ou incomplet** au
  moment de l'action : choix du participant spéculatif. La fin de parole
  est signalée par le LLM : c'est lui qui signifie au moteur s'il a
  autre chose à dire. Ici le texte est complet : quand le marqueur
  d'anticipation atteint la fin de la locution (fin du transcript), la
  partie spéculative crée un nouveau silence en avant du présent (pas de
  `STOP_SPEAKING` du LLM).
- Une intervention **humaine** **invalide la suite anticipée** au-delà
  de sa frontière. Une prise de parole humaine coupe au présent : la
  prise de parole de Zorro est jetée, on recalcule tout. Une main levée
  est inscrite à la première frontière permise (spec II.1) et remet en
  cause ce qui la suit ; si c'est la frontière même où Zorro prend la
  parole, la prise de parole tient — les actions d'une même frontière
  sont indépendantes (spec I.3) — et sa locution est régénérée, la main
  levée désormais dans son contexte (spec III.1).
- **L'auteur est demandé sur son propre bloc** (comme tous les autres) :
  il pourrait lever la main ou créer un silence sur sa propre locution ;
  son action invalide également la suite anticipée.

## Cas 7 — Un LLM prend la parole en pleine locution

**Dispositif**

- Deux participants dans la conversation : Alice (MJ, réactif), Zorro
  (spéculatif, LLM).
- Transcript : vide. Marqueur présent à (-1, 0).

Le déroulement est identique au cas 6 jusqu'à la ligne A3 ; la différence
commence à la ligne A4 : sur la demande portant sur le lot de la locution
d'Alice, Zorro ne répond pas « ne souhaite pas agir » mais une demande de
parole ancrée sur la frontière 2 (2 < 3) de la locution. Zorro n'envoie pas de
message `TAKE_FLOOR` : son action est une **réponse à la demande**,
ancrée sur une frontière du lot demandé (à la différence de la voie humaine,
cas 4). La locution est coupée au point d'action, avant sa fin : le
contenu tronqué est entièrement du contenu humain — il n'y a pas de
partie anticipée dans la locution, seul le tick non diffusé est
supprimé. Le `STOP_SPEAKING` d'Alice n'a pas lieu (la fin de la locution
n'est jamais atteinte).

**Comportement du moteur**

L'initialisation crée le silence d'ouverture (événement 0, X ticks) et
place les marqueurs présent et d'anticipation à (0, 0). Les lignes
ordonnent ensuite les évènements ; les deux colonnes montrent le travail
en parallèle (case « — » : la partie ne fait rien à cette ligne).
Lignes A : l'ouverture et la locution d'Alice (A1–A3 identiques au cas 6)
; lignes B : Zorro prend la parole.

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| A1 | — | Fournit le silence d'ouverture à Zorro (opération `ADD_SILENCE`, X ticks) ; demande s'il souhaite agir, sur des lots de M ticks, un lot après l'autre |
| A2 | Diffuse le silence d'ouverture, tick par tick (nombre strictement positif de ticks) ; le marqueur présent ne précède jamais le marqueur d'anticipation | En parallèle : Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance à la fin de chaque lot ; l'anticipation se poursuit (extensions portées à la réplique + demandes sur les lots de M ticks ajoutés) |
| A3 | Reçoit `TAKE_FLOOR` d'Alice, décide de lui donner la parole et lui envoie `HAS_FLOOR` ; attend (le présent reste à (0, k), k ≥ 1) | Dès la décision de donner la parole à Alice, coupe sa région au présent (le silence d'ouverture est tronqué à la frontière du présent ; `TRUNCATE` sur la réplique) et replace le marqueur d'anticipation au présent ; l'anticipation est en pause (anticiper nécessite le contenu de la locution, qui est ce qui bloque) ; les demandes de lot déjà posées sont annulées si possible, leurs retours dans tous les cas ignorés (ils portent sur une anticipation qui n'est plus) |
| A4 | Reçoit `LOCUTION` « Bonjour. » d'Alice ; place le présent à (1, 0) ; le présent ne peut pas avancer (le marqueur d'anticipation est à (1, 0)) : la diffusion attend la réponse de Zorro | Ajoute l'événement locution 1 (3 ticks) juste après le présent ; le fournit à Zorro (`ADD_LOCUTION`, speaker=alice) + demande sur les lots de M ticks de la locution (3 ticks, un seul lot) ; le marqueur d'anticipation reste à (1, 0) jusqu'à la réponse de Zorro |
| B1 | — | Reçoit la réponse de Zorro : il souhaite prendre la parole à la frontière 2 (2 < 3) de la locution d'Alice (à l'issue du tick 1, `onj`) ; tronque la locution à la frontière 2 (le point d'action) — le tick 2 (`our.`) est supprimé (`TRUNCATE` sur la réplique de Zorro) ; le marqueur d'anticipation est replacé à (1, 2) ; demande de manière asynchrone à Zorro ce qu'il veut dire |
| B2 | Le marqueur d'anticipation est à (1, 2) (B1) : diffuse la locution tronquée, tick par tick (visibility=tous) : `ADD_LOCUTION` (speaker=alice, text/cuts=`B\|`) → (1, 1), `EXTEND_LOCUTION` (text/cuts=`onj\|`) → (1, 2) ; le marqueur présent atteint (1, 2) (fin de la locution tronquée) : attend | Attend la réponse de Zorro |
| B3 | — | Reçoit la locution de Zorro, avec le texte « Je m'appelle Zorro, je suis un LLM. » (14 ticks) et le signal de fin de parole (son texte est complet) ; ajoute l'événement locution 2 (speaker=zorro) juste après le présent ; fournit la locution à Zorro (`ADD_LOCUTION`, speaker=zorro) + demande sur les lots de M ticks de la locution (14 ticks) — l'auteur est demandé sur son propre bloc |
| B4 | Dès que le marqueur d'anticipation avance (réponse de Zorro sur le premier lot), diffuse la locution, tick par tick (visibility=tous) : le présent avance de (2, 1) à (2, 14) ; le marqueur présent ne précède jamais le marqueur d'anticipation | En parallèle : Zorro répond « ne souhaite pas agir » sur chaque lot, et le marqueur d'anticipation avance par à-coups, à la fin de chaque lot, jusqu'à (2, 14) ; quand le marqueur d'anticipation atteint la fin du transcript (fin de la locution 2), la fin de parole ayant été signalée (B3, texte complet) : crée l'événement silence 3 (X ticks) en avant du présent ; le fournit à Zorro + demande sur les lots de M ticks du silence ; l'anticipation continue (extensions + demandes sur les lots de M ticks ajoutés), le marqueur d'anticipation avance par à-coups au-delà de (3, X) |
| B5 | Place le présent à (3, 0) ; le silence se diffuse, tick par tick | L'anticipation continue en parallèle (B4) |

**Points confirmés**

- Le point d'action est en avant du présent au moment où l'action est
  traitée : ici le présent est à (1, 0) — la diffusion n'a pas pu
  commencer, le marqueur d'anticipation étant à (1, 0) — et la locution
  tronquée est diffusée seulement après la troncature (B2). Ce n'est pas
  une propriété spéciale du cas : le présent ne précède pas le marqueur
  d'anticipation, et le marqueur n'a pas avancé au-delà d'un lot en
  attente — le lot contenant le point d'action est précisément celui dont
  la réponse porte l'action.
- Le tick non diffusé (tick 2, `our.`) n'est jamais diffusé aux humains :
  la voie humaine est append-only — pas de `TRUNCATE` sur la voie
  humaine ; la `TRUNCATE` n'est émise que sur la réplique de Zorro. La
  vue humaine de la locution s'arrête à la frontière 2 (après `onj`).
- La prise de parole n'implique aucune annotation. Pas de message
  explicite « perte de la parole » envoyé à l'orateur : il l'apprend par
  la locution qui suit (`ADD_LOCUTION`, speaker=zorro) — rendre la perte
  de parole visible (y compris si l'orateur continue de taper) est un
  point de l'IHM.
- Le moteur n'attend pas le `STOP_SPEAKING` d'Alice : la fin de la
  locution n'est jamais atteinte (la locution est tronquée à la frontière 2). Si
  le `STOP_SPEAKING` d'Alice arrive quand même, il est ignoré comme au
  cas 4 (la parole est déjà prise par Zorro ; aucun silence n'est créé
  entre les deux locutions).
- L'action du LLM est une **réponse à la demande** ancrée sur une frontière
  du lot (et non un `TAKE_FLOOR`) : elle est traitée directement, sans
  étape de décision (pas de `HAS_FLOOR` à Zorro, comme au cas 6).
- Indices des événements après coupure : l'événement tronqué garde son
  indice, le nouvel événement prend l'indice suivant — ici : silence
  d'ouverture (0), locution tronquée d'Alice (1), locution de Zorro (2),
  silence (3).
