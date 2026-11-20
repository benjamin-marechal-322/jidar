# Le moteur — cas de comportement

Document de travail : les comportements attendus du moteur, cas par cas —
le contrat comportemental du paquet `jidar.engine`. Il s'appuie sur
`doc/specification.md` et sur la conception du moteur
(`doc/conception.md`, section 4) ; chaque cas est un test
(`tests/test_jidar/test_engine/test_cases.py`).

**Deux modèles.** Les cas 1 à 7 décrivent le code actuel : pas de tick
d'ouverture, `HAS_FLOOR`, fin diffusée avec le dernier tick. Les cas 8 et
suivants décrivent le modèle de la spécification depuis le commit
`1b9e5a3` — tick d'ouverture de tout événement, fin diffusée dans le même
mouvement que l'ouverture du suivant, requêtes humaines numérotées et
traitées une à une, avec réponse — ; ils deviendront des tests avec le
chantier qui aligne le code, et les cas 1 à 7 seront alors réécrits
(conception, section 6).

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
chacune avec son marqueur ; la conception (sections 4.1 à 4.3) fait
référence :

- la **partie réactive** tient le **présent** : elle diffuse le
  transcript tick par tick en temps réel, attend les messages humains
  (`LOCUTION`, `STOP_SPEAKING`) et gère les prises de parole
  (`TAKE_FLOOR` / `HAS_FLOOR`) ;
- la **partie spéculative** tient le marqueur d'**anticipation** : tout ce
  qui le précède est entièrement anticipé — elle prolonge le silence, pose
  les lots de M ticks aux participants spéculatifs, un lot après l'autre,
  et matérialise leurs actions.

**Règle** : le marqueur d'anticipation est la dernière frontière réglée
— les actions des LLM y sont connues. Dans les cas 1 à 7 (code actuel),
le présent n'est jamais en avance sur lui. Dans les cas 8 et suivants, un
tick est diffusé dès que la frontière qui le précède est réglée : le
présent peut avoir un tick d'avance, et s'arrêter sur la première
frontière non réglée, jamais la franchir. L'initialisation crée le
silence d'ouverture (X ticks) et place les deux marqueurs à (0, 0).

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
  `jidar/protocol/operation.py` (`ADD_LOCUTION` / `EXTEND_LOCUTION`,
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
- Chaque événement terminé porte sa fin (spec I.2) : le silence
  d'ouverture, coupé par la prise de parole d'Alice (`take_floor`,
  alice) ; la locution, achevée (`stop_speaking`, alice). La voie humaine
  la reçoit (`END_EVENT`) avec le dernier tick de l'événement, ou aussitôt
  s'il est déjà diffusé — ici, juste après le troisième tick du silence,
  et juste après `our.`.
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
  que le `STOP_SPEAKING` devrait créer) : la parole est donnée à Benjamin
  dans tous les cas, et aucun silence n'est créé entre les deux locutions
  (la locution de Benjamin est l'événement 2, et non 3). Traité avant la
  décision, le `STOP_SPEAKING` achève la locution d'Alice (fin
  `stop_speaking`, alice) : la prise de parole ne coupe rien. Reçu après,
  il est ignoré : la locution d'Alice, que Benjamin a coupée, porte la fin
  `take_floor`, benjamin.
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
  `STOP_SPEAKING` du LLM : son segment final en tient lieu, et la locution
  reçoit la fin `stop_speaking`).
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
- La prise de parole n'implique aucune annotation : la locution coupée
  porte sa fin (`END_EVENT`, cause `TAKE_FLOOR`, auteur zorro), reçue par
  les humains avec son dernier tick. Pas de message explicite « perte de
  la parole » envoyé à l'orateur — rendre la perte de parole visible (y
  compris si l'orateur continue de taper) est un point de l'IHM.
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

## Cas 8 — Ouverture d'une locution ; fin et ouverture dans le même mouvement

*Modèle à venir (voir l'en-tête).* Dans les cas 8 et suivants, tout
événement commence par un tick d'ouverture, sans durée : une locution de
n ticks de texte compte n + 1 ticks, et la frontière b du texte est la
frontière b + 1 de la locution ; un silence est créé avec X ticks, son
ouverture comprise. Les requêtes humaines sont mises en file et traitées
à la frontière du présent une fois celle-ci résolue — attente de rythme
finie, réponses LLM connues ; une coupure humaine clôt la frontière, et
les requêtes suivantes attendent la frontière suivante. Elles reçoivent
une réponse (`REPLY`) : recevable ou irrecevable à leur traitement, puis
achevée (spec II.5).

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
| 4 | Reçoit `STOP_SPEAKING` d'Alice après la diffusion de son dernier tick ; le traite à la fin de l'attente : `REPLY` recevable ; diffuse dans le même mouvement la fin de la locution (`END_EVENT` : stop_speaking, alice) et l'ouverture du silence 2 (`ADD_SILENCE(0)`) → (2, 1) ; `REPLY` achevée | Fixe la fin de la locution 1 ; crée le silence 2 (X ticks, ouverture comprise) |
| 5 | Reçoit `TAKE_FLOOR` de Benjamin après la diffusion de l'ouverture du silence 2, avant son premier tick ; le traite au présent (2, 1) : `REPLY` recevable ; diffuse la fin du silence 2 (take_floor, benjamin) et l'ouverture de la locution 3 (speaker=benjamin) → (3, 1) ; `REPLY` achevée | Tronque le silence 2 à (2, 1) : un silence de 0 s, réduit à son ouverture ; ouvre la locution 3 de Benjamin |

**Points confirmés**

- Pas de `HAS_FLOOR` : un humain voit qu'il a la parole à l'ouverture de
  sa locution dans sa copie, et n'envoie son texte qu'ensuite ; il la perd
  quand sa copie reçoit la fin de sa locution.
- La fin d'un événement n'est jamais diffusée seule : elle part avec le
  tick d'ouverture du suivant, une fois réglée la frontière qui les
  sépare, et aucune requête n'est traitée entre les deux. Le présent passe
  de (i, durée) à (i + 1, 1) ; il n'est jamais nommé (i + 1, 0).
- Une locution terminée par son locuteur est toujours suivie d'un
  silence, éventuellement de 0 s (ligne 5) ; le rendu ne l'affiche pas :
  `[MJ Alice parle] Bonjour.` puis `[Benjamin parle] …`.
- Si le `TAKE_FLOOR` de Benjamin est traité à la frontière (1, 4), avant
  que la fin d'Alice soit diffusée — reçu pendant le dernier tick d'Alice,
  avant ou après son `STOP_SPEAKING` —, Benjamin coupe la locution à sa
  fin, qui devient « take_floor, benjamin » (spec I.2, I.6), et le
  silence 2 anticipé est jeté ; le `STOP_SPEAKING` est achevé sans effet,
  ou irrecevable s'il est traité après.
- Si Alice reprend la parole (`TAKE_FLOOR`) avant que sa fin soit
  diffusée, sa fin est annulée : sa locution continue (spec II.1) ; le
  `STOP_SPEAKING` est achevé sans effet.
- Deux `TAKE_FLOOR` reçus pendant le même tick sont traités l'un après
  l'autre : le premier clôt la frontière et ouvre sa locution ; le second
  est traité à la frontière suivante, la frontière 1 de cette locution,
  et la coupe — `[MJ Alice parle] [Benjamin coupe la parole]` (spec
  II.5).
- Un `STOP_SPEAKING` sans texte termine une locution sans texte, suivie
  d'un silence : la vue montre `[MJ Alice parle] [MJ Alice s'interrompt]`.

## Cas 9 — Un geste humain jette une coupure LLM anticipée

*Modèle à venir.* Le défaut E3a-1 de la review, corrigé par le modèle.

**Dispositif**

- Alice (MJ) et Benjamin, réactifs ; Zorro, spéculatif.
- Alice a la parole et transmet d'un coup « Bonjour, comment allez-vous
  aujourd'hui mes amis ? » : 17 ticks de texte, locution de 18 ticks ;
  frontières entre mots de la locution : 1, 4, 7, 10, 14, 16, 18.
- Zorro prend la parole à la frontière 7 (après « comment »).

**Comportement du moteur**

| Ligne | Partie réactive (marqueur présent) | Partie spéculative (marqueur d'anticipation) |
|---|---|---|
| 1 | Diffuse la locution 1, tick par tick, jusqu'à (1, 3) | Pose le lot ]0, 5] à Zorro (rien), puis ]5, 10] : Zorro prend la parole à 7. Le moteur **garde** le texte d'Alice au-delà de 7 ; tronque la locution à 7 (`TRUNCATE` à Zorro), lui donne sa fin (take_floor, zorro), ouvre la locution 2 de Zorro et demande `generate()` ; le marqueur d'anticipation passe à (1, 7) — le lot est réglé jusqu'à l'action —, puis à (2, 1) quand Zorro a répondu sur le lot ]0, 1], le tick d'ouverture de sa propre locution |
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

*Modèle à venir.*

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

*Modèle à venir.*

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

*Modèle à venir.*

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
- Si les réponses des LLM sur l'ouverture de la locution de Zorro sont
  encore attendues à la ligne 3, la diffusion attend ces réponses (cas
  10).
