# Conception — Système de jeu de rôle assisté par LLM

**Statut :** document vivant ; il décrit la conception courante, son
historique est dans git.

**Portée :** la référence technique du système — structures de données,
protocole entre le moteur et les participants, moteur. Le fonctionnement
(ce que les participants perçoivent et font) est décrit dans
`doc/specification.md`, que ce document cite par ses sections (« spec
I.4 ») ; les comportements du moteur, cas par cas, sont dans
`doc/moteur-cas.md`. Les docstrings du code renvoient aux sections de ce
document (« conception 2.4 ») et de la spécification.

Les écarts connus entre ce document et le code sont listés en section 6.

# 1. Vocabulaire et conventions

- **Tick** — portion atomique d'un événement, numérotée à partir de 0 :
  un événement de n ticks a les ticks 0 à n − 1 (spec I.3). Le tick 0 est
  le **tick d'ouverture**, sans contenu et sans durée ; les suivants sont
  les ticks de contenu — de texte pour une locution, de silence pour un
  silence ; un événement d'aparté n'a que son tick d'ouverture.
- **Frontière** — moment entre deux ticks successifs, numérotée de 0 à n :
  la frontière b est entre le tick b − 1 et le tick b.
- **Marqueur** (`Marker(event_index, boundary)`) — une frontière d'un
  événement du transcript : b ticks de l'événement sont avant lui. Le
  marqueur de départ est `Marker(-1, 0)`. L'ordre des marqueurs est
  lexicographique sur `(event_index, boundary)` ; la fin de l'événement i,
  `(i, durée)`, et le début de l'événement i + 1, `(i + 1, 0)`, désignent
  le même instant (le second est lexicographiquement après). Le présent
  n'est jamais nommé au début d'un événement : il passe de la fin de
  l'un, `(i, durée)`, à la frontière 1 du suivant, en diffusant son tick
  d'ouverture (2.7, 4.2).
- **Tick absolu** — position d'un instant sur la ligne de temps du
  transcript : `start_tick` de l'événement + frontière.
- **Lot** — intervalle de ticks `[a, b[` d'un événement ; une action sur ce
  lot se joue à une frontière de `]a, b]`.
- **Contenu canonique** — le texte normalisé d'une locution et les bornes
  de ses ticks (2.1, 2.2) : ce que le moteur calcule et ce que les copies
  du transcript reçoivent telles quelles.
- **Identifiants** en anglais, **docstrings et commentaires** en français.
  Le code est la référence de détail ; ce document en donne les principes
  et les invariants.

# 2. Transcript (`jidar.transcript`)

## 2.1 Données

`model/entities.py` porte les données pures.

- `Participant(id, name, role)` — `ParticipantRole.GAME_MASTER` ou
  `PLAYER` ; une partie compte exactement un MJ.
- `Event` — événement principal :
  - `type` (`EventType`) : `LOCUTION`, `SILENCE`, `ASIDE_START`,
    `ASIDE_END`, `ASIDE_ADD_PARTICIPANT`, `ASIDE_REMOVE_PARTICIPANT`, et
    `SKIP` — le slot d'un événement non porté par une copie (2.7) ;
  - `visibility` : les participants qui le perçoivent ;
  - `start_tick` : tick absolu de son début, posé à l'insertion ;
  - `duration_ticks` : sa durée en ticks, tick d'ouverture compris —
    locution : 1 + ses ticks de texte, silence : 1 + ses ticks de silence,
    événement d'aparté : 1, slot `SKIP` : 0 ; au moins 1 pour tout autre
    événement. La durée d'un silence en secondes compte ses seuls ticks de
    silence (`duration_ticks − 1`) : un silence réduit à son ouverture
    dure 0 s ;
  - `speaker`, `text`, `cuts` (locution) — `cuts` sont les **bornes des
    ticks** : la fin de chaque tick. La première, 0, est celle du tick
    d'ouverture, vide ; la dernière est la fin du texte (`cuts[0] == 0`,
    bornes strictement croissantes ensuite, `cuts[-1] == len(text)`,
    `duration_ticks == len(cuts)`) ; le tick k ≥ 1 s'étend de `cuts[k-1]`
    à `cuts[k]`. Une locution sans texte a `text == ""` et
    `cuts == (0,)` ;
  - `payload` : données propres au type — `participants` (`ASIDE_START`),
    `participant` (ajout, retrait), `hands_raised` (ajout et fin d'aparté,
    2.6) ;
  - `annotations` : map ordonnée *index du tick fermé → annotations* (2.5) ;
  - `end` (locution, silence) : sa **fin** (spec I.2), `EventEnd(cause,
    author)` — l'action qui l'a terminé (`EndCause` : `STOP_SPEAKING`,
    `START_SILENCE`, `TAKE_FLOOR`, `ASIDE_START`, `ASIDE_ADD`,
    `ASIDE_REMOVE`, `ASIDE_END`) et son auteur ; `None` tant que
    l'événement dure ;
  - `state` : l'état du jeu au début de l'événement (2.6).
- `Annotation(type, author, visibility, content, payload)` — sans
  position : c'est l'événement qui la range (spec I.2). `AnnotationType` :
  `HAND_RAISE`, `HAND_LOWER`, `ASIDE_REQUEST`, `ASIDE_REQUEST_CANCEL`,
  `DOCUMENT_GRANT`, `DOCUMENT_REVOKE`.
- `Document(id, content, metadata)` — stocké à part, référencé par les
  annotations d'octroi et de révocation (`payload["document_id"]`,
  `payload["participants"]`) ; le titre affiché est
  `metadata["title"]`, à défaut l'identifiant.
- `GameState` — état du jeu immuable (2.6) ; `INITIAL_STATE` est l'état
  vide.
- `Marker(event_index, boundary)` — voir 1.

## 2.2 Découpage en ticks

`cut_points.py` réalise la règle de la spec I.4 en une passe :

- le texte est découpé en **groupes** (suites maximales de caractères
  autres que U+0020) ;
- **points primaires** (`CutPoint(secondary=False)`, famille restreinte) :
  les espaces sécables précédées et suivies d'un caractère non espace
  (« espace » incluant les insécables, U+00A0 et l'espace fine U+202F) ;
  la position est celle de l'espace, qui ouvre le tick suivant ;
- **points secondaires** (famille complète seulement) : pour chaque son
  voyelle d'un groupe, la position juste après la dernière lettre qui le
  précède dans le groupe ; aucune si aucune lettre ne le précède ;
- les sons voyelles sont repérés **mot par mot** (`_words`) : un mot est
  une suite de lettres, et un trait d'union entre deux lettres ne le
  termine pas — un mot composé est analysé d'un bloc.

`cut_points()` ne renvoie que des coupures **internes**
(0 < position < longueur) ; la borne 0 du tick d'ouverture et la borne
finale sont ajoutées par le transcript du moteur, qui construit le contenu
canonique (2.3). `ticks(text, family)` découpe un
texte selon une famille.

`vowel_sounds.py` repère le début des sons voyelles d'un mot
(`word_vowel_sound_onsets`) par des règles en Python pur :

- unités reconnues au plus long : `eau`, `gue`/`gui`, nasales, digrammes à
  un seul son dont `oe` ; la ligature œ est une voyelle à elle seule ;
- une voyelle accentuée est toujours un son à part entière : elle ne
  commence pas d'unité et ne se fond pas dans celle qui la précède
  (`r|é|un|ion`, `m|a|ïs`, `p|o|ète`) — sauf le circonflexe et le ù de
  « où », qui ne séparent pas (`g|oût`, `m|aître`) ;
- le ï devant une voyelle prononcée vaut « ille » : il ne porte pas de son
  et reste avec ce qui précède (`aï|eul`, `p|aï|en`, `f|aï|ence`) ; devant
  une consonne ou un e final muet, c'est un son (`m|a|ïs`, `h|a|ïe`) ;
- une semi-voyelle et la voyelle qui la suit sont deux sons (`cr|é|anc|i|er`,
  `m|u|et`) : « ue » n'est un digramme que dans « cueil » (`c|ue|ill|ir`) ;
- u silencieux devant une consonne, après œ ou après un e déjà pris dans
  une unité (`c|œur`, `gu|eule`) ;
- e muet devant une voyelle et en fin de mot (`t|able`, `l|angue`), sauf
  dans les mots courts (`le`, `les`, …) et devant un z final (`parl|ez`) ;
- quelques mots échappent aux règles et sont donnés tels quels
  (`EXCEPTIONS`) : « aïe » et « thaïe », qui se disent comme « ail » malgré
  leur e final.

Le **corpus de mots de test**
(`test_vowel_sounds.py`) est le contrat d'extensibilité : chaque mot qui
coince en jeu y est ajouté avec son découpage attendu.

Invariants : la concaténation des ticks redonne le texte ; aucun tick de
texte n'est vide, n'est un espace seul ni ne finit par un espace (le tick
d'ouverture, lui, est vide par définition).

## 2.3 Normalisation et contenu canonique

`normalization.py` normalise le texte brut (spec I.4), dans cet ordre :
lettres accentuées recomposées (NFC : un seul caractère par lettre, le
découpage en ticks le suppose) ; apostrophes typographiques (U+2019,
U+02BC) → `'` ; symboles (`DEFAULT_SYMBOL_MAP`, plus long d'abord,
entourés d'espaces) ; nombres (`NUMBER_PATTERN`, passés au
`NumberConverter`) ; enfin espaces multiples réduites et bordures
retirées — l'insécable est préservé à l'intérieur.

**Aucune règle ne regarde le texte qui suit.** Une locution arrive par
morceaux (ci-dessous) : on ne connaît pas la suite, et le résultat ne
doit pas dépendre de l'endroit où la locution a été découpée. Les
abréviations ne sont donc pas développées (« M. » reste « M. ») : c'est
au participant d'écrire les mots tels qu'il les prononce.

- `NumberConverter.convert(number, context)` — interface du convertisseur
  de nombres ; le contexte est le texte normalisé qui précède le nombre,
  nombre compris (les nombres déjà convertis y figurent convertis). Le
  convertisseur de production sera un appel LLM sur la seule portée
  numérique et son contexte (phase 3) ; `FakeNumberConverter`
  (chiffre à chiffre) sert aux tests. Le module transcript ne fait lui-même
  aucun appel réseau ni LLM.
- `normalize(text)` normalise un texte entier ; `normalize_chunk(text,
  context=…)` normalise un morceau de locution, `context` étant le texte
  normalisé qui le précède dans la locution.

**Contrat de frontière de mot.** Une locution est produite par morceaux
coupés entre deux mots (spec I.4) : le texte brut d'un morceau qui
prolonge une locution ayant déjà du texte commence par une espace ; le
premier morceau, non. Ce contrat porte sur le
**texte brut** et vit dans le transcript du moteur
(`Transcript.extend_locution`) ;
il garantit que les ticks déjà calculés ne changent jamais.

**Contenu canonique.** Le transcript du moteur (`Transcript`, 2.7) calcule,
à partir du texte brut,
le texte normalisé et les bornes des ticks (`cut_points` + la borne
finale) ; le cœur (2.7) reçoit ce contenu tel quel et ne recalcule rien.
Pour une extension, les bornes sont exprimées dans l'espace de la partie
ajoutée et sont strictement positives : la borne de tête de la partie est
la borne finale de la base (0 pour une locution sans texte), qui devient
une borne interne. Le cœur accepte
une partie qui ne commence pas par une espace : la diffusion tick par tick
à la voie réactive (3.4) prolonge une copie d'un tick à la fois, au milieu
d'un mot compris.

## 2.4 Discipline de pile et production incrémentale

Le transcript ne s'écrit qu'à sa fin. Les opérations ne portent que sur le
**dernier événement** — aucune ne prend d'index d'événement :

- `add_locution(speaker)`, `add_silence(ticks)`, `add_event(type,
  payload)` — ajout en queue d'un événement avec son tick d'ouverture :
  une locution sans texte, un silence suivi de `ticks ≥ 0` ticks de
  silence, un événement d'aparté (`add_event` n'accepte que ceux-là) ;
- `extend_locution(text, cuts)`, `extend_silence(ticks)` — prolongent le
  dernier événement ;
- `add_annotation` — rattache une annotation au **dernier tick** du dernier
  événement (locution ou silence uniquement) ;
- `remove_annotation(type, author)` — retire de la dernière frontière, au
  sommet de la pile, l'annotation de ce type et de cet auteur, et replie
  l'état : un geste humain annulé avant d'avoir été diffusé (spec II.1) ; pour
  retirer une annotation d'une frontière intérieure, le moteur tronque
  d'abord à cette frontière, dont les annotations sont gardées ;
- `end_event(cause, author)` — fixe la fin du dernier événement (locution
  ou silence), qui n'en a pas encore ;
- `delete_after(marker)` — tronque l'événement qui contient le marqueur à
  sa frontière (`cuts[:b]`, `text[:cuts[b-1]]`, durée b, annotations des
  ticks k < b gardées) et supprime tous les événements suivants ; un
  marqueur `(i, 0)` supprime l'événement i entier, un marqueur `(i, b ≥ 1)`
  garde au moins son tick d'ouverture. Un événement tronqué perd sa fin :
  il redevient le dernier, en cours ; un événement gardé entier garde la
  sienne ;
- `remove_end()` — retire la fin du dernier événement, gardé entier par
  une troncature à sa frontière de fin : une coupure à cette frontière la
  remplace (4.4).

**La fin dit ce qui suit** (spec I.2). Le transcript du moteur refuse
d'ajouter un événement après une locution ou un silence sans fin, ou un
événement que cette fin ne désigne pas : après `STOP_SPEAKING` ou
`START_SILENCE`, un silence ; après `TAKE_FLOOR` de X, une locution de X ;
après une cause d'aparté, l'événement d'aparté correspondant ; après un
événement d'aparté, un silence. `end_event` contrôle aussi la cause
selon l'événement et l'auteur : seul le locuteur termine sa locution
(`STOP_SPEAKING`) ou y commence un silence (`START_SILENCE`) ; il ne se
coupe pas la parole (`TAKE_FLOOR`) ; le pilotage d'un aparté est réservé
au MJ ; un silence ne se termine donc que par une prise de parole ou le
pilotage d'un aparté. Le cœur ne contrôle rien de tout cela : une copie
reçoit des slots `SKIP` à la place des événements qu'elle ne porte pas.

`event_prefix(event, boundary)` rend une copie d'un événement réduite à
ses premiers ticks, selon la même règle que la troncature (les deux
passent par `_prefix_fields`) : la construction des prompts s'en sert
pour montrer un événement jusqu'à une frontière sans toucher la copie
(7.3).

Pour agir à une frontière intérieure, le moteur tronque d'abord
(`delete_after`), puis ajoute en queue : c'est ainsi qu'une action « remet
en cause tout ce qui suit » (spec I.3). Conséquence : le préfixe gardé
n'est jamais réécrit — `start_tick` et `state` de chaque événement sont
posés une fois, à l'insertion, en O(1), et restent valides.

## 2.5 Annotations

`Event.annotations` est une map ordonnée de l'index k du tick que
l'annotation ferme vers la liste de ses annotations : l'annotation a lieu
à la frontière k + 1. Les clés sont croissantes par construction
(insertion au dernier tick) ; la clé 0 est le tick d'ouverture : une
annotation à la frontière 1 a lieu avant le premier tick de contenu.
Plusieurs annotations peuvent partager une
position ; elles sont rendues par ordre d'auteur. À la troncature au
marqueur `(i, b)`, une annotation est gardée si et seulement si k < b.

Le transcript du moteur calcule la visibilité de l'annotation : celle de
son événement, sauf une demande d'aparté ou son annulation, perçue du MJ
et du demandeur (spec I.7). Il contrôle que l'auteur est connu et perçoit
l'annotation, et qu'un octroi ou une révocation référence un document
enregistré.

## 2.6 État du jeu

`GameState` porte les mains levées (`hands_raised`), les demandes d'aparté
en attente (`aside_requests`), l'aparté en cours (`aside` : ses
participants) et les accès aux documents (`documents` : paires document /
participant). L'axe locution n'est pas stocké : il se lit sur le dernier
événement.

- Chaque événement mémorise l'état à son début (`Event.state`), posé à
  l'insertion depuis l'état courant du cœur.
- L'état courant (`state`) est maintenu en O(1) : effet propre des
  événements d'aparté, puis effet de chaque annotation.
- **Mains et aparté.** L'ajout d'un participant et la fin d'un aparté
  portent l'état des mains du monde (`hands_raised` du payload, posé par le
  transcript du moteur) ; leur effet l'adopte. Sans effet sur l'état du
  monde, il remet à jour l'état perçu d'une copie qui a manqué des
  changements de main — celle d'un absent, qui n'a pas reçu les annotations de l'aparté, à
  la fin ; celle du participant ajouté, à son arrivée. Le moteur ne
  transmet l'état des mains d'un ajout qu'à la copie du participant ajouté
  (3.2) : les autres absents ne doivent rien apprendre avant la fin.
- `delete_after` replie l'état en O(1) : l'état de queue du dernier slot
  gardé (son état de début, son effet, ses annotations gardées).
- `state_at(marker)` donne l'état au marqueur : l'état de début de
  l'événement plus les annotations des ticks antérieurs à la frontière ;
  `(i, durée)` donne l'état de queue. C'est la base de la validation d'une
  action à une frontière (4.4).
- L'état est l'état **du monde** : une annotation à visibilité restreinte
  (une demande d'aparté) le modifie quand même ; la visibilité est filtrée
  à la consommation.

**Validation** (transcript du moteur, `ValueError`) : jamais lever une main
levée ni baisser une main baissée ; demande d'aparté réservée aux joueurs, une
seule en attente par joueur, annulation seulement d'une demande en
attente ; pas d'aparté imbriqué, participants d'un `ASIDE_START` non vides,
sans doublon, connus et incluant le MJ ; ajout d'un non-membre, retrait
d'un membre autre que le MJ ; `ASIDE_END` seulement pendant un aparté ;
événements d'aparté visibles de tous (spec I.8) ;
octroi sans doublon, révocation d'un accès existant, destinataires connus.
La validation refuse l'impossible ; l'arbitrage des actions concurrentes
est l'affaire du moteur (4.4).

## 2.7 Le cœur, le transcript du moteur et les copies

**Le cœur** (`TranscriptCore`, `model/core.py`) porte la structure — le
répertoire des participants, les slots des événements, les documents — et
les opérations de données de 2.4, sur du contenu canonique. Il porte
l'état de ses événements (2.6). Il ne porte ni présent, ni validation, ni
logique de visibilité. Il ne contrôle que la forme des données : la
portée d'un marqueur (`validate_marker` : l'index dans `[-1, len)`, la
frontière dans la durée de l'événement), les bornes d'une locution, un
identifiant de document libre à l'enregistrement.

**Le transcript du moteur** (`Transcript`, `model/transcript.py`) est le
cœur, plus

- la normalisation et le calcul du contenu canonique (2.3) —
  `extend_locution(raw_text)` renvoie la partie canonique ajoutée
  `(texte, bornes)`, exactement ce qui sera transmis aux copies ;
  `canonical_part(raw_text, contexte)` calcule cette partie sans
  l'ajouter ; `extend_locution_canonical` remet une partie déjà
  canonique : la fin d'un texte humain gardée par une insertion, ou un
  texte gardé derrière une coupure (4.4) ;
- le **présent** (`present`, initialement `Marker(-1, 0)`) et
  `commit_to(marker)`, monotone : le présent ne recule jamais. Il n'est
  jamais nommé au début d'un événement : à la fin de l'événement i, il
  vaut `(i, durée)` tant que l'ouverture du suivant n'est pas diffusée,
  puis passe d'un coup à `(i + 1, 1)` au moins — la fin de i et
  l'ouverture de i + 1 sont diffusées dans le même mouvement (spec I.3,
  4.2). Au présent `(i, durée)`, la fin de i n'est donc pas encore
  diffusée : une coupure à cette frontière la remplace encore (4.4) ;
- `delete_after` refuse un marqueur antérieur au présent : on ne supprime
  jamais du contenu commité ; `remove_end` ne porte que sur le dernier
  événement, dont la fin n'est jamais diffusée ; `remove_annotation` refuse une annotation que le présent a
  atteinte (frontière au présent ou avant) ;
- la validation (2.4 à 2.6) ;
- le calcul de la visibilité (`content_visibility` : les membres de
  l'aparté en cours, sinon tous ; celle d'une annotation, 2.5) — le
  moteur ne la fournit pas, la visibilité d'une locution ou d'un silence
  ne se choisit pas (spec I.1, I.8) ;
- `projects_to(event, participant)` : la copie de ce participant
  porte-t-elle l'événement, c'est-à-dire lui est-il visible ?

Le transcript du moteur ne contient jamais de slot `SKIP`.

**La copie d'un participant** (la « réplique ») est une instance du cœur,
tenue par le participant :

- **dense** : un slot par événement du transcript — l'événement s'il lui
  est visible, un slot `SKIP` sinon (durée 0, aucune donnée, l'état perçu
  au moment de l'insertion) ; l'index d'un événement est le même que dans
  le transcript, donc un marqueur du transcript s'applique tel quel à la
  copie (un marqueur au-delà de sa fin la laisse inchangée) ;
- **autonome** : ses événements sont des objets à elle, mis à jour par les
  opérations que le moteur lui transmet (3.2), jamais par référence au
  transcript du moteur — le cœur copie les payloads et les documents
  qu'il reçoit, deux copies ne partagent donc rien ;
- **sans présent** : c'est le moteur qui décide quoi lui transmettre ;
- **état perçu** : son cœur calcule l'état de ce qu'elle porte — sur la
  voie réactive l'état au présent, sur la voie spéculative l'état
  anticipé, replié quand l'anticipation est jetée. Un participant lit son
  propre état sans interroger le moteur ; le moteur, lui, valide toujours
  contre l'état du monde ;
- **totalement rendable** : la vue du participant (spec I.1) est le rendu
  de sa copie entière (2.9) ; sur la voie LLM, c'est aussi la matière de
  la zone conversation de son contexte (spec III.6).

La ligne de temps d'une copie (`start_tick`) est la somme des durées des
événements qu'elle porte : un slot `SKIP` n'y occupe pas de place.

## 2.8 Rythme

- `PacingPolicy.tick_duration(tick_index, ticks)` — durée d'un tick de
  locution, à partir de son index et de la liste des ticks de sa locution
  (son seul contexte : jamais les événements voisins). `UniformPacing`
  attribue la même durée à chaque tick (par défaut
  `DEFAULT_LOCUTION_TICK_DURATION`, 0,1 s).
- `SILENCE_TICK_DURATION` — durée d'un tick de silence (0,1 s).
- Un tick d'ouverture ne dure rien : la politique de rythme n'est pas
  consultée pour lui.

Le module transcript ne lit jamais d'horloge : le temps est entièrement
dérivé des ticks ; c'est le moteur qui en fixe le rythme réel.

## 2.9 Présentation

`presentation.py` transforme une copie en texte : `render_view(replica,
participant_id, fmt=TextFormat())`. La présentation est interchangeable :
un autre consommateur (IHM, construction de prompt) fournit la sienne.
Elle se compose aussi morceau par morceau : `render_event` rend un seul
événement (rien pour un slot `SKIP`), `render_annotation` une balise,
`display_name` le nom d'affichage d'un participant — la construction des
prompts s'en sert (7.3), avec `event_prefix` (2.4) pour rendre un
événement jusqu'à une frontière.

`overview.py` : `render_overview(source, fmt, thoughts)` rend la vue d'ensemble d'une
conversation, que nul participant ne perçoit en entier (démos,
expériences) : tous les événements et toutes les annotations, quelle que
soit leur visibilité, sans les changements de main manqués (propres à la
vue d'un absent). Une locution s'y rend comme dans les vues ; un silence,
sur plusieurs lignes : sa durée, puis, en retrait, une ligne par
annotation, dans l'ordre, à l'instant de la frontière qu'elle ferme, puis
une ligne par pensée (`thoughts` : des `ThoughtNote`, par index du silence
où elles ont lieu), par auteur dans l'ordre de la table puis par début :

```
[Silence 15,3 s]
    [0,4 s : Zorro annule sa demande d'aparté]
    [1,4 s : Yoko demande un aparté]
    [1,5 s -> 10,0 s : Yoko pense] J'aimerais…
    [1,1 s -> 5,6 s : Zorro pense] Humm… Il faudrait…
```

Les pensées rattachées à un autre événement le suivent, celles d'au-delà
du dernier finissent la vue. Une pensée (`ThoughtNote`) porte un texte par
tick ; « … » finit une pensée pas finie. `overview_lines` donne la même vue
en lignes de morceaux datés (`Span`) : le texte, la frontière où il entre
dans le passé — dès elle pour ce qu'un tick diffuse (un tick de locution
ou de pensée, l'ouverture d'un événement), au-delà d'elle (`strict`) pour
une action à cette frontière (une annotation, la fin d'une locution
coupée), qu'une décision à cette frontière ne voit pas (spec III.2) — et
l'auteur ; `render_overview` en est la mise bout à bout. La démo des
participants LLM s'en sert, et la visionneuse en colore les morceaux selon
la frontière choisie (8).

Format texte par défaut (`TextFormat`) :

| Élément | Gabarit |
| --- | --- |
| Locution | `[{name} parle]` puis le texte |
| Silence | `[Silence {seconds} s]`, au dixième, virgule décimale (`[Silence 2,3 s]`) |
| Lever / baisser la main | `[{name} lève la main]` / `[{name} baisse la main]` |
| Demande / annulation d'aparté | `[{name} demande un aparté]` / `[{name} annule sa demande d'aparté]` |
| Début d'aparté | `[Aparté : {names}]` |
| Ajout / retrait d'un participant | `[{name} rejoint l'aparté]` / `[{name} quitte l'aparté]` |
| Fin d'aparté | `[Fin d'aparté]` |
| Octroi / révocation de document | `[Le document "{document}" est remis à : {names}]` / `[… est retiré à : {names}]` |

Un silence de 0 s ne rend rien, mais ses annotations visibles sont
rendues (`[Aparté : MJ Alice, Benjamin] [Benjamin lève la main]`) ; la
durée d'un silence compte ses seuls ticks de silence. Une locution sans
texte rend son en-tête, suivi d'une balise de fin même quand son
locuteur l'a terminée : `[MJ Alice parle] [MJ Alice s'interrompt]`, comme
pour `start_silence` ; `[Zorro parle] [Benjamin coupe la parole]` quand on
la lui a coupée.

Conventions : `{name}` est le nom d'affichage, préfixé `MJ ` pour le MJ, y
compris dans les listes ; `{names}` est une liste séparée par `, `, toujours
précédée d'un deux-points ; les événements sont assemblés par un retour à
la ligne (`event_separator`) : une ligne par événement ; dans une locution, les annotations visibles du participant sont
insérées à la frontière qu'elles ferment, séparées par une espace ; dans
un silence, une annotation visible le coupe à sa frontière — le silence
écoulé, la balise, puis le silence qui reprend
(`[Silence 2,3 s] [Benjamin lève la main] [Silence 1,0 s]`) ; un ajout à
un aparté ou une fin d'aparté portant l'état des mains est précédé des
changements de main que la copie a manqués — l'écart entre l'état perçu
avant l'événement et celui porté par l'événement, par ordre d'auteur
(`[Benjamin lève la main] [Fin d'aparté]`), aucun pour qui a suivi
l'aparté ; une locution
interrompue — dont la fin n'est pas `stop_speaking` — se termine par une
balise, après ses annotations : `[{name} coupe la parole]`,
`[{name} s'interrompt]`, `[{name} commence un aparté]`, `[{name} modifie
l'aparté]`, `[{name} termine l'aparté]` ; une fin naturelle et la fin d'un
silence ne rendent rien, l'événement suivant le dit (le rendu des « … »
viendra plus tard) ; les slots `SKIP` ne rendent rien.

# 3. Protocole moteur ↔ participants (`jidar.protocol`, `jidar.participants`)

`jidar.protocol` porte ce que le moteur et les participants s'échangent,
et rien de ce qui joue ; `jidar.participants` porte les participants
eux-mêmes — les doubles scriptés (3.6), le participant LLM (7), plus tard
l'interface des humains. Le moteur ne dépend que du protocole, à une
exception près : le pilote en temps virtuel fait jouer les participants
réactifs scriptés (4.6).

## 3.1 Principes

- **Le moteur est l'unique écrivain du transcript.** Les participants
  tiennent chacun leur copie (2.7), mise à jour par les opérations que le
  moteur leur transmet ; ils agissent en envoyant des actions, que le
  moteur valide et matérialise.
- **Deux voies, une frontière.** La **voie réactive** (les humains)
  reçoit le contenu commité, tick par tick, au rythme du présent :
  append-only, jamais de troncature. La **voie spéculative** (les LLM)
  reçoit le contenu dès qu'il est ajouté, futur anticipé compris, par
  blocs, et reçoit les troncatures quand l'anticipation est jetée.
- **Le présent n'est pas transmis.** C'est un effet interne du transcript
  du moteur : il décide de ce qui est diffusé à la voie réactive. Un
  participant LLM ne le connaît pas.
- **Une action à une frontière tronque tout ce qui suit** (2.4) — dans le
  transcript du moteur et dans les copies LLM. Prolonger le même événement
  est un simple ajout.
- **La fin non diffusée d'une locution est jetée** quand on coupe la
  parole à son locuteur, même si c'est du texte humain (spec I.4).
- **Même catalogue d'actions sur les deux voies** (3.3) ; ce qui diffère
  est le moment : l'humain agit au présent, le LLM propose une action à
  une frontière du futur anticipé, en réponse à une demande.

## 3.2 Opérations de copie

`protocol/operation.py` : une `ReplicaOperation(kind, data)` porte les
arguments exacts de l'opération du cœur ; `apply_to_core(core, op)`
l'applique, à l'identique sur les deux voies.

| `ReplicaOperationKind` | `data` |
| --- | --- |
| `ADD_EVENT` | `(type, visibility, payload)` — événement d'aparté |
| `ADD_LOCUTION` | `(speaker, visibility)` — la locution, réduite à son tick d'ouverture |
| `ADD_SILENCE` | `(ticks, visibility)` — le silence, son tick d'ouverture et `ticks ≥ 0` ticks de silence (0 sur la voie réactive) |
| `EXTEND_LOCUTION` | `(text, cuts)` — partie canonique : un morceau entier (voie spéculative) ou un seul tick (voie réactive) |
| `EXTEND_SILENCE` | `(ticks,)` |
| `ADD_ANNOTATION` | `(type, author, visibility, content, payload)` |
| `REMOVE_ANNOTATION` | `(type, author)` — voie spéculative uniquement |
| `END_EVENT` | `(cause, author)` — la fin du dernier événement ; sur la voie réactive, dans le même mouvement que le tick d'ouverture de l'événement suivant, juste avant son ajout (spec I.3) |
| `REMOVE_END` | `()` — retire la fin du dernier événement, qu'une coupure remplace (4.4) — voie spéculative uniquement |
| `ADD_DOCUMENT` | `(document,)` |
| `SKIP_EVENT` | `()` — slot d'un événement non porté |
| `TRUNCATE` | `(marker,)` — voie spéculative uniquement |

**Filtrage** par le moteur, avant d'appeler chaque participant : pour
chaque événement, l'opération d'ajout si la copie le porte
(`projects_to`), sinon `SKIP_EVENT` ; l'état des mains d'un ajout à un
aparté (`hands_raised`) n'est transmis qu'à la copie du participant ajouté
(2.6) ; une annotation, ou son retrait, n'est transmise que si
elle est visible du participant ; ses effets d'état n'entrent donc pas dans
l'état perçu des autres. Après une troncature, la part gardée d'un
événement que la copie ne portait pas encore lui est transmise comme un
ajout.

**L'histoire en opérations** (`protocol/history.py`) : les opérations qui
reconstruisent un transcript dans un cœur vide, en entier (documents
compris) ou tel que le voit un participant — même filtrage que ci-dessus,
sans les documents, que le protocole ne pilote pas encore (6) ; les ticks
d'un événement y vont par morceaux, d'une annotation à la suivante.
`encode_operations` / `decode_operations` les écrivent en JSON (les
énumérations, ensembles, n-uplets, documents et marqueurs sont étiquetés),
`rebuild` reconstruit le cœur. Elles servent à sauvegarder une partie et à
la reprendre (4.7, 8). À la reprise, un humain reçoit ainsi des
`EXTEND_LOCUTION` de plusieurs ticks, pas un seul comme sur la voie
réactive ordinaire : l'interface de la phase 3 devra les accepter.

## 3.3 Catalogue d'actions

`protocol/action.py` : `Action`, source unique des actions participant →
moteur, partagée par les deux voies (spec I.7, I.8) : `TAKE_FLOOR`,
`STOP_SPEAKING`, `START_SILENCE`, `RAISE_HAND`, `LOWER_HAND`,
`REQUEST_ASIDE`, `CANCEL_ASIDE_REQUEST`, `ASIDE_START`, `ASIDE_END`,
`ASIDE_ADD`, `ASIDE_REMOVE` (valeurs : les identifiants de la spec,
`take_floor`, …). `ParticipantAction(kind, payload)` porte une action de la
voie réactive ; l'`Interruption` de la voie spéculative y ajoute la
frontière (3.5). Les deux voies portent aujourd'hui le même catalogue ;
si l'interface des humains (phase 3) demandait des actions propres à une
voie, chacune définirait les siennes dans son module (`reactive.py`,
`speculative.py`), `action.py` gardant la partie commune.

Payloads : `ASIDE_START` — `participants` (liste de noms, MJ compris) ;
`ASIDE_ADD` / `ASIDE_REMOVE` — `participant` (un nom) ; les autres actions
n'en ont pas. `ParticipantAction` et `Interruption` refusent à la
construction une charge utile mal formée (`payload_error`) — ce qui se
contrôle sans contexte ; que les noms désignent des participants et que
l'aparté soit possible est contrôlé contre l'état (4.4). L'`Interruption`
refuse aussi une frontière avant le premier tick, et `LlmSegment` un
segment vide non final. Correspondance avec le transcript :

| Action | Effet dans le transcript |
| --- | --- |
| `take_floor` | troncature à la frontière, fin `TAKE_FLOOR`, puis nouvelle `LOCUTION` |
| `stop_speaking` | humain : fin `STOP_SPEAKING` de la locution, à la fin du texte transmis, puis `SILENCE` ; un LLM ne l'envoie pas, son dernier segment en tient lieu |
| `start_silence` | humain : fin `START_SILENCE` de la locution, à la fin du texte transmis, puis `SILENCE` ; LLM, sur sa propre locution : troncature à la frontière, fin `START_SILENCE`, puis `SILENCE` |
| `raise_hand` / `lower_hand` | annotation `HAND_RAISE` / `HAND_LOWER` ; pour un humain, inscription de son état déclaré (4.4) |
| `request_aside` / `cancel_aside_request` | annotation `ASIDE_REQUEST` / `ASIDE_REQUEST_CANCEL` (visibilité : MJ et demandeur) |
| `aside_start`, `aside_add`, `aside_remove`, `aside_end` | troncature à la frontière, fin de l'événement coupé, puis événements `ASIDE_START`, `ASIDE_ADD_PARTICIPANT`, `ASIDE_REMOVE_PARTICIPANT`, `ASIDE_END` |

## 3.4 Voie réactive

Le **relais** (`ReactiveParticipantRelay`, `protocol/relay.py`) est le
canal unique entre le moteur et un participant réactif : deux files
(`BatchQueue`), une par sens ; les messages sont dans
`protocol/reactive.py`. Le participant réel (IHM, phase 3) ou scripté ne parle au moteur que
par lui.

Tout message porte un numéro, `seq`, par participant et par sens (spec
II.5) : 1, 2, 3… sans trou. Chaque côté traite les messages dans l'ordre
des numéros (`InOrder`, `protocol/sequence.py`), met de côté ceux qui
arrivent en avance, et ignore un numéro déjà traité — le moteur renvoie
alors ses réponses à cette requête telles quelles.

**Participant → moteur** (`ParticipantMessage`, une **requête**) :

- `LOCUTION` — un morceau de texte brut, par mots complets ; seul celui qui
  a la parole en envoie, une fois sa locution ouverte dans sa copie ;
- `ACTION` — une `ParticipantAction` du catalogue (3.3), `stop_speaking`
  compris.

**Moteur → participant** (`EngineMessage`) :

- `OPERATION` — `data` porte la `ReplicaOperation` ; une `TRUNCATE`, une
  `REMOVE_ANNOTATION` ou un `REMOVE_END` est refusé à la construction (append-only : ce que
  le présent a dépassé ne se défait pas) ;
- `REPLY` — la réponse à une requête (`Reply` : `request`, `outcome`,
  `reason` et `detail` d'un refus, `completion` d'un achèvement) :
  `ACCEPTED` ou `REJECTED` dès que la requête est traitée, à la frontière
  du présent (recevable, irrecevable avec sa raison, 4.2), puis
  `COMPLETED` pour une requête recevable, avec ce qu'elle
  est devenue (spec II.5) ;
- `ERROR` — une erreur qui ne vise pas une requête (numéro manquant,
  message illisible), envoyée dès la réception.

La parole n'a pas de message : un humain l'a dès que sa copie porte
l'ouverture de sa locution, et la perd quand elle en reçoit la fin.

Les raisons d'un refus (`reason`) : `malformed` (type ou payload mal
formé), `invalid_text` (caractère interdit, texte vide), `not_speaking`,
`already_speaking`, `frozen` (absent d'un aparté), `game_master_only`,
`players_only`, `already_set` (main déjà levée, …), `aside_state` (pas
d'aparté en cours, aparté déjà en cours, composition invalide) ; une
dernière, `boundary` (frontière où l'action n'est pas permise), ne sert
qu'à la voie spéculative. Les règles d'action (`engine/actions.py`)
renvoient un `Refusal` : la raison et un détail lisible.
L'achèvement (`Completion`) porte son résultat — `done` (effectuée),
`no_effect` (sans effet), `inscribed`, `cancelled` — ; pour un texte, les
ticks diffusés, jetés et le total (`TextTicks`) ; pour un geste annulé,
le numéro de la requête qui l'a annulé. Le moteur tient les requêtes en
cours dans un `RequestBook` (`engine/requests.py`), qui garde aussi les
réponses envoyées, pour les doublons.

**Diffusion tick par tick.** Le moteur transmet à la voie réactive une
opération par tick, au rythme du présent : l'ajout de l'événement avec son
tick d'ouverture (`ADD_SILENCE(0)`, `ADD_LOCUTION`, `ADD_EVENT`), puis
`EXTEND_SILENCE(1)` ou `EXTEND_LOCUTION` avec chaque tick de contenu ;
une annotation visible juste après l'opération du tick qu'elle ferme ; la
fin d'un événement juste avant l'ajout du suivant, dans le même
mouvement. Le
présent avance avant l'envoi de l'opération du tick. Il n'y a pas de
`generate` ni d'`ask` sur cette voie : l'humain prend l'initiative de ses
actions, que le moteur valide contre son propre état au présent — un
geste (main, demande d'aparté), contre l'état déclaré (4.2).

## 3.5 Voie spéculative

`SpeculativeParticipant` (`protocol/speculative.py`) — trois
méthodes **synchrones**, `apply`, `ask` et `generate`, et `cancel` pour
annuler une demande depuis un autre fil ; l'asynchronisme est une couche
du moteur (4.6) :

- `apply(operation)` — applique une opération à la copie ;
- `ask(event_index, start, end) -> list[Interruption]` — « veux-tu agir sur
  le lot `[start, end[` de cet événement ? » ; la liste vide signifie « ne
  pas agir ». Par intégrité causale (spec III.2), la décision à une
  frontière ignore ce qui la suit, annotations de cette frontière
  comprises ;
- `generate() -> LlmSegment` — « que veux-tu dire ? » : le segment suivant
  de la locution ;
- `cancel(request_id)` — appelée depuis un autre fil : annule la demande ;
  son appel lève `RequestCancelled` et n'a pas de réponse (7.6). Le pilote
  passe le numéro de la demande à `ask` et `generate` (`request_id`).

`Interruption(boundary, kind, payload)` — une action proposée à la
frontière `boundary` de l'événement interrogé, dans `]start, end]` ; le
moteur coupe au marqueur `(event_index, boundary)`. `kind` est une
`Action` du catalogue (3.3). Un LLM n'y propose pas
`stop_speaking` : la fin naturelle de sa locution est son dernier segment
(spec I.7).

`LlmSegment(text, final)` — un segment de texte brut coupé entre deux mots
(un segment qui prolonge la locution commence par une espace), et s'il est
le dernier. Un segment vide n'est permis que s'il est final : il termine la
locution sans rien ajouter.

Le calcul des intentions et le tirage (spec III.2) sont internes au
participant : le moteur ne voit que les actions retenues.

## 3.6 Participants scriptés

Doubles déterministes de phase 2, sans LLM ni réseau, qui tiennent la
place des participants réels sur les mêmes interfaces
(`participants/scripted_human.py`, `participants/scripted_llm.py`) :

- `ScriptedReactiveParticipant` — derrière son relais ; `step()` consomme
  les messages du moteur dans l'ordre de leurs numéros (applique les
  opérations à sa copie, garde les réponses et les erreurs) puis émet,
  numérotées, les étapes de son script dont le marqueur est couvert par sa
  copie (`HumanScriptStep(at, message)`), une fois chacune, dans l'ordre.
  Comme l'interface, après une prise de parole, il n'envoie son texte
  qu'une fois sa locution ouverte dans sa copie — ou la prise de parole
  refusée. `run(stop)` le fait jouer en temps réel, dans son propre fil.
  Traces : `received`, `sent`, `replies`, `errors`, `floors` (ses
  locutions ouvertes).
- `ScriptedSpeculativeParticipant` — `generate()` renvoie les segments
  scriptés dans l'ordre ; `ask()` renvoie les actions scriptées
  `(événement, frontière, espèce, payload)` couvertes par le lot, chacune
  une seule fois. Traces : `received`, `asks`, `generates`.

## 3.7 Exemple d'échange

Alice (MJ, humaine), Benjamin (humain), Zorro (LLM) ; silence par blocs de
X = 10 ticks, lots de M = 5 ticks, un tick par 0,1 s ; Zorro met 0,3 s à
répondre. Les cas détaillés sont dans `doc/moteur-cas.md`. Cet échange
est rejoué par le moteur, en temps virtuel : test
`test_engine/test_exchange.py`, démo `demos/demo_exchange.py`.

1. **Ouverture.** Le moteur crée le silence 0 (10 ticks, ouverture
   comprise). Zorro reçoit `ADD_SILENCE(9)` et la demande `ask(0, 0, 5)` ;
   il répond `[]`, le marqueur d'anticipation passe à (0, 5), puis
   `ask(0, 5, 10)`. En parallèle, Alice et Benjamin reçoivent le tick
   d'ouverture, `ADD_SILENCE(0)`, et aussitôt le premier tick,
   `EXTEND_SILENCE(1)` ; puis un `EXTEND_SILENCE(1)` par tick.
2. **Alice prend la parole.** Sa requête n° 1, `take_floor`, arrive
   pendant le tick 3 ; le moteur la traite à la fin de ce tick, à la
   frontière du présent (0, 4) : `REPLY` recevable. Il tronque au présent
   (`delete_after((0, 4))` ; Zorro reçoit `TRUNCATE((0, 4))`, et la
   demande en cours, `ask(0, 10, 15)`, est annulée), fixe la fin du
   silence (`take_floor`, Alice) et ouvre la locution 1 d'Alice. Les
   humains reçoivent la fin et l'ouverture dans le même mouvement
   (`END_EVENT`, `ADD_LOCUTION`), puis Alice le `REPLY` achevé ; Zorro
   reçoit les mêmes opérations et `ask(1, 0, 1)`, sur l'ouverture.
   L'anticipation attend le texte.
3. **Alice envoie `Bonjour⍽!`** (n° 2) : ticks 1 à 3 de la locution,
   `B|onj|our⍽!` ; `REPLY` recevable. Zorro reçoit le texte entier et
   `ask(1, 1, 4)` ; les humains reçoivent chaque tick dès que la frontière
   qui le précède est réglée (`EXTEND_LOCUTION` avec `B`, puis `onj`, …).
4. **Alice envoie ` Comment allez-vous⍽?`** (n° 3) pendant la diffusion.
   La locution est prolongée (ticks 4 à 9 : ` C|omm|ent| all|ez-v|ous⍽?`)
   ; Zorro reçoit `EXTEND_LOCUTION` et `ask(1, 4, 9)`.
5. **Zorro lève la main à la frontière 7** (après « Comment »). Le moteur
   tronque à (1, 7), ajoute l'annotation `HAND_RAISE` de Zorro, puis
   remet la fin du texte d'Alice (` allez-vous⍽?`) et sa fin de parole
   (6.) : Zorro reçoit `TRUNCATE((1, 7))`, `ADD_ANNOTATION`,
   `EXTEND_LOCUTION`, `END_EVENT`, puis `ask(1, 7, 10)` sur la fin. Les
   humains reçoivent l'annotation juste après le tick 6 (`ent`).
6. **Alice a envoyé `stop_speaking`** (n° 4) avant la main levée, pendant
   la diffusion de `onj` : la fin de la locution est inscrite à la fin du
   texte (`REPLY` recevable ; Zorro reçoit `END_EVENT`). Quand
   l'anticipation atteint la fin de la locution, le moteur crée le
   silence 2 ; Zorro reçoit `ADD_SILENCE(9)` et `ask(2, 0, 5)`. Les
   humains reçoivent la fin de la locution avec l'ouverture du silence,
   quand le présent les atteint, et Alice les `REPLY` achevés.
7. **Zorro prend la parole à la frontière 5 du silence.** Le moteur
   tronque le silence à (2, 5) (Zorro reçoit `TRUNCATE((2, 5))`), en fixe
   la fin (`take_floor`, Zorro), ouvre la locution 3 de Zorro, pose
   `ask(3, 0, 1)` — le locuteur est interrogé sur sa propre locution, dès
   son ouverture —, puis appelle `generate()`. Zorro renvoie `Je m'appelle
   Zorro.` (final) : 8 ticks de texte, transmis à Zorro avec la fin
   (`stop_speaking`, Zorro) et les demandes sur ses lots. Les humains
   reçoivent la fin du silence et l'ouverture de la locution de Zorro
   quand le présent atteint (2, 5) ; si `generate` tarde, le présent
   attend à (3, 1).
8. **Benjamin prend la parole** pendant la diffusion de la locution 3 : sa
   requête n° 1 arrive pendant le tick `e`, et le moteur la traite au
   présent (3, 3). Il tronque au présent : la fin non entendue de la
   locution de Zorro est jetée (`TRUNCATE((3, 3))`, la demande en cours
   annulée), la locution reçoit sa fin (`take_floor`, Benjamin), et la
   locution de Benjamin est ouverte ; son texte, `Enchanté.`, suit.

# 4. Moteur (`jidar.engine`)

Les comportements attendus sont détaillés cas par cas dans
`doc/moteur-cas.md` ; les tests du moteur (`tests/test_jidar/test_engine`)
les rejouent en temps virtuel.

## 4.1 Deux parties, deux marqueurs

Le moteur (`Engine`, `engine.py`) tient le transcript (`Transcript`) et se
compose de deux parties qui travaillent de concert :

- la **partie réactive** tient le **présent** (`Transcript.present`) :
  elle diffuse le transcript aux humains tick par tick, au rythme de la
  `PacingPolicy`, reçoit leurs messages et gère les prises de parole et
  les gestes humains ;
- la **partie spéculative** tient le **marqueur d'anticipation**
  (`Engine.anticipation`) : la dernière frontière **réglée** — les
  actions des participants LLM y sont connues, comme à toutes celles qui
  la précèdent (lots, actions) ; tout ce qui la précède est entièrement
  anticipé.
  Elle prolonge le silence, demande les segments, pose les lots,
  matérialise les actions LLM.

**Règle :** un tick n'est diffusé qu'une fois réglée la frontière qui le
précède (spec II.1). Le présent peut donc avoir un tick d'avance sur le
marqueur d'anticipation : s'arrêter sur la frontière qui le suit, la
première dont les réponses LLM sont attendues, jamais la franchir. Une
action LLM à cette frontière prend effet au présent. (Placer le marqueur
sur la première frontière non réglée rendrait la règle « le présent ne
dépasse jamais le marqueur » de nouveau exacte, mais cette frontière
n'existe souvent pas encore : fin du texte connu, événement suivant pas
encore créé.)

Principe : le moteur utilise **dès que possible** l'information dont il
dispose, pour anticiper ou pour annuler une anticipation.

**Initialisation** (`start`) : le silence d'ouverture (X ticks) est créé,
le présent et le marqueur d'anticipation sont placés à (0, 0). Le silence
d'ouverture n'est pas un cas à part : il est anticipé et diffusé comme tout
silence.

**État du moteur.** La **parole** se lit sur le transcript : le locuteur
est l'auteur de la dernière locution, tant qu'elle n'a pas de fin (spec
I.2) ; une prise de parole ouvre aussitôt la locution du preneur. C'est
la parole au bout du transcript, là où l'anticipation l'a menée. Une
troncature qui jette une coupure anticipée rend donc la parole d'elle-même
à celui qui l'avait : sa locution, raccourcie, perd la fin que la coupure
lui avait donnée (2.4). Les requêtes humaines, elles, sont jugées au
présent (4.2) : un humain privé de la parole par une coupure que le
présent n'a pas dépassée — anticipée, ou réglée à la frontière du présent
— a encore la parole jusqu'à ce qu'elle soit diffusée ; c'est le texte
gardé, ci-dessous. Le moteur tient en plus :

- l'**état déclaré** de chaque humain (`_declared`, spec II.1) : les axes
  — main, demande d'aparté — qu'il a posés par ses gestes ;
- le **texte gardé** d'un humain qu'une coupure que le présent n'a pas
  dépassée a privé de la parole : la fin de son texte au-delà de la
  frontière, les morceaux reçus depuis — normalisés à leur arrivée, dans
  le contexte de la locution qu'ils prolongeraient (2.3) —, sa fin de
  parole (4.4) ;
- la **file des requêtes** humaines reçues et pas encore traitées (4.2) ;
- les **requêtes en cours** de chaque humain : celles qui sont recevables
  et pas encore achevées, avec ce qu'elles attendent (des ticks, une
  annotation, une fin), pour leur message d'achèvement (3.4).

**L'écrivain.** Toute mutation du transcript passe par le
`TranscriptWriter` (`writer.py`), qui la transmet aussitôt aux copies des
participants spéculatifs (3.2) : ajout ou `SKIP` pour un nouvel événement,
extension aux seules copies qui portent le dernier événement, annotation
et retrait à celles qui la voient, troncature à toutes. La voie réactive,
elle, est diffusée tick par tick (`tick_operations`, 3.4).

## 4.2 Partie réactive

- **Diffusion.** Si aucune attente de rythme n'est en cours et que la
  frontière qui précède le tick suivant est réglée (4.1) : avancer le
  présent (`commit_to`), envoyer les opérations du tick à chaque
  participant réactif (3.4), puis, pour un tick de contenu, attendre sa
  durée. Les ticks sans durée — la fin d'un événement et le tick
  d'ouverture du suivant, l'ouverture du silence qui suit un événement
  d'aparté — n'appellent pas d'attente : ceux qui se suivent sont
  diffusés **dans le même mouvement** (spec I.3). Aucune requête n'est
  traitée entre la fin d'un événement et l'ouverture du suivant, ni à la
  fin d'un événement d'aparté, entre son ouverture et celle du silence qui
  le suit. La frontière 1 d'un silence, en revanche, en est une, même s'il
  dure 0 s : les requêtes en file y sont traitées (spec I.8, moteur-cas
  cas 11).
- **La frontière du présent et la file des requêtes** (spec II.5). Les
  requêtes reçues sont mises en file. Le moteur les traite à la frontière
  du présent quand elle est **résolue** : aucune attente de rythme en
  cours, frontière réglée (les actions LLM y sont connues, et une coupure
  LLM retenue y est déjà inscrite par anticipation, révocable, 4.4). Il
  les prend alors une à une, dans l'ordre (3.4), et contrôle chacune :
  une requête irrecevable reçoit `REJECTED`, et le moteur passe à la
  suivante ; une requête recevable :
  - un **texte**, une **fin de parole** ou un **geste** reçoit
    `ACCEPTED`, est traité (voir ci-dessous), et le moteur passe à la
    requête suivante ;
  - une **coupure humaine** clôt la frontière. Elle est arbitrée contre
    la fin d'événement déjà inscrite à cette frontière, s'il y en a une
    (4.4). Si elle l'emporte, elle
    reçoit `ACCEPTED` et prend effet. Si une coupure LLM plus prioritaire
    y est inscrite (spec I.6), c'est celle-ci qui a lieu ; la coupure
    humaine ne reçoit pas encore de réponse : elle reste en tête de file,
    et elle est contrôlée de nouveau à la frontière suivante — recevable
    si l'humain fait partie de l'aparté, irrecevable (`frozen`) s'il en
    est absent. Un absent, lui, est refusé d'emblée (`frozen`), même si
    une action d'aparté à cette frontière l'ajoute ou met fin à l'aparté
    (spec II.1). Dans les deux cas, le moteur avance — la fin et
    l'ouverture qui suivent sont diffusées —, et le reste de la file
    attend la frontière suivante.

  Les gestes de la frontière sont inscrits ensemble, à la fin de son
  traitement et avant la coupure, qui les rattache à l'événement qu'elle
  termine (spec I.6) : lever puis baisser la main pendant le même tick ne
  laisse donc pas de trace. Une requête recevable reçoit son `COMPLETED`
  quand le présent atteint son effet, ou quand il ne l'atteindra plus
  (spec II.5).
- **Coupure humaine** (`take_floor`, pilotage d'un aparté par un MJ
  humain). Une prise de parole est recevable si le demandeur n'a pas
  déjà la parole et n'est pas gelé — un humain a la parole jusqu'à ce que
  le présent dépasse la coupure qui la lui retire, qu'elle soit anticipée
  ou réglée à la frontière du présent ; le pilotage d'un aparté, si le
  demandeur est le MJ et que l'action est valide contre l'état au
  présent (2.6, 4.4). C'est une coupure au présent (4.4) : troncature, mise en
  conformité avec l'état déclaré, fin de l'événement coupé, puis la
  locution du preneur, ouverte et vide, ou l'événement d'aparté et le
  silence qui le suit. Une prise de parole d'un humain dont la fin de
  parole n'est pas encore diffusée — inscrite à sa locution, ou gardée
  derrière une coupure anticipée — ne coupe rien et ne clôt pas la
  frontière : elle annule cette fin (`remove_end`), et sa locution
  continue (spec II.1) — jusqu'à une coupure LLM déjà réglée à la
  frontière de cette fin, gardée derrière elle : n'étant pas une coupure,
  la reprise ne l'arbitre pas, et elle a lieu. Deux humains qui prennent la parole
  pendant le même tick : le premier traité ouvre sa locution ; le second
  attend la frontière suivante, la frontière 1 de cette locution, et la
  coupe (spec II.5).
- **Texte humain** (`LOCUTION`). Recevable du locuteur : il prolonge sa
  locution. D'un humain privé de la parole par une coupure que le
  présent n'a pas dépassée : recevable, le texte est gardé (4.1, 4.4).
  Sinon irrecevable (`not_speaking`) : c'est une situation normale — un
  humain qui a perdu la parole peut encore taper (spec II.1).
- **Fin de parole humaine** (`stop_speaking`, `start_silence`). Ce n'est
  pas une coupure au présent : la locution se termine à la fin du texte
  transmis — sans texte s'il n'a rien transmis. La fin est inscrite
  aussitôt ; le silence suivant est créé par la partie spéculative quand
  l'anticipation atteint la fin de la locution (4.3), en avant du présent
  si la diffusion n'est pas terminée. C'est une fin naturelle, qui passe
  après toute coupure : une coupure qui tombe à sa frontière avant
  qu'elle soit diffusée la remplace (4.4), une prise de parole de son
  auteur l'annule (ci-dessus). Gardée comme le texte derrière une coupure
  que le présent n'a pas dépassée ; irrecevable de qui n'a pas la parole.
- **Gestes humains** (main, demande d'aparté, spec II.1). Un geste se
  valide contre l'état déclaré (`gesture_invalid_reason`) et le modifie ;
  la mise en conformité (4.4), à la fin du traitement de la frontière,
  inscrit l'état déclaré à la première frontière permise à partir du présent : au
  présent, ou à la frontière entre mots suivante si le présent est au
  milieu d'un mot. Pour un humain gelé, l'inscription attend la première
  frontière où il ne l'est plus — la mise en conformité saute les absents
  (4.4) : la frontière 1 du silence qui suit la fin de l'aparté ou son
  ajout, si le transcript la porte déjà, sinon la coupure qui y mènera ;
  le geste est recevable, et achevé quand le présent atteint son
  annotation, après l'aparté. Cette frontière se lit sur le transcript tel
  qu'il est : la fin d'une locution déjà coupée par anticipation en est
  une. Si l'état déclaré y est déjà inscrit — lever puis baisser la main
  pendant le même tick —, rien n'est fait : un geste qui n'inscrit rien
  ne remet rien en cause (spec I.3).
- **Attente indéfinie.** Si le présent atteint la fin du transcript sans
  suite possible (la politique d'anticipation ne prolonge plus le silence),
  le moteur attend — c'est un comportement de robustesse, pas un
  comportement attendu.

## 4.3 Partie spéculative

- **Lots.** Un lot porte sur les frontières `]start, end]` d'un événement,
  avec `end − start = M`, moins si le contenu connu s'arrête avant ; il ne
  chevauche jamais deux événements. Les lots d'un événement sont posés
  **un après l'autre** : un participant LLM n'a jamais plus d'une demande
  en cours. Sont interrogés tous les participants LLM non gelés qui voient
  l'événement — le locuteur compris. Le tick d'ouverture fait partie du
  premier lot (spec III.2). Sans participant à interroger, ou sur un
  événement d'aparté, le marqueur passe à la fin de l'événement.
- **Règlement d'un lot** : quand tous les participants interrogés ont
  répondu. Sans action valide, le marqueur d'anticipation avance à la fin
  du lot ; avec une action, les actions sont matérialisées (4.4) et le
  marqueur est placé à leur frontière : le lot est réglé jusque-là.
- **Coupure et demandes en cours.** Une coupure au marqueur m annule la
  génération en cours — la suite d'une locution voit tout ce qui la
  précède. Le lot en cours est annulé s'il commence à m ou après ; s'il
  contient m, il est **raccourci** à m (spec III.2, option) : ses réponses
  restent valables jusqu'à m, celles au-delà sont caduques et ignorées sans
  avertissement ; s'il s'arrête avant m, il est gardé. Une réponse à une
  demande annulée est ignorée (numéro de demande).
- **Production de la suite.** Quand le marqueur d'anticipation atteint la
  fin du transcript, la partie spéculative produit la suite si elle est
  permise et si l'`AnticipationPolicy` le demande :
  - la locution d'un LLM, ouverte et sans texte : `generate()` pour son
    premier segment (sans attendre la politique) ; un premier segment vide
    et final achève la locution sans texte ;
  - après un silence : `extend_silence(X)` ;
  - après une locution terminée par son locuteur (`stop_speaking` humain,
    segment final, `start_silence`) : un silence de X ticks ;
  - après une locution LLM non terminée : `generate()` pour le segment
    suivant ;
  - après une locution humaine non terminée : rien, on attend le texte.

  Une demande de génération part après les autres ordres du même
  mouvement : un LLM traite ses demandes l'une après l'autre, et la
  demande sur l'ouverture de sa locution, qui règle la frontière 1, ne
  doit pas attendre derrière sa génération — un humain pourrait sinon le
  couper avant son premier mot qu'après l'avoir attendu (moteur-cas, cas
  12). Une génération annulée dans le mouvement qui l'a demandée n'est
  jamais envoyée.

  Le silence qui suit un événement d'aparté n'est pas produit ici : il
  est créé avec l'événement (4.4), c'est la structure de l'aparté, pas de
  l'anticipation.
- **X est un multiple de M**, pour que les lots d'un silence soient
  complets ; le tick d'ouverture fait partie du premier lot (spec III.2),
  qui compte donc un tick de silence de moins.
- **Pendant l'attente du texte d'un humain**, l'anticipation s'arrête à la
  fin de sa locution — d'abord son seul tick d'ouverture : elle a besoin
  du contenu, qui est justement ce qu'on attend.

## 4.4 Actions

**Validation.** Une action LLM est validée contre l'état **à sa frontière**
(`state_at`) et le tableau de la spec I.7 (`invalid_reason`) : rôle, état
de main et de demande d'aparté, axe aparté, type de frontière (famille
restreinte pour une action discrète, c'est-à-dire une insertion) ; un
`stop_speaking` proposé par un LLM est invalide (3.5). Une action LLM
invalide est un
défaut du participant : elle est ignorée et journalisée (warning), et les
autres actions de la réponse sont examinées. Un geste humain est validé
contre l'état déclaré (4.2).

**Arbitrage au règlement d'un lot.** Parmi les actions LLM valides du lot,
la frontière la plus précoce l'emporte ; les actions ultérieures sont
jetées. À cette frontière (spec I.6) : toutes les actions d'insertion sont
gardées ; parmi les actions de coupure, la plus prioritaire est retenue
— une action d'aparté, puis `take_floor`, puis `start_silence` —, et
l'`ArbitrationPolicy` départage les actions de même priorité.

**La fin déjà inscrite à une frontière.** Quand un événement est déjà
terminé, la frontière qui le termine porte sa **fin inscrite** : la fin
de l'événement (sa cause, son auteur) et l'événement qu'elle ouvre (spec
I.2) — la locution du preneur, l'événement d'aparté et sa charge utile,
le silence qui suit une fin naturelle. Elle a été inscrite par
anticipation — une coupure LLM d'un lot réglé, la fin de parole d'un
humain — ou par une coupure humaine, et reste révocable tant qu'elle
n'est pas diffusée. Une action qui arrive plus tard à cette même
frontière — un geste humain, une coupure humaine, la réponse d'un lot —
est une action de la même frontière (spec I.3) : une insertion laisse la
fin inscrite en place ; une coupure est arbitrée contre elle (spec I.6) :
toute coupure l'emporte sur une fin naturelle (`stop_speaking`, ou
`start_silence` d'un humain) pas encore diffusée (spec I.2) ; une coupure
humaine l'emporte sur une coupure LLM de priorité égale ou inférieure,
et laisse la place à une coupure LLM plus prioritaire en attendant la
frontière suivante (4.2). Deux coupures de même origine ne se
rencontrent jamais à une même frontière : un lot n'est réglé qu'une
fois, et une coupure humaine clôt sa frontière (4.2).

**Matérialiser des actions à une frontière** (`_act(frontière,
insertions, coupure)`). Toutes les actions passent par cette même
procédure : celles d'un lot réglé, une coupure humaine, la mise en
conformité des gestes. Le transcript ne s'écrit qu'à sa fin (spec I.3) :
pour inscrire quoi que ce soit à une frontière f, le moteur tronque tout
ce qui suit f, inscrit ce qui se passe à f, puis remet ce qui ne devait
pas être jeté. Par exemple, Alice a transmis « Bonjour, comment
allez-vous ? » et Zorro lève la main à la frontière 7, après
« comment » : le moteur note la fin du texte d'Alice (« allez-vous ? »),
tronque à 7, inscrit la main levée de Zorro, puis remet la fin du texte
telle quelle. Les LLM reçoivent la troncature puis la remise ; les
humains, à qui rien au-delà du présent n'a été diffusé, voient seulement
la main levée, à son tour. Si Zorro prend la parole à 7, la fin du
texte d'Alice est gardée de côté — elle reviendrait si la coupure de
Zorro était jetée avant que le présent l'atteigne —, et la locution
d'Alice reçoit sa fin avant que celle de Zorro s'ouvre.

Les étapes, dans l'ordre :

1. **Ce qui est noté** avant la troncature : la fin inscrite à la
   frontière, s'il y en a une ; la fin du texte humain au-delà de la
   frontière, qu'une insertion ne jette pas (spec I.3) ; avec une coupure
   qui prive un humain de la parole, à une frontière que le présent n'a
   pas dépassée, ce même texte est **gardé** (4.1), avec les morceaux et
   la fin de parole qui arriveront jusqu'à ce que la coupure soit
   diffusée.
2. **Troncature** (`_cut`) — `delete_after(frontière)` (`TRUNCATE` aux
   copies LLM), demandes annulées ou raccourcies (4.3), marqueur
   d'anticipation ramené au plus tard à la frontière. Les coupures
   anticipées au-delà de la frontière sont jetées avec ce qu'elles
   ouvraient : la parole revient d'elle-même à celui qui l'avait (4.1).
   Une locution LLM dont le texte est tronqué n'est plus terminée : sa
   suite sera générée.
3. **Mise en conformité avec l'état déclaré** (`_conform`, spec II.1) —
   pour chaque humain et chaque axe qui diffère entre l'état déclaré et
   l'état à la fin du transcript : si l'annotation qui a basculé l'axe est
   à la dernière frontière et que le présent ne l'a pas atteinte, elle est
   retirée (`remove_annotation`) ; sinon l'annotation qui rétablit l'axe
   est inscrite. Ainsi une inscription jetée par une coupure est refaite à
   la frontière de la coupure, et un geste annulé avant d'avoir été
   diffusé ne laisse pas de trace. Les humains gelés à la fin du
   transcript sont sautés : leur état déclaré est inscrit à l'ouverture
   du silence qui suit l'événement d'aparté qui les dégèle — fin ou
   ajout —, où la mise en conformité est refaite (`_open_aside_silence`).
4. **Insertions LLM** — une annotation par action d'insertion retenue.
5. **Remise de ce que la troncature a jeté à tort, ou coupure.** La
   troncature de l'étape 2 jette tout ce qui suit la frontière, y
   compris ce que l'action ne remet pas en cause (spec I.3) : une
   insertion ne jette ni le texte d'un humain, ni la fin d'un événement
   déjà inscrite à cette frontière. Le moteur le remet.
   - **Sans coupure**, il remet ce qui a été noté à l'étape 1 :
     - la fin inscrite à la frontière, s'il y en a une — la fin, puis
       l'événement qu'elle ouvre : la locution du preneur, rouverte
       vide (un LLM la régénère, l'annotation désormais dans son
       contexte, spec III.1 ; un humain y retrouve son texte),
       l'événement d'aparté et son silence, ou le silence d'une fin
       naturelle. Exemple : Zorro a pris la parole à 7, par anticipation ;
       Benjamin lève la main à 7 ; la troncature à 7 a jeté la locution
       de Zorro, qui est rouverte et régénérée ;
     - sinon, la fin du texte humain au-delà de la frontière, telle
       quelle (contenu canonique, ni re-normalisé ni re-découpé) — c'est
       l'exemple de la main levée de Zorro ci-dessus. Si la troncature a
       jeté une coupure anticipée qui privait cet humain de la parole, ce
       qui était gardé derrière elle suit — ses morceaux, puis sa fin de
       parole. Exemple : Zorro a coupé Alice à 7, par anticipation ;
       Benjamin lève la main à 4 ; la troncature à 4 jette la coupure de
       Zorro ; le texte d'Alice de 4 à 7 est remis, puis ce qui était
       gardé au-delà de 7 : Alice a toujours la parole.
   - **Avec une coupure**, celle-ci l'emporte toujours sur la fin
     inscrite notée : une fin naturelle cède à toute coupure, une coupure
     humaine face à une coupure LLM plus prioritaire a été reportée avant
     (4.2), et deux coupures de même origine ne se rencontrent pas. La
     coupure a lieu, en deux temps :
     - elle donne sa fin à l'événement qu'elle termine : la cause est
       la coupure (`take_floor`, `start_silence`, une action d'aparté),
       l'auteur celui qui coupe. Si cet événement portait déjà une fin
       naturelle pas encore diffusée — Alice avait terminé sa locution —,
       celle-ci est d'abord retirée (`remove_end`) : un événement n'a
       qu'une fin ;
     - elle ouvre l'événement qui suit, selon sa nature : pour
       `take_floor`, la locution du preneur, ouverte et vide (un LLM est
       aussitôt prié de la remplir, `generate()` ; un humain la voit
       s'ouvrir dans sa copie) ; pour `start_silence`, un silence ; pour
       une action d'aparté, l'événement d'aparté et le silence qui le
       suit, créés ensemble.

Une action d'insertion LLM sur une locution LLM tronque son texte au-delà
de l'annotation : la suite est régénérée. Sur un silence, le silence se
poursuit (la production le prolonge). La prise de parole n'implique
aucune annotation : la locution coupée porte sa fin (`TAKE_FLOOR` et son
auteur).

**Actions d'aparté** (`aside_start`, `aside_add`, `aside_remove`,
`aside_end` ; MJ seulement, spec I.8). Ce sont des coupures, avec leur
charge utile (les participants de l'aparté, le participant ajouté ou
retiré), validées contre l'état à leur frontière (2.6). Effet : comme
toute coupure — troncature, mise en conformité —, puis l'événement
d'aparté, instantané et visible de tous, et le silence qui le suit, créé
avec lui (spec I.8 : un aparté commence sans locuteur, et à sa fin
personne n'a la parole) : visible des membres pendant l'aparté, de tous
après sa fin. Leurs ticks d'ouverture sont diffusés dans le même
mouvement que la fin de l'événement coupé (4.2). Un MJ humain agit au
présent, comme pour prendre la parole ; un MJ LLM, à la frontière de son
choix, même au milieu d'un mot (spec I.4). À une même frontière, une
action d'aparté est la coupure la plus prioritaire (spec I.6) : une prise
de parole ou une fin de locution lui cède — une prise de parole humaine
attend alors la frontière suivante, où elle est examinée à nouveau
(4.2). L'état des mains porté
par un ajout n'est transmis qu'au participant ajouté (3.2) ; celui porté
par la fin d'aparté, à tous.

## 4.5 Paramètres et politiques

- `EngineConfig(silence_block, lot_size)` — **X**, durée d'un bloc de
  silence en ticks (10 par défaut), et **M**, taille d'un lot (5 par
  défaut) ; X est un multiple de M.
- `PacingPolicy` — durée d'un tick de locution (2.8) ; `UniformPacing`
  par défaut.
- `AnticipationPolicy` (`policies.py`) — faut-il produire la suite
  (prolonger le silence, ouvrir un silence, générer le segment suivant) ?
  Réinterrogée à chaque pas du moteur ; par défaut `LeadAnticipation(2X)` :
  produire tant que l'anticipation a moins de 2X ticks d'avance sur le
  présent.
- `ArbitrationPolicy` — départage des actions de coupure de même nature à
  une même frontière ; consultée seulement entre plusieurs candidats ; par
  défaut `UniformArbitration(seed)`, tirage uniforme reproductible.
- `NumberConverter` — passé au `Transcript`.

## 4.6 Architecture : un moteur sans entrées-sorties, des pilotes

Le moteur est une **machine à états pure** : il n'attend jamais et
n'appelle jamais rien de bloquant. `start()` puis `handle(événement)`
renvoient des **ordres** (`signals.py`) :

- événements : `MessagesReceived` (requêtes des participants réactifs
  reçues depuis le dernier relevé, mises en file et traitées à la
  frontière du présent, 4.2), `AskAnswered` et `SegmentGenerated` (réponse à la
  demande n° k), `WaitElapsed` (fin d'une attente de rythme) ;
- ordres : `SendToReactive` (opération ou réponse à une requête, sur un
  relais),
  `ApplyToSpeculative` (opération à une copie LLM), `Ask` et `Generate`
  (poser la demande n° k), `Cancel` (annuler la demande n° k), `Wait`
  (attendre une durée).

Après chaque événement, le moteur fait avancer ses deux parties tant
qu'elles progressent : la partie spéculative d'abord (poser un lot,
franchir la fin d'un événement, produire la suite), puis le traitement
des requêtes en file si la frontière du présent est résolue (4.2), puis
la diffusion. C'est un seul **mouvement** : aucun autre événement n'est
traité pendant qu'il dure.

Un **pilote** exécute ces ordres et rapporte les événements. Ses
participants sont exactement ceux du moteur (`reactive_ids`,
`speculative_ids`) : un écart est refusé à sa construction.

- le **pilote en temps virtuel** (`VirtualPilot`, `virtual_pilot.py`) —
  horloge simulée, latences des LLM scriptées, aucune attente réelle :
  déroulés reproductibles à l'octet, pour les tests et les démos. Chaque
  participant LLM a sa file, traitée dans l'ordre ; une demande annulée
  qui n'a pas commencé est retirée de la file. En mode parallèle
  (`parallel=True`), les files avancent en même temps, chacune dans son fil,
  et les réponses sont rapportées dans l'ordre des files : même déroulé
  qu'en séquentiel, pourvu que les participants ne partagent pas d'état
  modifiable (un cache, un générateur aléatoire commun), mais de vrais LLM
  sont interrogés ensemble. Le temps de
  calcul ne compte pas dans le temps virtuel : la partie avance au plus vite
  (régime sans humain). `run(until, stop)` consulte `stop` avant chaque
  nouvel instant et s'arrête plus tôt s'il répond oui (une borne en temps
  réel, 9.1) : l'instant en cours est traité en entier — réponses remises,
  opérations appliquées aux copies, comme à la fin d'un `run` —, l'horloge
  y reste, et la suite reprend là, au même déroulé ;
- le **pilote temps réel** (`RealTimePilot`, `realtime_pilot.py`) —
  attentes réelles. Le moteur n'est touché que par le fil qui appelle
  `run` ; les autres fils lui rapportent par une file :
  - une **file par participant LLM**, traitée dans l'ordre par un fil :
    les opérations, puis les demandes ; la copie d'un participant est
    ainsi toujours à jour quand une demande lui est posée ; annuler une
    demande consiste à la retirer de la file si elle n'a pas commencé, à
    l'interrompre sinon (7.6) ;
  - un **fil lecteur par relais réactif**, qui rapporte les messages du
    participant par lots.

  Une attente de rythme est datée de l'échéance de l'attente précédente,
  non de son traitement : un léger retard du pilote ne s'accumule pas sur
  la diffusion. Le rattrapage est borné : si l'échéance est déjà passée
  quand l'attente est programmée (plus d'un tick de retard), elle repart
  de l'instant présent, sans rafale de ticks. Un LLM lent, lui, ne
  provoque aucun rattrapage : la diffusion attend l'anticipation (4.1),
  et reprend à l'arrivée de la réponse. Une exception d'un participant ou du
  moteur arrête le pilote et est relevée par `run` ; `stop()` l'arrête
  depuis n'importe quel fil. À l'arrêt, les demandes en cours sont
  annulées : la fin de la partie n'attend pas une génération. Un pilote ne
  joue qu'une fois : les demandes encore en file à l'arrêt sont perdues.
  C'est la couche d'asynchronisme du moteur : les méthodes du
  participant restent synchrones (3.5). Un participant réactif scripté se
  joue en temps réel dans son propre fil (`ScriptedReactiveParticipant.run`).

Le moteur journalise en warning les anomalies (action LLM invalide,
message d'un participant inconnu), en info les requêtes humaines
irrecevables, qu'il signale aussi à l'interface (3.4).

## 4.7 Reprise d'une partie

Une partie sauvegardée reprend avec son transcript tel quel, les pensées
des participants LLM, et une nouvelle session (spec, annexe C). Le moteur ne
repart pas de son état interne, mais du transcript : il porte tout ce qui
compte pour la suite — mains levées, demandes d'aparté, aparté en cours.

- **Le passé.** `Engine(…, past=cœur, present=marqueur)` : `start()`
  charge le passé (`Transcript.load`, une copie) au lieu d'ouvrir la
  partie. Il finit par une locution ou un silence en cours ; sinon,
  `ValueError`. Le présent est au marqueur donné, dans le dernier
  événement — ce qui le suit est du futur anticipé : la fin du mot en
  cours —, ou à la fin du passé ; aucune demande n'est en cours.
- **Les copies.** Chaque participant reçoit l'histoire qu'il voit
  (`history_operations`, 3.2), avant tout le reste : un humain jusqu'au
  présent, par des messages `OPERATION` numérotés depuis 1 (nouvelle
  session) — la suite lui sera diffusée tick par tick ; un LLM futur
  anticipé compris, par `ApplyToSpeculative`.
- **L'état déclaré d'un humain** (II.1) est celui que le transcript
  inscrit : une main levée dans le passé peut être baissée.
- **La dernière frontière n'est pas réglée** : le marqueur d'anticipation
  est un tick avant le présent (permis, 4.1). Le premier lot demande donc
  aux LLM ce qu'ils font à cette frontière, et les requêtes humaines qui
  s'y présentent attendent leurs réponses (spec III.2).
- **La suite.** La partie continue par le chemin ordinaire (`_produce`) :
  le LLM qui parlait demande son segment suivant, une fois ce lot réglé —
  sa génération repart du texte inscrit (7.4) ; un humain qui parlait
  poursuit sa locution ; un silence se prolonge.
- **Reprendre à une frontière** d'une partie enregistrée :
  `TranscriptCore.rewind_to(marqueur)` ramène le cœur à l'instant d'une
  décision à cette frontière — sans ce qui la suit ni ce qui s'y joue
  (annotations qui la ferment, fin de l'événement), qu'une décision à
  cette frontière ne voit pas (spec III.2) : le dernier événement reste
  ouvert, et ce qui s'y jouait est rejoué.
- **Les pensées** d'un participant LLM sont reprises
  (`LlmParticipant.restore_thoughts`) : le texte de chaque tick,
  retokenisé seul. Une pensée du silence de la frontière de reprise y est
  repliée comme par une troncature : ses ticks jusqu'à la frontière et la
  fin du mot où elle tombe ; elle est à finir si elle est coupée, ou si
  elle s'arrêtait à la frontière même (fin du silence, « arrêter de
  penser » : des actions à rejouer). Les pensées ne prennent place qu'au
  premier appel du moteur (ou d'un diagnostic) : la copie se construit
  d'abord, et les annotations de son histoire replieraient des pensées
  déjà là. Limite : une opération qui arriverait après l'histoire mais
  avant ce premier appel (un `Ask` annulé avant de commencer, en temps
  réel) ne les toucherait pas.
- **Au milieu d'un mot** d'une locution (spec I.4 : un morceau ne finit pas
  sur un mot incomplet), la reprise garde la fin de ce mot, et elle seule,
  comme futur anticipé (décision de Benjamin du 28 novembre) : une décision
  à la frontière ne voit de toute façon que ce qui la précède ; les mots
  suivants sont à rejouer. La suite de la locution repart de la fin du
  mot, avec l'espace de tête ordinaire. La fin du mot vient du transcript
  enregistré, écrit jusqu'à la fin du mot où tombe le présent ; d'une
  locution coupée — à la frontière ou plus loin dans le même mot —, du
  dernier segment que son locuteur, un LLM, avait généré avant la coupure :
  son texte recanonisé à la suite de ce qui le précédait (`canonical_part`)
  et confronté à ce qui est inscrit. Le texte d'un humain coupé, lui,
  n'est pas connu : son mot reste inachevé (journalisé). Les pensées sont
  repliées de même, à la fin du mot (ci-dessus).

# 5. Organisation du code

- `jidar.transcript` — `model/` (`entities.py`, `core.py`, `transcript.py`),
  `cut_points.py`, `vowel_sounds.py`, `normalization.py`, `pacing.py`,
  `presentation.py`.
- `jidar.protocol` — ce que le moteur et les participants s'échangent
  (3) : `action.py` (le catalogue), `operation.py` (les opérations de
  copie), `reactive.py` (les messages de la voie réactive), `sequence.py`
  (la numérotation des messages et leur remise dans l'ordre, spec II.5),
  `relay.py` (le relais et sa file, `BatchQueue`), `speculative.py` (le
  protocole de la voie spéculative, `LlmSegment`, `Interruption`),
  `history.py` (l'histoire d'une partie en opérations, pour la reprendre,
  4.7).
- `jidar.participants` — ceux qui jouent : `scripted_human.py` et
  `scripted_llm.py` (les doubles scriptés, 3.6), `llm/` (`actions.py`,
  `prompt.py`, `sheet.py`, `participant.py`, 7).
- `jidar.inference` — `service.py` (l'interface du service d'inférence),
  `fake.py` (son double déterministe), `sglang.py` (l'adaptateur SGLang), 7.
- `jidar.recording` — l'enregistrement d'une partie pour la visionneuse
  (8).
- `jidar.table` — une table entièrement LLM jouée en temps virtuel, bornée
  en temps réel (9.1).
- `jidar.optimisation` — l'optimisation des réglages de jeu par le modèle
  (9) : `criteres.py`, `cadre.py`, `candidat.py`, `chat.py`, `juge.py`,
  `selection.py`, `evaluation.py`, `generateur.py`, `boucle.py`.
- `jidar.engine` — `engine.py` (le moteur), `actions.py` (règles des
  actions et des gestes), `requests.py` (le suivi des requêtes humaines
  et de leurs réponses, spec II.5), `writer.py` (l'écrivain et la
  diffusion tick par tick), `policies.py`, `signals.py` (événements et
  ordres),
  `jobs.py` (le travail d'un participant LLM, commun aux pilotes),
  `virtual_pilot.py`, `realtime_pilot.py` (4) ; les pilotes sont exportés
  par `jidar.engine`.
- `data/` — les données hors du code (7.5) : fiches des modèles
  (`modeles/`), consignes (`consignes/`), profils (`profils.md`),
  scénarios (`scenarios/`, provisoirement donnés au MJ LLM avec son
  profil).
- `demos/` — `demo_transcript.py` (le transcript), `demo_speculation.py`
  et `demo_exchange.py` (le moteur en temps virtuel), `demo_engine.py` (une
  scène en temps réel), `demo_llm.py` (des LLM réels sur SGLang),
  `visionneuse.html` (une partie enregistrée, revue frontière par frontière,
  8).
- `exps/` — les expériences, une par dossier avec son README, et le relais
  qui les lance depuis la machine du serveur (`relai.py`).
- `tests/` — un dossier par paquet ; les tests du moteur sont rangés par
  thème, `test_exps.py` fait tourner sur le double du service les scripts
  d'expérience qui construisent des questions.

# 6. Écarts connus avec le code

À résorber ; chaque point disparaît de cette liste quand le code est
aligné.

- **Participant LLM (section 7).** Codé, avec un manque : le pilotage des
  apartés n'est pas proposé au MJ LLM (7.4) ; les échéances du travail de
  fond attendent la phase 4b.
- **Documents.** Le transcript les porte (stockage à part, annotations
  d'octroi et de révocation, état des accès, rendu), mais le protocole ne
  permet pas de les piloter : reporté (spec annexe C). Ce support est
  provisoire et sera revu avec les décisions.
- **Conversion des nombres.** La spec (I.4) veut une conversion
  contextuellement correcte ; seul existe le convertisseur factice,
  chiffre à chiffre (2.3). Le convertisseur de production est prévu en
  phase 3 (`doc/plan.md`).

# 7. Participant LLM et service d'inférence (phase 4a)

Conception arrêtée avec Benjamin le 12 novembre 2026, codée le 13.
Attentes envers le service, format des prompts et choix provisoires :
`doc/service-llm.md`. Règle directrice : changer de modèle ou de serveur ne
touche ni au moteur, ni au participant LLM.

## 7.1 Trois couches

- **`LlmParticipant`** — implémente `SpeculativeParticipant` (3.5). Il tient
  sa copie, le profil du participant, la fiche du modèle et les réglages de
  jeu (7.5) et ses
  pensées ; il construit les questions, tire les actions (spec III.2) et
  découpe les segments.
- **`PromptBuilder`** — transforme copie, consignes, profil et tâche en
  tokens (forme A, 7.3).
- **`InferenceService`** — l'interface du serveur (7.2). **Une seule
  instance, partagée par tous les participants LLM** : c'est elle qui arbitre
  entre leurs requêtes (7.2, échéances) et qui porte le cache de
  tokenisation ; elle est appelée depuis plusieurs fils. Un adaptateur par
  serveur ; `SGLangService` d'abord, et `FakeInferenceService`, double
  déterministe pour les tests (probabilités et générations données par des
  fonctions du texte).

## 7.2 Le service : contextes, opérations, échéances, annulation

**Contexte.** L'objet central, dans l'esprit du `fork` de SGLang : un
préfixe de tokens identifié, qui ne fait que s'allonger.

- `service.context(tokens) -> Context`, `context.extend(tokens) -> Context`,
  `service.release(context)` quand il ne sert plus (après une
  reconstruction, par exemple).
- Plusieurs opérations sur un même contexte partagent son calcul : les fins
  d'un lot, les questions d'une reconstruction (phase 4b), une génération.
- L'adaptateur SGLang actuel est sans état : un contexte n'est qu'une liste
  de tokens, concaténée à chaque requête (le serveur retrouve le préfixe dans
  son cache). Un adaptateur à sessions (retour en arrière par `offset`, ou un
  autre serveur) pourra en faire une session côté serveur et n'envoyer que
  les tokens nouveaux, sans rien changer ailleurs.

**Opérations.** Synchrones (l'asynchronisme est l'affaire des pilotes, 4.6) ;
chacune reçoit un **jeton d'annulation** (`CancelToken`) : le participant en
crée un par demande du moteur et le passe à tous les appels qu'elle
déclenche (une demande peut en enchaîner plusieurs, 7.4).

- `tokenize(text) -> list[int]` — un morceau de texte, avec cache : un même
  texte n'est en principe tokenisé qu'une fois (deux appels simultanés
  peuvent le faire tokeniser chacun) ; `detokenize(tokens)`, pour les traces.
- `chat_skeleton(options, end_token, reply_suffix) -> ChatSkeleton` — les
  textes du gabarit de chat du modèle autour des messages, l'ouverture de la
  réponse prolongée de la suite que déclare la fiche, s'il y en a une (7.3).
  Établit aussi le token de fin de tour, d'après le gabarit ou le token que
  déclare la fiche (7.5) ; à appeler avant `generate`.
- `score(context, branches, candidates, deadline, token) -> list[dict]` —
  pour chaque fin (tokens ajoutés au contexte), la probabilité de chaque
  token candidat au premier token de réponse. Une seule requête au serveur
  pour toutes les fins.
- `generate(context, suffix, max_tokens, sampling, constraint, deadline,
  token) -> Generation` — le texte produit, ses tokens, et si le modèle a
  émis sa fin de tour. `sampling` dit comment tirer (température, top-k,
  top-p) ; `constraint`, parmi quoi (le jeu de caractères autorisé).
- `token.cancel()` — appelable depuis un autre fil : le service interrompt
  toutes les requêtes en cours attachées au jeton, les appels en cours
  reviennent aussitôt (`Cancelled`), et un appel fait ensuite avec ce jeton
  échoue de même. Les identifiants envoyés au serveur sont l'affaire de
  l'adaptateur.

**Échéance.** La priorité d'une requête est son échéance : le **premier
marqueur concerné par la réponse** — le début du lot interrogé, le début du
segment à générer. Les marqueurs se comparent directement (ordre
lexicographique ; copies denses, indices d'événements communs à tous) : le
plus petit est le plus urgent. Une requête interne au traitement d'un lot
(pensée, 7.4) prend l'échéance du lot. Le travail de fond aura aussi une
échéance, à définir en phase 4b ; en attendant, pas d'échéance signifie
« après tout le reste ».

La priorité choisit seulement **quelle requête est admise** quand le
serveur a de la place ; elle ne préempte jamais une requête en cours, ce qui
nuirait au débit sans gain de latence notable. SGLang : `--enable-priority-
scheduling --disable-priority-preemption --schedule-low-priority-values-
first`. L'adaptateur traduit l'échéance en entier qui conserve l'ordre :
indice d'événement fois 2^24, plus la frontière ; sans échéance, 2^62. SGLang
compare les priorités en entiers Python : pas de débordement, donc pas de
recentrage.

**Adaptateur SGLang.** API native : `/generate` avec `input_ids`,
`token_ids_logprob` (les candidats), une requête groupée pour les fins d'un
lot, `regex` pour la contrainte de caractères, un `rid` par requête pour
`/abort_request` — à appeler requête par requête : SGLang ignore un
identifiant qui n'est pas exact quand il n'a qu'un fil de tokenisation, et
une annulation arrivée avant sa requête ; l'adaptateur coupe donc aussi la
connexion (l'appel revient aussitôt) et renvoie l'annulation quelques fois.
`/tokenize` pour les morceaux et pour découvrir le gabarit (`check_skeleton`
vérifie que l'assemblage par morceaux redonne le rendu du serveur, prolongé
de la suite d'ouverture s'il y en a une, 7.3).

Connexions : une par requête, fermée par une réinitialisation
(`SO_LINGER` à zéro) une fois la réponse lue — les générations s'annulent
en coupant la leur. Une fermeture ordinaire laisse le port du client réservé
deux minutes (TIME_WAIT) : à plus d'une centaine de requêtes par seconde
pendant une partie enregistrée (surtout les détokenisations de
l'enregistrement), Windows n'en avait plus au bout d'une minute et demie, et
le relais de ports de Docker coupait les connexions (`ConnectionResetError`,
le serveur en pleine forme : les « morts du serveur » des essais
d'optimisation du 29 novembre). Une connexion gardée (keep-alive) éviterait
la réservation, mais le relais de Docker lui ajoute 44 ms par requête,
contre 1,4 ms pour une connexion neuve (`exps/limites_sglang/connexions.py`).

Fin de tour : le token de fin de tour est le seul token spécial du texte qui
suit une réponse dans le gabarit (`/detokenize` sans les tokens spéciaux
l'efface), ou celui que déclare la fiche. SGLang ne s'arrête de lui-même que
sur les tokens de fin du modèle (son `generation_config.json`), sans moyen de
les lire, et sous contrainte il interdit tout autre token spécial, même
ajouté comme arrêt à la requête. L'adaptateur vérifie donc, en découvrant le
gabarit, qu'une génération contrainte peut finir sur ce token (sa
probabilité, après une réponse complète, n'est pas nulle) ; sinon, il lève
une erreur qui dit quoi corriger côté serveur. Une génération finit son tour
si SGLang s'arrête sur un token de fin (`stop`), ou si son dernier token est
le token de fin de tour (une fin sur le dernier token permis peut être
rapportée en fin `length`).

Une réponse inattendue (lot incomplet, réponse qui n'est pas du JSON, champ
absent) lève `SGLangError`, sans rien corriger ; un serveur injoignable —
connexion refusée, ou coupée avant la réponse — lève `ServerUnreachable`, sa
sous-classe, pour que la boucle d'optimisation (9.5) sache s'arrêter.
L'URL est `http://hôte[:port]`, sans chemin. Priorités sans préemption,
annulation et fin de tour vérifiées sur la machine de Benjamin
(`exps/sglang_priorite/`, `exps/sglang_verifs/`).

## 7.3 Construction des prompts (forme A)

- **Messages** (`doc/service-llm.md`, § 3) : système = consignes génériques
  (fichier désigné par les réglages de jeu) ; utilisateur = profil du participant, la
  ligne « Transcript de la partie, jusqu'à l'instant présent : », le
  transcript, la balise de tâche ; assistant = pré-remplissage éventuel.
- **Gabarit découvert, pas réécrit.** Au démarrage, le service rend une
  conversation factice contenant des marqueurs (gabarit du modèle, options de
  la fiche : raisonnement désactivé) et la découpe autour d'eux : textes
  avant le système, entre système et utilisateur, entre utilisateur et
  assistant (ouverture de la réponse). L'ouverture est le prompt de
  génération, prolongé de la **suite d'ouverture** si la fiche en déclare une
  (7.5). Muse Glimmer n'a pas d'option pour désactiver le raisonnement : son
  prompt de génération s'arrête sur `<|start|>assistant`, et c'est devant une
  réponse écrite que le gabarit ajoute le destinataire ` to=user<|message|>`,
  qui fait répondre directement ; sa fiche déclare cette suite. Le service
  vérifie qu'elle est exactement ce que le gabarit écrit devant une réponse
  au-delà du prompt de génération, en texte et en tokens (le prompt de
  génération puis la suite, tokenisés à part, doivent redonner le début du
  rendu d'une réponse écrite, sans soudure à la jonction), sinon il lève une
  erreur. Sans suite
  (Gemma 4), l'ouverture est le prompt de génération, tel quel : la suite
  n'est pas déduite du gabarit, qui pourrait aussi bien ajouter devant une
  réponse écrite un bloc de pensée vide. Un gabarit qui refuse de rendre
  une conversation finie par une réponse (Mistral) la rend suivie d'un
  second message de l'utilisateur ; la fin de tour se lit alors dans les
  tokens, entre la réponse et ce message, sans l'ouverture du tour de
  l'utilisateur (la fin commune, en tokens, avec ce qui sépare système et
  utilisateur). Un serveur qui ne reconnaît pas un token spécial écrit en
  texte (Mistral : « </s> » se découpe en tokens ordinaires) : le service
  relève à la découverte les tokens spéciaux des rendus du gabarit, et les
  pose lui-même dans `tokenize`, en tokenisant le reste entre eux — un token
  spécial étant indivisible, c'est la tokenisation du texte entier.
- **Tokenisation par morceaux.** Règle : la tokenisation par morceaux
  reproduit celle que le tokeniseur aurait faite du texte en une fois. L'en-tête
  (textes du gabarit, consignes, profil, ligne d'introduction) et l'ouverture
  de la réponse sont tokenisés d'un bloc ; le transcript et les balises, **mot
  par mot** ; puis les listes sont mises bout à bout. Le découpage d'un
  événement ne change pas quand il s'allonge : le début du prompt est stable
  par construction, et seuls les mots nouveaux sont tokenisés. Seuls l'espace
  et le saut de ligne séparent les mots (pas les espaces insécables, spec I.4).
  Les tokens de chaque événement rendu sont gardés tant que l'événement ne
  change pas : le participant les oublie pour les événements que ses
  opérations de copie touchent.

  Où va le saut de ligne dépend du tokeniseur, d'où le réglage `saut_de_ligne`
  de la fiche (7.5) :
  - `debut` (Gemma 4) : un mot porte les blancs qui le **précèdent**, sauts de
    ligne compris. Les sauts de ligne qui finissent l'en-tête sont donc
    tokenisés avec le premier mot du transcript (le transcript rendu commence
    par eux), et ceux qui finissent l'ouverture de la réponse, avec le premier
    mot du pré-remplissage.
  - `fin` (Muse Glimmer) : un mot porte les espaces qui le précèdent et les
    sauts de ligne qui le **suivent** (des espaces suivies de sauts de ligne
    forment un mot, comme le token `' \n'`) ; le tokeniseur soude en effet le
    saut de ligne à la ponctuation qui précède (`' ?\n'`, `']\n'`, `'.\n\n'`,
    `exps/tokenisation/`). Le dernier mot d'un événement porte donc le
    séparateur qui le suit, et les sauts de ligne qui ouvrent la balise de
    tâche ou l'ouverture de la réponse vont au mot qui précède. Prix : quand
    une ligne s'ouvre après lui, le dernier mot du transcript est retokenisé.

  Les pensées sont rendues d'après leur texte (les tokens générés,
  détokenisés ; le saut de ligne qui finit une pensée n'en fait pas partie),
  retokenisé mot par
  mot comme le reste : les tokens générés ne sont pas repris tels quels, pour
  que la règle reste vraie. Une frontière de tick ne tombe jamais au milieu
  d'un caractère (les tokens d'un même caractère font un seul tick, 7.4) ; une
  portion de pensée (jusqu'à une frontière) ne finit pas par des espaces :
  elles vont à la portion suivante, au mot qui les suit, comme le tokeniseur
  les place.
- **Transcript** : rendu de la copie (2.9) jusqu'à un marqueur, plus les
  pensées du participant à leur place (spec III.4) : le silence est figé à
  son début, la ligne `[Yoko - pensée]` porte le texte de la pensée (un token
  généré par tick, retokenisé avec le reste), les annotations perçues s'y
  insèrent à la fin du mot où elles tombent (7.4), et le silence reprend
  après une pensée finie.
- **Lot** : chaque fin est construite en entier ; le tronc est leur plus
  long préfixe commun, qui s'arrête donc à la **dernière frontière entre
  mots avant le début du lot** : un mot coupé au début du lot est tokenisé
  entier avec chaque fin. La fin k : le texte jusqu'à la frontière k (sans
  les annotations de cette frontière, 3.5), un retour à
  la ligne, puis `<agir> {nom}, à cet instant ({état}) :`, la liste numérotée
  des actions possibles à cette frontière (spec I.7) et « Réponds par un
  seul chiffre. » (forme `liste_etat` ; l'autre forme, et les libellés, selon
  les réglages de jeu).
  L'état dit qui parle, si c'est en plein mot, ou depuis combien de temps
  dure le silence (« silence depuis 2,3 s »).
- **Génération** : le transcript finit par la locution (ou la pensée) en
  cours, au moins son en-tête `[{nom} parle]`, suivie du marqueur
  `<ta parole>` (`<ta pensée>`) ; puis la balise `<parler> {nom}` (ou
  `<penser> {nom}`). La réponse est pré-remplie avec les derniers mots ou
  balises du transcript (douze, réglages de jeu), à travers les lignes, retours à la
  ligne gardés. Elle commence par un mot et finit à la fin du transcript, sans
  espace finale (les tokens portent l'espace qui les précède). Une parole
  générée — parole ou pensée — commence obligatoirement par une espace
  quand la génération part de ce prompt (contrainte `( {jeu de caractères})?`) :
  elle ne peut pas prolonger le dernier mot (« chat » → « chaton »), puisque
  ce qui est repris d'une génération s'arrête toujours à une fin de mot ; la
  suite d'une génération continue la précédente, en plein mot s'il le faut
  (7.4).

## 7.4 Le participant LLM

**`ask(event_index, start, end)`** — résout le lot entier avant de
répondre :

1. construire le tronc et une fin par frontière de `]start, end]` ;
2. `score` avec tous les chiffres pour candidats ; garder les
   probabilités des numéros des actions possibles, telles quelles : la
   masse tombée ailleurs revient à « ne rien faire » (spec III.2), et sert
   d'indicateur de diagnostic ;
3. corriger la fréquence de chaque action (spec III.2) : p'(a) =
   1 − (1 − p(a))^k pour chaque action autre que « ne rien faire », k étant
   l'exposant de sa situation dans les réglages de jeu (`exponent_key` :
   `parole_silence` ou `parole_coupe` pour prendre la parole, le nom de
   l'action pour les autres) ; « ne rien faire » prend le reste
   (`LlmParticipant.correct`, `corrected`). Puis tirer frontière par
   frontière, dans l'ordre ;
4. à la première action tirée :
   - une action du catalogue (I.7) : la renvoyer (`Interruption`) ; le lot
     s'arrête là ;
   - **commencer à penser** (silence) : la pensée commence aussitôt ; le
     participant génère de quoi couvrir les ticks restants du lot (spec
     III.4), puis se réinterroge sur la suite du lot, la pensée désormais
     dans son contexte ; pendant la pensée, les actions possibles
     comprennent « arrêter de penser » ;
   - **arrêter de penser** : de même, il se réinterroge sur la suite du lot,
     où il ne pense plus ; les tokens de pensée déjà générés au-delà sont
     jetés.

   Pendant une pensée, chaque lot commence par prolonger la pensée jusqu'à
   sa fin, si ce qui en est déjà généré ne la couvre pas, pour que chaque fin
   la contienne jusqu'à sa frontière (génération continue, ci-dessous). Elle
   compte un tick par token généré, les tokens d'un même caractère ensemble
   (`TokenTexts.ticks`) ; ce qui dépasse la fin du lot est à venir, jamais vu
   avant sa frontière. La pensée s'arrête d'elle-même quand son flux finit :
   fin de tour, génération écourtée, saut de ligne — qui n'en fait pas partie :
   le token qui le porte est remplacé par la tokenisation de ce qui le précède
   (« .\n » devient « . », un « \n » seul disparaît), si bien que la pensée a
   les mêmes ticks quel que soit le tokeniseur —, ou faute de fin de mot dans
   la réserve ; une pensée sans texte (ou de blancs
   seuls) est retirée.

   Penser et arrêter de penser n'existent que pour lui : le moteur ne les
   voit jamais (spec III.4). Il ne répond au moteur qu'une fois le lot
   entièrement résolu, toutes ses requêtes internes portant l'échéance du
   lot.

**Génération continue** (`stream.py`, spec III.1, III.4). Une locution, une
pensée ont chacune leur **flux** : le prompt de départ P0, les tokens bruts
générés depuis, et combien en sont repris. Chaque génération demande N
tokens (P pour une pensée, réglages de jeu) à la suite de P0 **et de tous les tokens
bruts**, tels quels : le modèle répond comme d'un seul tenant, et le cache
du serveur sert à plein. On reprend jusqu'à la dernière frontière entre mots
(un blanc finit un token ou commence le suivant) ; le mot qui suit attend en
réserve, et la génération suivante le prolonge — un mot long n'est jamais
régénéré. Sans fin de mot, on prolonge encore, jusqu'à R × N tokens en
réserve (`facteur_reserve`) — ou autant de blancs repris dans un même appel
—, puis la locution ou la pensée s'arrête.
Une génération nouvelle (P0 seul) commence par une espace (contrainte
`( {jeu})?`) : elle ne peut pas prolonger le dernier mot du prompt ; une
continuation ne prend que le jeu de caractères. Une génération plus courte
que demandée finit le flux. La grammaire repart de zéro à chaque
génération : la continuation n'équivaut à une génération d'un seul tenant
que parce que la contrainte est une étoile sur une classe de caractères — et
une génération ne peut pas commencer par les octets qui complètent un
caractère entamé (`exps/tokenisation/`, travail 302). Les tokens d'un
caractère inachevé au bout d'une génération sont donc retirés, et la
suivante commence obligatoirement par un caractère de leur **famille** : les
caractères permis dont la tokenisation commence par ces tokens
(`TokenTexts.family` ; l'espace fine U+202F chez Gemma). Le choix déjà tiré
est gardé, dans le jeu de la fiche ; cette génération demande au moins 4
tokens, pour écrire le caractère entier. Sans famille (aucun candidat, ou un
jeu trop large pour les essayer : avertissement), le caractère est régénéré
librement. Les candidats (les caractères permis écrits en plusieurs tokens)
se calculent à la construction du participant, hors de l'échéance d'un lot.
Un flux fini sur un caractère inachevé le perd : il ne sera pas prolongé. Les tokens bruts sont la seule exception à la
règle de tokenisation (7.3) : ils sont la réponse même du modèle ; P0, et
tout ce qui est repris puis inscrit, la suivent.

Un flux ne vaut que tant que le contexte n'a pas changé. Le participant tient
une **version** de sa copie : toute opération reçue la change, sauf celles
qui ne changent rien à son contexte — le texte de sa propre locution ouverte
qui s'inscrit (sous quelque forme que ce soit), le silence qui se prolonge,
une annotation qu'il ne perçoit pas, ajoutée ou retirée. C'est une liste
blanche : une opération inconnue invalide les flux, au pire un mot est
régénéré pour rien. Un flux note la version pour laquelle il vaut (celle de
l'entrée de la génération qui a rendu le dernier segment de la locution,
celle où la pensée a construit son P0) ; si elle a changé, la génération
repart d'un P0 nouveau, sur le texte tel qu'inscrit. Le flux de la locution
suppose aussi que son dernier segment s'est inscrit dans la copie (une
opération `EXTEND_LOCUTION` depuis) : un segment rendu puis ignoré par le
moteur ne laisse pas la génération continuer sur des mots non écrits. Le flux d'une pensée ne vaut en outre que jusqu'à la
première annotation perçue plus loin dans le silence que son prompt de
départ (`Stream.horizon`) : arrivée là, la pensée est coupée à la fin du mot
et repart, l'annotation au prompt.

**`generate()`** — prolonge le flux de la locution jusqu'à une fin de mot
et rend ce qu'il en reprend ; `final` si le modèle a fini (fin de tour,
génération écourtée) ou a écrit un saut de ligne : le segment s'arrête au
saut de ligne, la suite est ignorée (si la contrainte de la fiche le
permet ; celle de Gemma l'interdit) ; final et vide faute de fin de mot dans
la réserve. Un segment vide n'est permis que final (3.5). Le premier segment
ne commence pas par une espace, les suivants si.

**`cancel(request_id)`** — déclenche le jeton de la demande si elle est en
cours ; sinon la note, et son appel lèvera `RequestCancelled` dès l'entrée
(7.2, 7.6). Une demande annulée ne laisse rien : les pensées qu'elle a
commencées, prolongées ou arrêtées reviennent à leur état du début de
l'appel, et l'appel lève `RequestCancelled` même si l'annulation est arrivée
après son dernier appel au service. Une erreur, ou un `Cancelled` qui ne
vient pas d'une annulation, remonte telle quelle. Une annulation arrivée
après la fin de l'appel est notée puis oubliée : la réponse est rapportée,
le moteur l'ignore, et la troncature qui accompagne l'annulation d'une
demande d'action replie les pensées. Une génération peut être annulée sans
troncature — une coupure à la fin du transcript, à la frontière même où sa
locution s'arrête : elle n'a pas de pensée à replier. Une demande sans numéro ne peut pas être annulée.

**Reprise** — une partie sauvegardée reprend ses pensées
(`restore_thoughts`, 4.7).

**Journal des décisions** — pour la mise au point, le participant peut
remettre chaque décision `<agir>` tirée à une fonction (`decision_journal`) :
frontière, actions proposées, probabilités brutes et corrigées, action tirée,
tokens du prompt (démo : `--journal-agir`). Plus complète, sa **trace**
(`trace`) remet chaque sortie du modèle avec son prompt — décision, reprise
d'une pensée, segment de locution — pour l'enregistrement d'une partie (8).

**Actions envisageables** (spec I.7, III.4) : « ne rien faire » en tête ;
prendre la parole (ou commencer un silence, sur sa propre locution) ; aux
frontières entre mots et dans les silences, lever ou baisser la main,
demander ou annuler un aparté (joueurs) — pendant une pensée, entre deux
mots de la pensée seulement (spec III.4) ; dans un silence, penser ou
arrêter de penser. Le pilotage des apartés par un MJ LLM n'est pas encore
proposé (6).

**Pensées** : tenues par le participant, ancrées à des marqueurs de sa copie,
rendues dans son transcript à leur place (`[Yoko - pensée] …`) ; repliées
avec l'anticipation quand celle-ci est jetée — coupées à la fin du mot où
tombe le marqueur, et une pensée qui commence au marqueur même de la
troncature reste, vide : l'action d'un autre à cette frontière ne l'annule
pas (spec I.3). Une annotation perçue, ajoutée ou retirée pendant une pensée,
s'y place à la fin du mot où elle tombe (`PromptBuilder.word_end`) : avant la
fin du mot, le penseur ne la voit pas, ni dans la pensée ni dans la ligne des
mains levées ; la pensée est coupée là, rouverte, et sa suite régénérée. La
fin du silence
(une coupure) arrête la pensée à cette fin, finie : ce qui en était généré
au-delà n'a pas lieu.

## 7.5 Fiche du modèle et réglages de jeu

Deux fichiers TOML, en données : la **fiche du modèle** (`data/modeles/`),
ce qui est propre au modèle servi, et les **réglages de jeu**
(`data/reglages/`), tout ce qui règle la table et s'optimise ;
`ModelSheet.load(fiche, réglages)` les réunit (`data/reglages/defaut.toml`
par défaut). Les textes sont des fichiers à part, hors du code : consignes
(`data/consignes/`, une section par partie, choisies selon le rôle),
profils (`data/profils.md`). Une section ou une clé inconnue, une clé
obligatoire absente, une valeur du mauvais type, non finie ou hors de ses
bornes, une section de consignes absente du fichier sont refusées au
chargement, l'erreur nommant le fichier fautif.

**La fiche du modèle :**

- `[modele]` : modèle servi, options du gabarit de chat (raisonnement
  désactivé), token de fin de tour s'il ne se déduit pas du gabarit (7.2),
  suite d'ouverture si le prompt de génération du gabarit ne suffit pas
  (7.3, Muse Glimmer), `saut_de_ligne` : `debut` (défaut) ou `fin`, le
  morceau auquel va le saut de ligne en tokenisant mot par mot (7.3) ;
- `[generation]` : la contrainte de caractères, R (`facteur_reserve`, 8 par
  défaut ; 7.4).

**Les réglages de jeu**, complets — chaque clé est obligatoire, sans
valeur par défaut (un candidat de l'optimisation les écrit en entier) ;
leurs chemins sont relatifs à leur fichier :

- `[textes]` : consignes et leurs sections par rôle, profils ;
- `[question]` : forme de `<agir>` (`liste_etat` ou `question`), unités du
  pré-remplissage ;
- `[libelles]` : le libellé de chaque action par situation (15 clés,
  `LABEL_KEYS`) — « ne rien faire » quand on parle, qu'on écoute
  (`{autre}` : le nom de celui qui parle), qu'on réfléchit, dans un
  silence ; prendre la parole dans un silence ou en coupant ; lever ou
  baisser la main sans la parole ou en l'ayant (`_parle`) ; les autres
  actions ;
- `[exposants]` : l'exposant correctif de chaque action par situation,
  dans ]0, 1] (9 clés, `EXPONENT_KEYS` ; spec III.2, 7.4) ;
- `[tirage]` : température, top-k (0 : sans), top-p (1 : sans) ;
- `[generation]` : N (`tokens_par_segment`), P (`tokens_par_pensee`).

Les réglages du dépôt : `defaut.toml` (consignes v2, profils, forme
`liste_etat` ; les libellés de l'ancienne fiche), `essai-c15.toml` (la
configuration d'essai du 15 novembre ; exposants à 0,1, l'équivalent de
l'ancien exposant global 0,1 pour des actions peu probables),
`variante-ben01.toml` (les variantes de Benjamin). Dans les trois, comme
dans les départs de l'optimisation, couper la parole a l'exposant 0,01 et
s'interrompre 0,03 depuis le 30 novembre (`exps/calibrage_coupures/`).
Lever ou baisser la main pendant sa propre réplique a son libellé
(`lever_main_parle`, `baisser_main_parle` : « Lever la main (tu as déjà la
parole) »), mais l'exposant du même geste (Benjamin, 1er décembre : dans
essai7, la MJ levait et baissait la main au milieu de ses phrases) ; des
réglages d'avant, sans ces libellés, prennent celui du même geste
(`complete_labels`) et jouent comme avant. Un libellé n'est jamais
vide, et `{autre}` n'y figure que là où quelqu'un d'autre parle
(`rien_ecoute`, `parole_coupe`). Construit
dans le code (tests), un `ModelSheet` sans libellés prend ceux de sa forme
(`LIST_LABELS`, `QUESTION_LABELS`), sans exposants des exposants à 1.
`game_settings()` rend les réglages de jeu en entier : un enregistrement
les garde avec les textes des consignes et des profils (8.4).

## 7.6 Changement du protocole moteur ↔ participant

`SpeculativeParticipant` gagne `cancel(request_id)` (3.5), et `ask` et
`generate` reçoivent le numéro de la demande (`request_id`, optionnel : sans
numéro, une demande ne peut pas être annulée). Le fil du participant dans le
pilote temps réel retire de la file une demande qui n'a pas commencé (4.6) ;
pour la demande qu'il a commencée, il appelle `cancel(request_id)`. L'appel
lève `RequestCancelled` et le fil ne rapporte rien. Une annulation qui arrive
avant que l'appel ait créé son jeton n'est pas perdue : le participant la
note, et l'appel échoue dès l'entrée. Les numéros croissent : une annulation
notée pour une demande déjà finie est oubliée à la demande suivante. Le
pilote virtuel n'annule rien en cours. Les participants scriptés ignorent
`cancel`.

# 8. Enregistrement d'une partie et visionneuse

Pour comprendre le comportement d'un modèle, la démo enregistre la partie
(`demo_llm.py --enregistrement`), et une page locale la fait revoir
frontière par frontière (`demos/visionneuse.html`) : la vue d'ensemble
(2.9), et pour le participant LLM choisi, le prompt et la sortie brute du
modèle à cette frontière. Code : `jidar.recording`.

## 8.1 Ce qui est recueilli

Le participant LLM remet sa **trace** (7.4) à une fonction : chaque sortie
du modèle, avec les tokens de son prompt et sa frontière.

- **Décision** à la frontière `b` de l'événement `i` : les actions
  proposées, les tokens de leurs numéros, le score entier rendu par le
  service, les probabilités brutes et corrigées, l'action tirée.
- **Reprise d'une pensée** (une prise de mots entiers dans son flux, 7.4) :
  ses ticks ajoutés commencent après la frontière `at` de son silence ; le
  prompt de départ du flux, ses tokens bruts, les bornes de ce qui est
  repris (avant : déjà repris ; après : en réserve).
- **Segment de locution**, demandé quand la dernière locution durait `b`
  ticks : le prompt, les tokens bruts et leurs bornes, le segment rendu.

Pour montrer les tokens non attendus d'une décision, le service rend en
plus des candidats les tokens les plus probables
(`SGLangService(top_logprobs=N)`, `top_logprobs_num` de SGLang ; la démo
en demande 20) ; le participant n'en lit que les numéros.

## 8.2 L'histoire finale

`GameRecorder.wrap` enveloppe les participants LLM qu'on donne au pilote
(`RecordedParticipant`, même protocole). La trace d'un appel n'est gardée
qu'à sa fin, et pas s'il est annulé (`RequestCancelled`) : ses effets sur
les pensées sont défaits (7.4), ses sorties n'ont pas eu lieu. Une
troncature de la copie (`TRUNCATE`) jette ce qui la suit : une décision
au-delà de sa frontière, une reprise ou un segment qui part de sa frontière
ou au-delà. À l'écriture, il en va de même de ce qui suit le présent (le
futur anticipé, pas encore diffusé). D'une même frontière, la dernière
sortie gardée l'emporte.

Deux sorties échappent aux troncatures : une génération annulée par une
coupure à la fin du transcript (7.4) — le segment n'est jamais entré dans
la locution —, et une reprise de pensée défaite par « arrêter de penser »,
qui coupe la pensée sans troncature. À l'écriture, chaque sortie est donc
confrontée à l'état final : un segment n'est gardé que si sa locution s'est
prolongée au-delà de sa frontière (ou, vide et final, s'il l'a finie) ; une
reprise, que si sa pensée va au-delà de la sienne.

Une sortie gardée a pu n'entrer qu'en partie dans la partie : un segment
coupé par une prise de parole après ses premiers mots, une pensée repliée
par une troncature ou arrêtée au milieu de ses ticks. La visionneuse la
montre telle que le modèle l'a produite ; la vue d'ensemble dit ce qui en
est resté.

Une sortie dont le traitement échoue (le serveur ne répond pas à une
détokenisation) est journalisée et perdue : l'enregistrement n'arrête pas
la partie.

## 8.3 Les prompts en texte

Le gros de l'enregistrement, ce sont les prompts : des dizaines de milliers
de tokens, à chaque tick, pour chaque participant. Ils sont rangés en
**séries** (un participant, une espèce de sortie) et écrits en texte,
chacun comme une différence avec le précédent écrit de sa série — longueur
du début commun, longueur de la fin commune, texte entre les deux —, le
texte entier tous les 200 (la visionneuse n'a jamais plus de 200
différences à appliquer).

Le texte d'un prompt est calculé au fil de la partie, dans un fil à part,
sans détokeniser le prompt entier : seule la fin qui diffère du prompt
précédent de la série est détokenisée, avec un ancrage de quatre tokens
communs ; ce qui précède l'ancrage est pris au texte précédent, en
détokenisant de même la fin du prompt précédent. Les tokens sont
détokenisés derrière une sentinelle (le texte « x ») : un tokenizer qui
retire l'espace de tête du premier token la retire d'elle. L'ancrage
commence à un token qui commence un caractère (un token seul dont le texte
porte « � » est un morceau d'octets : on recule). Les trois premiers prompts
d'une série, puis un sur 50, sont vérifiés contre une détokenisation
entière ; un écart est signalé, et la série est désormais détokenisée en
entier.

## 8.4 Le fichier

Du JSON compressé par gzip, écrit à côté puis renommé (toujours entier ;
la démo l'écrit toutes les 10 s de jeu en temps virtuel, à la fin, et si
la partie est interrompue) :

- `format` (`jidar-partie`), `version`, `meta` (modèle, fiche, graine, les
  réglages de jeu en entier et leur fichier, les textes des consignes et des
  profils…) ;
- `participants` : identifiant, nom d'affichage, rôle, LLM ou non ;
- `frontiers` : les frontières jusqu'au présent, dans l'ordre —
  `[événement, frontière, instant en secondes]`, frontières ≥ 1 (la
  frontière 0 d'un événement est l'instant de la fin du précédent) ; leur
  index est la frontière de tout le reste ; l'instant est celui du
  rythme (la somme des durées des ticks, 2.8), pas l'heure : en temps
  réel, l'attente d'un segment n'y paraît pas ;
- `actions` : les frontières où quelqu'un a agi d'une façon que le
  transcript garde (fin d'une locution ou d'un silence, annotation) ;
- `overview` : la vue d'ensemble jusqu'au présent, en lignes de morceaux
  `[texte, frontière d'où il est passé, auteur]` (2.9 : dès la frontière
  pour ce qu'un tick diffuse, à la suivante pour une action à cette
  frontière) ; l'en-tête d'un silence porte en plus l'index de son
  événement ;
- `llm` : pour chaque participant LLM, ses sorties par espèce
  (`decision`, `thought`, `speech`), chacune avec sa frontière et son
  prompt (`{"text": …}` ou `{"diff": [début, fin, milieu]}`) ; une décision
  a ses actions, les tokens de leurs numéros, leurs probabilités brutes
  (`expected`) et corrigées, l'action tirée (son rang) et les autres tokens
  rendus (`others`, par probabilité décroissante) ; une reprise ou un
  segment, ses tokens bruts à partir de ce qu'il reprend, combien il en
  reprend, le texte brut repris et celui de la réserve, et ses ticks ou son
  texte ;
- `vocabulary` : le texte de chaque token cité ;
- `transcript` et `thoughts` : de quoi reprendre la partie (8.5).

## 8.5 La reprise

L'enregistrement porte aussi de quoi reprendre la partie (4.7) :
`transcript`, le transcript jusqu'au présent — prolongé jusqu'à la fin du
mot où il tombe (4.7) — (ses participants et son histoire en opérations,
3.2), et `thoughts`, les pensées de chaque LLM
(`[événement, début, texte de chaque tick, finie]`). `load_resume(fichier,
frontière)` en tire la reprise à un index de frontière, la dernière par
défaut : le passé ramené à l'instant d'une décision à cette frontière
(`rewind_to`), avec la fin du mot en cours (4.7), et les pensées coupées
là ; une frontière au bout d'un
événement d'aparté cède la place à la suivante, l'ouverture du silence créé
avec lui.

`demo_llm.py --reprise F [--frontiere N]` reprend la partie : là où elle
s'était arrêtée, ou à la frontière N telle que la visionneuse la numérote
(index + 1). La fiche et la table sont celles de l'enregistrement, sauf
`--fiche`, ses réglages de jeu aussi s'ils sont encore là, sauf
`--reglages` ; réglages, consignes, profils et graine peuvent changer —
reprendre plusieurs fois au même point, en changeant les consignes, est
fait pour cela. Le nouvel enregistrement recopie les sorties d'avant la
frontière de reprise (sauf si le modèle a changé : ses tokens ne seraient
plus les mêmes) et couvre ainsi toute la partie ; ses frontières d'avant
gardent leurs index. Une sortie recopiée a pu déborder la frontière de
reprise (un segment ou une reprise de pensée qui part avant elle et va
au-delà) : la visionneuse la montre telle qu'elle était, la suite de la
partie en diffère. Dans la table avec Alice, ce qui est passé de son
script ne se rejoue pas — une étape à la frontière de reprise, si — ; une
reprise pendant sa réplique scriptée est refusée (son script l'envoie
d'un coup : elle ne la reprendrait pas).

## 8.6 La visionneuse

Une page autonome, sans serveur : on y ouvre le fichier (ou on le dépose).
« Recharger » (R) le relit pendant que la démo le réécrit, en gardant la
frontière, le participant et l'onglet — à la dernière frontière, on suit la
fin de la partie. Il faut pour cela la poignée du fichier (API File System
Access : Chrome, Edge), que la page demande à l'ouverture ; ailleurs, un
fichier réécrit est à rouvrir.

- **À gauche**, la vue d'ensemble entière, toujours là : une couleur par
  participant, vive pour le passé, pastel pour le futur — le passé tick par
  tick, une action à la frontière choisie comptant pour le futur (la
  décision à cette frontière ne la voit pas) ; la limite entre les deux est
  amenée au milieu du panneau. Un clic y amène la frontière la plus proche
  du point cliqué (la moitié du morceau où il tombe choisit la frontière
  qui le précède ou celle qui le suit), sans faire défiler le panneau.
  Seule exception au texte stable : quand la frontière est dans un silence,
  son en-tête dit aussi le temps écoulé (`[Silence 0,9 s / 1,6 s]`).
- **Au milieu**, le prompt du participant LLM choisi s'il a été interrogé à
  cette frontière, rien sinon ; l'ascenseur au plus bas.
- **À droite**, sa sortie. Pour une décision : le poids total des numéros
  attendus, puis leurs poids bruts et corrigés, dans l'ordre des
  numéros, l'action tirée en évidence ; le poids total des tokens non
  attendus, et les plus probables, rapportés au poids non attendu. Pour une pensée ou
  un segment : le texte normalisé, le texte brut (repris, puis la réserve),
  la liste des tokens bruts.
- Des onglets (décision, pensée, parole) choisissent la sortie montrée au
  milieu et à droite ; un bouton par participant LLM, à sa couleur.
- **En bas**, la frontière (curseur, flèches) et des sauts : à la frontière
  précédente ou suivante où le participant choisi a été interrogé (onglet
  en cours), a fait autre chose que rien, ou où quelqu'un a agi.
- Un saut de ligne marque un espacement plus grand que le retour
  automatique à la ligne (panneaux de gauche et du milieu).

# 9. Optimisation des réglages de jeu par le modèle

Le modèle du serveur optimise lui-même les consignes, les profils et les
réglages de jeu de la table LLM (`jidar.optimisation`), en alternant
génération et évaluation. Rien ne se mesure : un juge LLM lit les parties.
Le script est `exps/optimisation/optimiser.py` ; Benjamin le lance, sans le
relais, avec pour seul argument le fichier des paramètres de l'essai
(`exps/optimisation/essais/<essai>.toml`, commité).

## 9.1 La table et le cadre

`jidar.table` joue une partie entièrement LLM en temps virtuel : Vera mène,
un à quatre joueurs parmi Yoko, Zorro, Xéna et Walter jouent (`seated`), sur
un scénario de `data/scenarios/` donné à la seule MJ (à la suite de son
profil, provisoirement : spec I.9). Les scénarios sont écrits pour un à
quatre joueurs : leurs personnages sont rangés par ordre d'importance, la MJ
distribue les premiers et fait vivre ou écarte les autres. La partie dure
une durée de jeu fixée ; une borne en temps réel, contrôlée avant chaque
instant du pilote (4.6), l'arrête plus tôt si elle est trop lente
(`TableGame.stopped`) — la durée atteinte est celle du dernier instant
traité, et l'écriture de l'enregistrement ne compte pas dans le temps réel.
La vue d'ensemble (celle que lit le juge) ne montre des pensées que ce qui
précède le présent du moteur, comme l'enregistrement : une copie pense
jusqu'à la fin du lot demandé, plus loin que lui.
Elle est enregistrée (8), pour la visionneuse.

Le cadre fixe de l'optimisation : la table, le **tempérament** de chaque
participant (une ligne, `cadre.BRIEFS`), les parties (9.3), la durée de jeu
(150 s par défaut : en 90 s, on ne voyait guère que l'accueil) et la borne
en temps réel (la durée elle-même : une table doit tenir le temps réel,
comme avec des humains ; Gemma joue une partie bien réglée en 0,5 à 0,8 fois
sa durée, essai6 du 30 novembre).

## 9.2 Les candidats

Un candidat (`candidat.Candidate`) : trois sections de consignes (« Tronc
commun », « Section joueur », « Section MJ »), un profil par participant
— écrit librement, dans le cadre du tempérament —, des réglages de jeu
complets hors `[textes]` (7.5), et une **intention** : ce qu'il essaie, et
pourquoi. Il s'écrit dans un dossier (`consignes.md`, `profils.md`,
`reglages.toml`, `candidat.json`) et se charge comme n'importe quels
réglages ; `check` le charge avec la fiche du modèle. Le générateur n'a pas
conscience de valeurs par défaut : il écrit toujours tous les réglages
qu'on lui laisse, dans des bornes plus étroites que celles du code
(`generateur.BOUNDS`).

**Les réglages que le cadre fixe** (`Config.fixed`, Benjamin, 2 décembre) :
le générateur ne voit que les réglages sur lesquels on lui demande son avis.
Les autres n'apparaissent nulle part dans ses prompts — ni dans la
description des réglages (`settings_doc`), ni dans les candidats montrés
(`visible_settings`), ni dans la contrainte de format (`answer_pattern`) —,
et chaque candidat les reçoit à son écriture (`with_fixed`) ; les départs y
sont ramenés. Par défaut (`optimiser.py`, `tout_libre` pour tout laisser) :
la forme de la question (« question », tranchée : tous les bons candidats de
l'essai 7 et de l'essai 9 l'avaient), le tirage (température 1, Gemma étant
déjà très déterministe ; top-k 64, top-p 0,95, les valeurs conseillées pour
Gemma) et les tokens par morceau (16, ceux de `defaut.toml`). Ce sont des
réglages techniques dont l'effet ne ressort pas du bruit des parties, et
plus il y a de réglages libres, moins un progrès s'attribue à un changement
précis ; le carnet tirait des leçons du hasard (« une température de 0,8 à
1,0 semble optimale »). Restent libres : les consignes, les profils, les
libellés, les exposants et le nombre de mots repris au début d'une réponse
(`unites_prefill`).

Les candidats de départ (génération 0) : six variantes écrites pour
l'optimisation, de styles volontairement éloignés
(`exps/optimisation/depart/`), et les réglages existants de
`data/reglages/`.

## 9.3 L'évaluation

Chaque candidat joue les mêmes **parties**, chacune un scénario et ses
joueurs (`evaluation.GameSpec`), avec la même graine pour une partie donnée
(son rang). Par défaut, des tables de deux à cinq participants : le train
de minuit avec les quatre joueurs, la station Thalassa avec Zorro, Xéna et
Walter, le pont des Corbeaux avec Yoko et Xéna (les deux bavardes),
le marché aux souvenirs avec Zorro seul (le réservé, seul face à la MJ).
Le juge (`juge.py`) — le modèle du serveur, dans le gabarit de chat de
`Optimisation.judge_sheet` (celle de l'optimisation par défaut) — reçoit le scénario,
qui est à la table et le tempérament de chacun, la vue
d'ensemble de la partie (2.9, pensées comprises) et sa durée de jeu
atteinte — rien du calcul : ni la durée demandée, ni l'arrêt d'une partie
trop lente (Benjamin, 3 décembre). Il
sait qu'il ne voit que le début d'une partie, coupé à durée fixe — souvent
au milieu d'une phrase, parfois avant la fin de l'introduction —, et qu'il
ne doit compter ni cette coupure ni la brièveté comme des défauts de la
table (Benjamin, 1er décembre : les rapports d'essai7 les relevaient). Son
échelle est calibrée : des repères de 1 à 5 (5 rare, une table sans
défaut qu'on citerait en exemple ; 4 bonne avec au moins un défaut
visible ; 3 correcte sans relief), comparée à une bonne table d'humains
expérimentés, et un défaut relevé interdit le 5 au critère qu'il touche —
averti seulement de la coupure, il notait 5 presque partout (essai7
rejugé : 5 à la langue, à la pertinence, aux profils et aux critères du MJ
dans neuf parties sur dix).

Il écrit d'abord un rapport, tiré (température 0,3) : complet sans être
bavard, un paragraphe par axe — les critères lui sont présentés groupés par
axe —, puis un sur l'impression d'ensemble, avec des exemples tirés du
transcript, sans détail superflu ni résumé de l'histoire (Benjamin, 3
décembre : un rapport plus complet rend les notes plus pertinentes ; avant,
un seul paragraphe de quatre à huit phrases). La contrainte de génération
impose les cinq paragraphes dans l'ordre, chacun ouvert par son intitulé
(« Les tours de parole : », « Le MJ : », « Les joueurs : », « La langue et
le contenu : », « L'impression d'ensemble : ») et non vide, puis l'en-tête
« Notes : » : laissé libre de cinq paragraphes au plus, Qwen les gaspillait
en titres et en lignes blanches, et 201 rapports sur 240 n'avaient qu'un
paragraphe de contenu (essai10, abandonné). Le générateur et la synthèse
voient un rapport mis sur une ligne. Puis chaque note — les treize
critères (`criteres.py`) et l'impression d'ensemble (« aurait-on envie de
jouer à cette table ? ») — est **lue en probabilités** (Benjamin, 1er
décembre), en une seule requête : une fin « - clé : » par note, après le
rapport et l'en-tête des notes — chaque note lue comme la première de la
liste, sans les autres devant elle, pour qu'aucune n'en entraîne une autre —, et les probabilités des réponses 1 à 5 et NA (« non évaluable »).
Une réponse peut tenir en plusieurs tokens — le tokeniseur de Qwen coupe
l'espace d'un chiffre (« » puis « 4 ») mais la colle à des lettres
(« NA ») — : sa probabilité est le produit de celles de ses tokens, chacun
lu après le début de réponse qui le précède, une fin par début dans la même
requête (`answer_paths`, `answer_probabilities`). La note est l'espérance sur 1 à 5 ; un critère est non évaluable si NA
l'emporte sur les notes réunies ; l'impression ne l'est jamais. La masse
tombée ailleurs est gardée, comme indicateur d'une question mal comprise
(`Verdict.probabilities`, avec la réponse brute dans `{partie}-juge-N.txt`).
Le hasard du tirage des chiffres disparaît ; reste celui du rapport, dont
les notes dépendent — c'est l'essentiel du bruit : une fois son rapport
écrit, Qwen donne en moyenne 73 % de la probabilité à une seule note, et
lire les notes en probabilités n'a pas réduit son bruit (0,52 par jugement,
contre 0,49 en les tirant ; essai7 rejugé deux fois, 1er décembre). Pas de
génération déterministe du rapport : prendre à chaque pas le token le plus
probable donne parfois des textes étranges (Benjamin). Le juge écrit donc
plusieurs rapports par partie (`Config.reports` : 10 depuis essai10,
`rapports` du fichier de paramètres d'`optimiser.py` ; 3 avant, 1 pour un cadre plus ancien), en même
temps ; leurs probabilités sont moyennées, puis chaque note en est tirée,
ce qui divise le bruit du rapport par √10 (0,52 → 0,16 par jugement,
attendu). Le bruit d'une partie à l'autre (0,6 à 0,8), lui, reste : c'est
lui qui domine. Le
premier rapport est le rapport de la partie, les autres sont gardés
(`Verdict.reports`). Le juge peut réfléchir avant chaque rapport
(`thinking`, en tokens ; Benjamin, 4 décembre, essayé dans `exps/juge/`) :
comme le fait le gabarit de Qwen3.8 quand il raisonne — le bloc de pensée
vide qu'il ouvre sans raisonnement est rouvert, la consigne d'un de ses
trois niveaux (`effort`) mise en tête du message système. La réflexion est
tirée à part, comme Qwen le conseille (température 1), le rapport contraint
et tiré comme sans elle ; elle reste dans le contexte des notes, lues comme
sans elle. Pour l'essai de variantes du juge (`exps/juge/`), `judge`
prend aussi un message système récrit (`system`, `system_text` avec des
critères récrits et des points à vérifier) et des mesures calculées sur la
partie (`measures`, `mesures.measures_text` : la part des mots de chacun,
les silences, les coupures ; pas les relances de la MJ, une mesure jugée
fragile par Benjamin),
données au juge avant le transcript. Les notes sont aussi lues sans rapport, juste après la
partie (`Verdict.direct`), à titre de mesure : quasi déterministes, valent-
elles un jugement argumenté ? Un jugement sans masse sur les notes est redemandé une fois ;
une partie non jugée, ou en échec, ne compte pas dans les notes. Les
jugements d'avant, tirés en JSON, gardent leurs notes entières et leurs
justifications par critère.

Les critères se regroupent en quatre **axes** : les tours de parole, le
MJ, les joueurs, la langue et le contenu. La note d'un critère est sa
moyenne sur les parties qui l'ont jugé ; celle d'un axe, la moyenne de ses
critères. Le classement (`selection.py`) : impression d'ensemble, puis
moyenne des axes, décroissantes, puis front de Pareto sur les axes (un axe
non jugé compte pour 1). Les fronts passaient d'abord jusqu'au 1er décembre ;
avec des axes presque saturés, ils faisaient remonter un candidat chanceux
sur un seul axe (essai7 rejugé : g03-06, 3,50 d'impression, au 8e rang),
d'où ce changement (Benjamin). `resume.md` montre encore le front de
chacun.

## 9.4 La génération

Une génération s'écrit en deux temps (`generateur.py`, proposition de
Benjamin, 1er décembre) : un appel **« intentions »** décide des six
candidats, puis six appels **« candidat »**, en parallèle, réalisent chacun
la sienne. Tous ont le même message système et le même début de message
utilisateur (le contexte, que le serveur ne calcule qu'une fois). Le
message système décrit toute la tâche : comment joue un participant (les
messages, le transcript, les trois tâches, la correction par les exposants
et ce qu'elle implique à dix questions par seconde), les deux formes de la
question `<agir>`, les actions proposées dans chaque situation — fixées par le
jeu, le candidat n'en règle que les libellés et les exposants : « lever la
main » est proposé aussi pendant sa propre réplique, avec son libellé
(`lever_main_parle`) mais le même exposant (essai7, 1er décembre : la MJ y
levait et baissait la main au milieu de ses phrases) —, ce qu'est un
candidat, chaque clé des réglages avec son sens et ses bornes, la mise en forme des textes (lignes recollées au
chargement), l'évaluation et ses critères, et le format de la réponse. Le
message utilisateur donne le **carnet d'enseignements**, les meilleurs
candidats évalués des générations précédentes (six par défaut) — leurs
notes, l'impression de chaque partie, leur texte complet dans le format de la
réponse —, et pour contraste le plus mal classé (un par défaut).

**Les intentions.** L'appel « intentions » finit par la tâche de décider des
six candidats en variant les pistes (affiner les meilleurs, en combiner,
tenter une idée neuve). Pour chacun, trois rubriques d'une ligne : « Part
de » (des noms de candidats montrés, ou « rien »), « Changements »,
« Attendu ». La réponse est contrainte à ce format (`intentions_pattern`),
refusée si les intentions ne sont pas numérotées de 1 à 6 ou si l'une part
d'un candidat qui n'est pas montré, et redemandée (trois essais, l'erreur à
la fin). Les intentions sont gardées dans `generations/gNN/intentions.json` :
une reprise les reprend. Faute d'intentions valables, les candidats
s'écrivent un à un comme avant, chacun voyant les intentions déjà proposées
à cette génération (le repli).

**Les candidats.** L'appel « candidat » du rang i finit par la liste des six
intentions et la tâche d'écrire le candidat qui réalise la i-ème — les
autres sont réalisées ailleurs. Le candidat a pour parents les candidats
dont elle part, et pour intention ce qu'il dit avoir fait (sa partie
INTENTION) : il peut s'écarter du plan pour rester dans le cadre (essai7,
g03-01 : l'intention prévoyait un exposant de 0,0005, sous la borne de
0,001). L'appel « intentions » rappelle d'ailleurs les bornes des réglages.
Une intention qui ne part de rien porte sur les textes : le candidat reprend
les réglages du mieux classé pour ceux qu'elle ne nomme pas, et l'exemple de
réglages du message système ne propose aucune valeur d'exposant (essai9,
g02-04 : parti de rien, il avait recopié les exposants de l'exemple, tous à
1 — 1 700 gestes de la main en quatre parties, impression 1,02 partout).

**Synthèse des rapports.** Pour chaque candidat montré, le générateur ne
voit pas les rapports des parties un à un, mais leur synthèse, écrite par le
modèle (proposition de Benjamin, 30 novembre) : ce qui est constant d'une
partie à l'autre, ce qui varie, et à quelles tables ou d'un hasard à
l'autre. Elle est gardée dans le dossier du candidat (`synthese.json`) et
refaite quand il a joué de nouvelles parties ; si le modèle n'en rend pas de
lisible, le générateur voit le rapport d'une partie par composition.
Sept candidats font environ 100 000 caractères, quelque 30 000 tokens : avec
la liste des intentions (4 000 tokens réservés) et la réponse (12 000 tokens
au plus), le prompt tient dans les 65 536 tokens du
serveur. Pour qu'il y tienne toujours, les consignes et les profils d'un
candidat écrit par le générateur font au plus 24 000 caractères, et un prompt
qui déborderait encore (compté avec le tokeniseur du serveur) montre moins de
candidats : le mal classé d'abord, puis les derniers des meilleurs. Une
réponse refusée par le serveur compte comme une réponse fautive ; un serveur
injoignable arrête la boucle.

La réponse suit des marqueurs (`=== REGLAGES ===`, une section de consignes
ou un profil par marqueur, `=== INTENTION ===`, `=== FIN ===` pour s'assurer
qu'elle est complète). L'intention vient à la fin, une fois le candidat
écrit, pour dire ce qu'il est vraiment, écarts au plan compris (1er
décembre) ; les candidats montrés au générateur suivent le même ordre. Les
marqueurs sont lus sans égard aux accents ni à la casse. La réponse est
contrainte à ce format pendant la génération (`answer_pattern`, une
expression régulière passée à SGLang, proposition de Benjamin, 1er décembre) :
les marqueurs dans l'ordre, les sections et les clés des réglages exactes,
chaque valeur dans sa forme, du texte libre ailleurs ; si le serveur refusait
la contrainte, les réponses redeviennent libres pour la suite, vérifiées
après coup comme avant. Elle est
refusée si un marqueur manque, si le TOML est invalide, si les réglages
sortent du cadre (sections et clés exactes, types, bornes, `{autre}` hors
des libellés où quelqu'un d'autre parle), si un profil ne nomme pas son
participant, ou si le candidat écrit ne se charge pas (un nom de section ou
de clé mal orthographié, proche d'un seul nom attendu, est d'abord corrigé :
Gemma écrit souvent « annull_aparte », essai7) ; elle est alors
redemandée, l'erreur à la fin et l'intention inchangée — trois essais en
tout (deux dans le repli) —, puis le candidat est abandonné (pour de bon :
une reprise ne le retente pas). Une panne du serveur dans l'un des appels
parallèles arrête la boucle, sans rien abandonner.

Après l'évaluation d'une génération, le modèle récrit le **carnet** (vingt
points au plus) d'après les intentions, les notes et les rapports de ses
candidats : ce qui marche, ce qui ne marche pas, les pistes à essayer.

## 9.5 La boucle et son dossier

`boucle.Optimisation` mène les générations 0 à N : écrire les départs, puis
pour chaque génération faire rejouer les meilleurs et juger ces parties,
écrire les candidats manquants, jouer leurs parties et les faire juger,
récrire le carnet, récrire le classement (9.7 : un modèle joue, un autre
juge).

**Séries rejouées.** Une partie varie beaucoup d'une graine à l'autre (0,8
point d'impression en moyenne), le juge presque pas (`exps/optimisation/
bruit.py`, 30 novembre) : avec une seule série de parties par candidat, le
classement retiendrait les chanceux. Chaque candidat joue une première série
(une partie par composition, graines 1, 2, …) ; au début de chaque
génération, les meilleurs du classement (autant que de candidats montrés au
générateur) qui n'ont pas atteint le plafond (3 séries par défaut) en
rejouent une, graines s × 1000 + i pour la série s. Leurs notes portent sur
toutes leurs parties : un chanceux redescend en rejouant, et le classement de
tête s'appuie sur jusqu'à douze parties. La liste des rejeux d'une génération
est fixée une fois (`generations/gNN/rejeux.json`). Après la dernière
génération, les meilleurs rejouent encore une fois (les rejeux de la
génération N + 1), pour que le haut du classement final ne repose pas sur
une seule série. Une partie en échec ne compte pas : sa série n'est pas
finie, elle sera rejouée. Un cadre d'avant les séries (essai6) les garde
éteintes. Le générateur voit, par
composition, l'impression de chaque partie, et la synthèse des rapports
(9.4). Tout est
écrit au fur et à mesure dans le dossier de l'optimisation — `config.json`
(le cadre, fixé à la création), `carnet.md` et `carnets/gNN.md`,
`candidats/<nom>/` avec `evaluation.json` et `parties/` (enregistrements et
réponses brutes du juge), les réponses brutes du générateur et du carnet dans
`generations/gNN/`, `avertissements.log` (les avertissements des
participants LLM, question mal comprise ou réserve sans fin de mot, gardés
hors de la console), `resume.md` (le classement et le
carnet), `journal.txt` — : relancer la même commande reprend où l'on en
était. Les candidats se nomment `gNN-MM` ; un candidat en cours d'écriture
est dans `gNN-MM.essai`, renommé une fois validé. Une partie qui lève une
exception, en la jouant ou en la jugeant (prompt trop long, enregistrement
illisible), est notée en échec (`verdict.error` commençant par « partie en
échec ») et la boucle continue, sauf `ServerUnreachable` (7.2) : le serveur
est mort, la boucle s'arrête proprement — une ligne dans le journal — sans
noter la partie en cours. À la reprise, les parties notées en échec — panne
du serveur, défaut de code corrigé depuis — sont rejouées et leur résultat
remplace l'échec ; les autres parties tiennent.

## 9.6 Rejuger sans rejouer

Quand le juge change (1er décembre : il sait que la partie est coupée à
durée fixe), ses notes ne se comparent plus à celles de l'ancien : un
classement qui les mêlerait favoriserait les candidats notés par le plus
indulgent. `rejugement.rejudge` (`exps/optimisation/rejuger.py`, proposition
de Benjamin) recopie le dossier d'une optimisation dans un nouveau — les
enregistrements liés (lien physique) plutôt que copiés quand le système le
permet ; ni les réponses du juge, ni les synthèses, ni les évaluations, ni
le classement, qui se refont — et fait rejuger chaque partie jouée,
plusieurs à la fois (six par défaut) : elles sont marquées « à juger »,
puis jugées comme dans la boucle (`Optimisation.judge_pending`, 9.7). La vue
du juge se reconstruit depuis
l'enregistrement (`recording.recorded_overview`) : le transcript jusqu'au
présent — la dernière frontière enregistrée —, les pensées des LLM jusqu'à
lui, la même que `TableGame.overview` à la fin de la partie (testé sur des
parties du double). Une partie en échec le reste, une partie sans
enregistrement lisible y passe : la boucle les rejouera. Ce qui n'est pas
encore jugé le reste : une reprise juge le reste. Le nouveau
dossier est une optimisation comme une autre, qui se poursuit avec
`optimiser.py`.

On peut ne rejuger que les prétendants au haut du classement (Benjamin,
1er décembre) : les N premiers de la source, et des candidats nommés
(`contenders`, `--meilleurs`, `--avec`). Les autres sont **écartés**
(`ecartes.json`) : ni recopiés, ni rejugés, et quand l'optimisation se
poursuit, ni réécrits (`generate`), ni remis comme départs (`seed`), ni
rejoués (`replay`) — `Optimisation.set_aside`. Un autre modèle peut
rejuger, servi à la place du premier : sa fiche (`--fiche`) donne le gabarit
de chat du juge, et le cadre du nouveau dossier la garde (`Config.judge`),
avec le nombre de rapports (`--rapports`), pour la suite.

Au passage, la vue du juge s'arrête désormais au présent : le transcript du
moteur garde, après lui, un futur anticipé (spec I.3) — des répliques et des
gestes au-delà de la durée de jeu, que le juge lisait jusque-là.

## 9.7 Un modèle joue, un autre juge

Gemma joue et écrit les candidats ; Qwen3.8-27B juge, fait les synthèses et
récrit le carnet (`Config.judge`, sa fiche ; la clé `juge`) : un juge distinct de
celui qui écrit ne récompense pas ce qui lui ressemble, et Qwen sature moins
que Gemma (essai7 rejugé, 1er décembre : 5 dans 40 à 66 % des parties aux
critères du MJ, de la langue et des profils, contre 75 à 98 %). Ses rapports
relèvent des fautes que Gemma laisse passer. Un seul serveur tient sur la
carte.

**Quatre temps par génération.** Les meilleurs rejouent une série : chaque
partie est enregistrée et notée « à juger » (`PENDING`) ; le juge la juge
sur son enregistrement (`judge_pending`, six à la fois). Le modèle qui joue
écrit les candidats au vu de ces notes fraîches — les synthèses, du juge,
faites d'abord. Les nouveaux jouent leur série, que le juge juge ; il récrit
le carnet. Avec deux modèles, quatre changements de serveur par génération
(deux s'il n'y a pas de rejeux) : un changement prend un peu moins de deux
minutes (`exps/changement_serveur/`, 2 décembre : 102 s pour Qwen, 105 s
pour Gemma, 177 s pour le premier lancement), quelques minutes sur deux à
trois heures de génération. Un ordre à deux changements, les rejeux joués
après l'écriture des candidats, aurait montré au générateur les séries
rejouées une génération plus tard : écarté (Benjamin). Une partie à juger
compte comme jouée pour sa série, pas dans les notes.

**Le pilote** (`serveurs.Servers` ; la clé `serveurs` du fichier de
paramètres d'`optimiser.py`, `exps/optimisation/serveurs.toml`). Avant toute étape qui interroge un modèle
— jouer une partie, écrire les candidats, juger, une synthèse, le carnet —,
l'optimisation demande ce modèle (`Optimisation.use`) ; seulement s'il y a
quelque chose à faire. À la reprise, une génération finie (son carnet
écrit) ne fait rien juger — une partie en échec rejouée le sera avec la
première génération non finie —, et les rejeux ne sont jugés à part que si
des candidats restent à écrire : pas de changement de serveur pour rien. Si le serveur du port sert un autre modèle, le
pilote arrête les conteneurs qui publient le port, lance celui du modèle
(`docker run -d --name jidar-sglang`, options et commande du fichier,
reprises de `doc/serveurs.md`), attend qu'il annonce ce modèle
(`/server_info`, une demi-heure au plus ; s'il s'arrête, ses derniers
journaux dans l'erreur), et rend un service neuf : un service garde les
tokens et le gabarit de chat de son modèle. Une commande Docker qui ne rend
pas la main en cinq minutes est une erreur. Avec le pilote, une panne — un
serveur qui meurt en pleine nuit, ou ne démarre pas — ne finit pas la
nuit : `optimiser.py` arrête le serveur et reprend, trois fois au plus. Sans
pilote, un juge autre que le modèle qui joue est refusé au départ ;
`rejuger.py --fiche` refuse un serveur qui ne sert pas le modèle de la
fiche ; `rejuger.py --serveurs` lance lui-même celui du juge.

**La télémétrie** (`jidar.telemetrie`) tourne pendant toute l'optimisation,
dans `<dossier>/telemetrie/<horodatage>/` : l'état de la carte (nvidia-smi),
la mémoire dédiée et partagée selon Windows, la mémoire du conteneur du port
et son journal — le conteneur suivi quand il change (`--sans-telemetrie`
pour s'en passer). Du journal, les lignes d'accès HTTP et celles de chaque
précalcul (« Prefill batch ») ne sont que comptées, par minute et par sorte,
dans `requetes.csv` : elles en faisaient plus de 95 % (1,2 Go pour essai9) ;
les lignes de décodage, que lit `analyse_telemetrie.py`, les avertissements
et les erreurs restent dans `serveur.log`.
