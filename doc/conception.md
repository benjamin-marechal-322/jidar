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
  un événement de n ticks a les ticks 0 à n − 1 (spec I.3).
- **Frontière** — moment entre deux ticks successifs, numérotée de 0 à n :
  la frontière b est entre le tick b − 1 et le tick b.
- **Marqueur** (`Marker(event_index, boundary)`) — une frontière d'un
  événement du transcript : b ticks de l'événement sont avant lui. Le
  marqueur de départ est `Marker(-1, 0)`. L'ordre des marqueurs est
  lexicographique sur `(event_index, boundary)` ; la fin de l'événement i,
  `(i, durée)`, et le début de l'événement i + 1, `(i + 1, 0)`, désignent
  le même instant (le second est lexicographiquement après) ; le présent
  prend toujours le second nom (2.7).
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
  - `duration_ticks` : sa durée en ticks — locution : nombre de ticks,
    silence : durée accumulée, événement d'aparté : 1, slot `SKIP` : 0 ;
    strictement positive pour tout autre événement ;
  - `speaker`, `text`, `cuts` (locution) — `cuts` sont les **bornes des
    ticks** : la fin de chaque tick, la dernière borne étant la fin du
    texte (`cuts[-1] == len(text)`, `cuts[0] >= 1`,
    `duration_ticks == len(cuts)`) ; le tick k s'étend de `cuts[k-1]` (du
    début du texte pour k = 0) à `cuts[k]` ;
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
(0 < position < longueur) ; la borne finale est ajoutée par le transcript
du moteur, qui construit le contenu canonique (2.3). `ticks(text, family)` découpe un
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

Invariants : la concaténation des ticks redonne le texte ; aucun tick
n'est vide, n'est un espace seul ni ne finit par un espace.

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
prolonge une locution commence par une espace. Ce contrat porte sur le
**texte brut** et vit dans le transcript du moteur
(`Transcript.extend_locution`) ;
il garantit que les ticks déjà calculés ne changent jamais.

**Contenu canonique.** Le transcript du moteur (`Transcript`, 2.7) calcule,
à partir du texte brut,
le texte normalisé et les bornes des ticks (`cut_points` + la borne
finale) ; le cœur (2.7) reçoit ce contenu tel quel et ne recalcule rien.
Pour une extension, les bornes sont exprimées dans l'espace de la partie
ajoutée et sont strictement positives : la borne de tête de la partie est
la borne finale de la base, qui devient une borne interne. Le cœur accepte
une partie qui ne commence pas par une espace : la diffusion tick par tick
à la voie réactive (3.4) prolonge une copie d'un tick à la fois, au milieu
d'un mot compris.

## 2.4 Discipline de pile et production incrémentale

Le transcript ne s'écrit qu'à sa fin. Les opérations ne portent que sur le
**dernier événement** — aucune ne prend d'index d'événement :

- `add_locution`, `add_silence(ticks)`, `add_event(type, payload)` —
  ajout en queue (un silence a une durée initiale strictement positive,
  une locution un texte non vide ; `add_event` n'accepte que les
  événements d'aparté) ;
- `extend_locution`, `extend_silence(ticks)` — prolongent le dernier
  événement ;
- `add_annotation` — rattache une annotation au **dernier tick** du dernier
  événement (locution ou silence uniquement) ;
- `remove_annotation(type, author)` — retire de la dernière frontière, au
  sommet de la pile, l'annotation de ce type et de cet auteur, et replie
  l'état : un geste humain annulé avant d'être entendu (spec II.1) ; pour
  retirer une annotation d'une frontière intérieure, le moteur tronque
  d'abord à cette frontière, dont les annotations sont gardées ;
- `end_event(cause, author)` — fixe la fin du dernier événement (locution
  ou silence), qui n'en a pas encore ;
- `delete_after(marker)` — tronque l'événement qui contient le marqueur à
  sa frontière (`cuts[:b]`, `text[:cuts[b-1]]`, durée b, annotations des
  ticks k < b gardées) et supprime tous les événements suivants ; un
  marqueur `(i, 0)` supprime l'événement i entier. Un événement tronqué
  perd sa fin : il redevient le dernier, en cours ; un événement gardé
  entier garde la sienne.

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
(insertion au dernier tick). Plusieurs annotations peuvent partager une
position ; elles sont rendues par ordre d'auteur. À la troncature au
marqueur `(i, b)`, une annotation est gardée si et seulement si k < b.

Contrôles du transcript du moteur : l'auteur est connu et perçoit
l'annotation ; la visibilité de l'annotation est incluse dans celle de
l'événement ; un octroi ou une révocation référence un document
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
  `add_locution(speaker, raw_text)`, et `extend_locution(raw_text)` qui
  renvoie la partie canonique ajoutée `(texte, bornes)`, exactement ce qui
  sera transmis aux copies ; `extend_locution_canonical` remet une partie
  déjà canonique, la fin d'un texte humain gardée par une insertion
  (4.4) ;
- le **présent** (`present`, initialement `Marker(-1, 0)`) et
  `commit_to(marker)`, monotone : le présent ne recule jamais. **À la
  jonction de deux événements, le présent est nommé au début du suivant**,
  `(i + 1, 0)` plutôt que `(i, durée)`, dès que celui-ci existe — quand la
  diffusion atteint la fin d'un événement déjà suivi, ou quand un
  événement est créé au présent. La première frontière à partir du
  présent n'est ainsi jamais la fin d'un événement déjà suivi : une
  action au présent ne dépile pas ce qui vient d'y commencer (4.4). Les
  comparaisons au présent se font sur ce nom canonique ;
- `delete_after` refuse un marqueur antérieur au présent : on ne supprime
  jamais du contenu commité ; si le présent pointait sur un événement
  supprimé, il est réexprimé à la fin de l'événement précédent ;
  `remove_annotation` refuse une annotation déjà entendue (frontière au
  présent ou avant) ;
- la validation (2.5, 2.6) ;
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

Format texte par défaut (`TextFormat`) :

| Élément | Gabarit |
| --- | --- |
| Locution | `[{name} parle]` puis le texte |
| Silence | `[Silence {seconds:.1f} s]` |
| Lever / baisser la main | `[{name} lève la main]` / `[{name} baisse la main]` |
| Demande / annulation d'aparté | `[{name} demande un aparté]` / `[{name} annule sa demande d'aparté]` |
| Début d'aparté | `[Aparté : {names}]` |
| Ajout / retrait d'un participant | `[{name} rejoint l'aparté]` / `[{name} quitte l'aparté]` |
| Fin d'aparté | `[Fin d'aparté]` |
| Octroi / révocation de document | `[Le document "{document}" est remis à : {names}]` / `[… est retiré à : {names}]` |

Conventions : `{name}` est le nom d'affichage, préfixé `MJ ` pour le MJ, y
compris dans les listes ; `{names}` est une liste séparée par `, `, toujours
précédée d'un deux-points ; les événements sont assemblés par un retour à
la ligne (`event_separator`) : une ligne par événement ; dans une locution, les annotations visibles du participant sont
insérées à la frontière qu'elles ferment, séparées par une espace ; dans
un silence, une annotation visible le coupe à sa frontière — le silence
écoulé, la balise, puis le silence qui reprend
(`[Silence 2.3 s] [Benjamin lève la main] [Silence 1.0 s]`) ; un ajout à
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
- **La fin non entendue d'une locution est jetée** quand on coupe la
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
| `ADD_LOCUTION` | `(speaker, text, cuts, visibility)` — contenu canonique |
| `ADD_SILENCE` | `(ticks, visibility)` |
| `EXTEND_LOCUTION` | `(text, cuts)` — partie canonique : un morceau entier (voie spéculative) ou un seul tick (voie réactive) |
| `EXTEND_SILENCE` | `(ticks,)` |
| `ADD_ANNOTATION` | `(type, author, visibility, content, payload)` |
| `REMOVE_ANNOTATION` | `(type, author)` — voie spéculative uniquement |
| `END_EVENT` | `(cause, author)` — la fin du dernier événement ; sur la voie réactive, avec le dernier tick de l'événement, après les annotations qui le ferment, ou aussitôt si ce tick est déjà diffusé |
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

Payloads : `ASIDE_START` — `participants` (liste, MJ compris) ;
`ASIDE_ADD` / `ASIDE_REMOVE` — `participant` ; les autres actions n'en
ont pas. Correspondance avec le transcript :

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

**Moteur → participant** (`EngineMessage`) :

- `OPERATION` — `data` porte la `ReplicaOperation` ; une `TRUNCATE` ou une
  `REMOVE_ANNOTATION` est refusée à la construction (append-only : ce qui
  est entendu ne se défait pas) ;
- `HAS_FLOOR` — « tu as la parole », sans donnée : le moteur accorde la
  parole demandée par `take_floor`.

**Participant → moteur** (`ParticipantMessage`) :

- `LOCUTION` — un morceau de texte brut, par mots complets ; seul celui qui
  a la parole en envoie ;
- `ACTION` — une `ParticipantAction` du catalogue (3.3), `stop_speaking`
  compris.

**Diffusion tick par tick.** Le moteur transmet à la voie réactive une
opération par tick, au rythme du présent : `ADD_SILENCE(1)` puis
`EXTEND_SILENCE(1)` pour un silence ; `ADD_LOCUTION` avec le premier tick
puis `EXTEND_LOCUTION` avec chaque tick suivant pour une locution ; une
annotation visible juste après l'opération du tick qu'elle ferme. Le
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
  les messages du moteur (applique les opérations à sa copie, compte les
  `HAS_FLOOR`) puis émet les étapes de son script dont le marqueur est
  couvert par sa copie (`HumanScriptStep(at, message)`), une fois chacune,
  dans l'ordre ; `run(stop)` le fait jouer en temps réel, dans son propre
  fil.
- `ScriptedSpeculativeParticipant` — `generate()` renvoie les segments
  scriptés dans l'ordre ; `ask()` renvoie les actions scriptées
  `(événement, frontière, espèce, payload)` couvertes par le lot, chacune
  une seule fois. Traces : `received`, `asks`, `generates`.

## 3.7 Exemple d'échange

Alice (MJ, humaine), Benjamin (humain), Zorro (LLM) ; silence par blocs de
X = 10 ticks, lots de M = 5 ticks ; Zorro met 0,3 s à répondre. Les cas
détaillés sont dans `doc/moteur-cas.md`. Cet échange est rejoué par le
moteur, en temps virtuel : test `test_engine/test_exchange.py`, démo
`demos/demo_exchange.py`.

1. **Ouverture.** Le moteur crée le silence 0 (10 ticks). Zorro reçoit
   `ADD_SILENCE(10)` et la demande `ask(0, 0, 5)` ; il répond `[]`, le
   marqueur d'anticipation passe à (0, 5), puis `ask(0, 5, 10)`. En
   parallèle, Alice et Benjamin reçoivent `ADD_SILENCE(1)` au présent
   (0, 1), puis `EXTEND_SILENCE(1)` à chaque tick.
2. **Alice demande la parole** au présent (0, 3). Le moteur la lui accorde :
   il tronque au présent (`delete_after((0, 3))`, Zorro reçoit
   `TRUNCATE((0, 3))`, la réponse de Zorro à `ask(0, 5, 10)` sera ignorée),
   fixe la fin du silence (`END_EVENT` : `take_floor`, Alice), envoie
   `HAS_FLOOR` à Alice et attend son texte ; l'anticipation est en pause.
3. **Alice envoie `Bonjour⍽!`.** Locution 1, ticks `B|onj|our⍽!` ; le
   présent passe à (1, 0). Zorro reçoit la locution entière et
   `ask(1, 0, 3)` ; il répond `[]`, l'anticipation passe à (1, 3), et la
   locution est diffusée aux humains tick par tick (`ADD_LOCUTION` avec
   `B`, `EXTEND_LOCUTION` avec `onj`, …).
4. **Alice envoie ` Comment allez-vous⍽?`** pendant la diffusion. La
   locution est prolongée (ticks 3 à 8 : ` C|omm|ent| all|ez-v|ous⍽?`) ;
   Zorro reçoit `EXTEND_LOCUTION` et `ask(1, 3, 8)`.
5. **Zorro lève la main à la frontière 6** (après « Comment »). Le moteur
   tronque à (1, 6), ajoute l'annotation `HAND_RAISE` de Zorro, puis
   rajoute la fin du texte d'Alice (` allez-vous⍽?`) : Zorro reçoit
   `TRUNCATE((1, 6))`, `ADD_ANNOTATION`, `EXTEND_LOCUTION`, puis
   `ask(1, 6, 9)` sur la fin. Les humains reçoivent l'annotation juste
   après le tick 5 (`ent`).
6. **Alice envoie `stop_speaking`.** Quand l'anticipation atteint la fin de
   la locution, le moteur crée le silence 2 ; Zorro reçoit `ADD_SILENCE(10)`
   et les demandes sur ses lots.
7. **Zorro prend la parole à la frontière 4 du silence.** Le moteur tronque
   le silence à (2, 4) (Zorro reçoit `TRUNCATE((2, 4))`), en fixe la fin
   (`take_floor`, Zorro) et appelle
   `generate()` ; Zorro renvoie `Je m'appelle Zorro.` (final). Locution 3
   (8 ticks), transmise à Zorro avec la demande sur ses lots — le locuteur
   est interrogé sur sa propre locution. Si la réponse de `generate` tarde,
   le présent attend à (2, 4).
8. **Benjamin prend la parole** pendant la diffusion de la locution 3, au
   présent (3, 2). Le moteur tronque au présent : la fin non entendue de la
   locution de Zorro est jetée (`TRUNCATE((3, 2))`), la locution reçoit sa
   fin (`take_floor`, Benjamin), puis il envoie `HAS_FLOOR` à Benjamin.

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
  (`Engine.anticipation`) : tout ce qui le précède est entièrement
  anticipé — généré et réglé auprès des participants LLM (lots, actions).
  Elle prolonge le silence, demande les segments, pose les lots,
  matérialise les actions LLM.

**Règle :** le présent ne dépasse jamais le marqueur d'anticipation. Quand
le présent l'a rattrapé, la diffusion attend.

Principe : le moteur utilise **dès que possible** l'information dont il
dispose, pour anticiper ou pour annuler une anticipation.

**Initialisation** (`start`) : le silence d'ouverture (X ticks) est créé,
le présent et le marqueur d'anticipation sont placés à (0, 0). Le silence
d'ouverture n'est pas un cas à part : il est anticipé et diffusé comme tout
silence.

**État du moteur.** La **parole** est tenue hors du transcript (`_floor`) :
à qui, depuis quelle frontière, et l'index de sa locution une fois
commencée. Le locuteur est celui qui a la parole, tant que sa locution
n'a pas de fin (spec I.2) ; une fin signalée avant toute parole rend la
parole. Tenue hors du transcript, elle survit à une
coupure qui dépile sa locution (4.4). S'y ajoute l'**état déclaré** de
chaque humain (`_declared`, spec II.1) : les axes — main, demande
d'aparté — qu'il a posés par ses gestes.

**L'écrivain.** Toute mutation du transcript passe par le
`TranscriptWriter` (`writer.py`), qui la transmet aussitôt aux copies des
participants spéculatifs (3.2) : ajout ou `SKIP` pour un nouvel événement,
extension aux seules copies qui portent le dernier événement, annotation
et retrait à celles qui la voient, troncature à toutes. La voie réactive,
elle, est diffusée tick par tick (`tick_operations`, 3.4).

## 4.2 Partie réactive

- **Diffusion.** Pour chaque tick, si le marqueur d'anticipation est au-delà
  et qu'aucune attente de rythme n'est en cours : avancer le présent
  (`commit_to`), envoyer les opérations du tick à chaque participant
  réactif (3.4), puis attendre la durée du tick (y compris après le dernier
  tick d'un événement). Le présent prend le nom canonique de l'instant
  (2.7).
- **Prise de parole humaine** (`take_floor`). Le moteur décide de donner la
  parole — il la refuse si le demandeur a déjà la parole ou s'il est gelé ;
  deux demandes reçues ensemble passent par l'`ArbitrationPolicy`. À la
  décision, c'est une action de coupure au présent (4.4) : troncature,
  mise en conformité avec l'état déclaré, puis `HAS_FLOOR` ; le moteur
  attend la `LOCUTION`, présent gelé, anticipation en pause. Une
  `take_floor` reçue avant la diffusion du premier tick du silence qui suit
  une locution ne crée pas de silence : la nouvelle locution suit
  directement. Le silence tronqué garde au moins les ticks déjà diffusés.
- **Pilotage d'un aparté par un MJ humain.** Une coupure au présent, comme
  une prise de parole, validée contre l'état au présent (4.4). Des
  coupures humaines valides reçues ensemble — prises de parole, action
  d'aparté — passent par l'`ArbitrationPolicy` : une seule est retenue.
  Une coupure invalide, ou sans objet (reprendre une parole qu'on a
  déjà), n'entre pas en compte.
- **Texte humain** (`LOCUTION`). Le premier morceau crée la locution de
  celui à qui la parole est accordée ; les suivants la prolongent. Le
  contenu étant connu, l'anticipation avance dès les lots réglés (sans
  participant LLM, dès la réception).
- **Fin de parole humaine** (`stop_speaking`, `start_silence`). La
  locution se termine à la fin du texte transmis — sa fin est
  `STOP_SPEAKING`, ou `START_SILENCE` quand l'interface a constaté
  l'inactivité de l'humain (spec II.1) ; le silence suivant est créé dès
  réception, en avant du présent si la diffusion n'est pas terminée — la
  diffusion de la locution n'est pas interrompue. Sans texte, la parole
  accordée est rendue. Une fin reçue après qu'une coupure a retiré la
  parole est ignorée.
- **Messages hors tour.** Une `LOCUTION` ou une fin de parole d'un
  participant qui n'a pas la parole est ignoré, et journalisé en info :
  c'est une situation normale — un humain qui a perdu la parole peut
  encore taper (spec II.1).
- **Gestes humains** (main, demande d'aparté, spec II.1). Un geste se
  valide contre l'état déclaré (`gesture_invalid_reason`) et le modifie ;
  puis le moteur agit, sans action de coupure (4.4), à la première
  frontière permise à partir du présent : au présent, ou à la frontière
  entre mots suivante si le présent est au milieu d'un mot. Cette
  frontière se lit sur le transcript tel qu'il est : la fin d'une locution
  déjà coupée par anticipation en est une ; si le présent est au début
  d'un événement, c'est une frontière de cet événement (2.7). L'inscription elle-même est la
  mise en conformité (4.4).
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
  l'événement — le locuteur compris ; sans participant à interroger, ou
  sur un événement d'aparté, le marqueur passe à la fin de l'événement.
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
  - parole accordée à un LLM : `generate()` pour son premier segment
    (sans attendre la politique) ; un premier segment vide est un
    renoncement ;
  - après un silence : `extend_silence(X)` ;
  - après une locution terminée (sa fin est fixée : `stop_speaking`
    humain, segment final, `start_silence`) : un silence de X ticks ;
  - après une locution LLM non terminée : `generate()` pour le segment
    suivant ;
  - après une locution humaine non terminée : rien, on attend le texte ;
  - après un événement d'aparté : un silence de X ticks, visible des
    membres de l'aparté en cours, de tous hors aparté — sans consulter la
    politique : un aparté commence et finit par un silence (spec I.8),
    c'est sa structure, pas de l'anticipation.
- **X est un multiple de M**, pour que les lots d'un silence soient
  complets.
- **Pendant l'attente d'une `LOCUTION` humaine**, l'anticipation est en
  pause : elle a besoin du contenu, qui est justement ce qu'on attend.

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
gardées ; parmi les actions de coupure, `take_floor` l'emporte sur
`start_silence`, puis l'`ArbitrationPolicy` départage. Une action humaine
au présent l'emporte sur une coupure LLM à la même frontière : elle est
simplement le premier événement atteint.

**Effets** (`_act(frontière, insertions, coupure)`), dans l'ordre :

1. **Ce qui est gardé** — sans action de coupure seulement : la fin du
   texte humain qui contient la frontière, qu'une insertion ne jette pas
   (spec I.3). Une locution humaine, elle, ne commence jamais à la
   frontière d'une action : elle commence au présent, qui est alors nommé
   à son début (2.7).
2. **Troncature** (`_cut`) — `delete_after(frontière)` (`TRUNCATE` aux
   copies LLM), demandes annulées ou raccourcies (4.3), marqueur
   d'anticipation ramené au plus tard à la frontière. La parole prise par
   un LLM au-delà de la frontière est jetée ; à la frontière même, elle est
   gardée (les actions d'une même frontière sont indépendantes), et sa
   locution, dépilée, sera régénérée avec l'annotation en contexte (spec
   III.1). Une locution LLM dont le texte est tronqué n'est plus terminée :
   sa suite sera générée.
3. **Mise en conformité avec l'état déclaré** (`_conform`, spec II.1) —
   pour chaque humain et chaque axe qui diffère entre l'état déclaré et
   l'état à la fin du transcript : si l'annotation qui a basculé l'axe est
   à la dernière frontière et pas encore entendue (frontière après le
   présent), elle est retirée (`remove_annotation`) ; sinon l'annotation
   qui rétablit l'axe est inscrite. Ainsi une inscription jetée par une
   coupure est refaite à la frontière de la coupure, et un geste annulé
   avant d'être entendu ne laisse pas de trace.
4. **Insertions LLM** — une annotation par action d'insertion retenue.
   Une annotation inscrite au présent est aussitôt envoyée à la voie
   réactive (le tick qu'elle ferme est déjà diffusé).
5. **Restauration ou coupure.** Sans coupure, la fin du texte humain est
   remise telle quelle (contenu canonique, ni re-normalisé ni re-découpé),
   et une nouvelle demande porte sur sa suite. Avec une coupure : `take_floor` accorde la
   parole (`HAS_FLOOR` pour un humain, `generate()` pour un LLM, sans
   étape de décision) ; `start_silence` termine la locution LLM à la
   frontière ; une action d'aparté ajoute l'événement d'aparté, et
   personne n'a plus la parole. Toute coupure fixe la fin de l'événement
   qu'elle termine — l'action et son auteur —, sauf s'il en a déjà une :
   une locution achevée et gardée entière garde sa fin `STOP_SPEAKING`
   (cas 4 de moteur-cas : une prise de parole juste après la fin d'une
   locution ne la coupe pas).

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
d'aparté, instantané et visible de tous ; personne n'a plus la parole
(spec I.8 : un aparté commence sans locuteur, et à sa fin personne n'a la
parole). La production ouvre ensuite un silence de X ticks avec la
nouvelle composition : visible des membres pendant l'aparté, de tous
après sa fin. Un MJ humain agit au présent, comme pour prendre la parole ;
un MJ LLM, à la frontière de son choix, même au milieu d'un mot (spec
I.4). À une même frontière,
une action d'aparté est une coupure comme une autre (spec I.6) :
`start_silence` lui cède, et l'`ArbitrationPolicy` la départage d'une
prise de parole de même nature (humaine ou LLM). L'état des mains porté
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
  Réinterrogée à chaque pas du moteur ; par défaut `LeadAnticipation(2X)`
  : produire tant que l'anticipation a moins de 2X ticks d'avance sur le
  présent.
- `ArbitrationPolicy` — départage des actions de coupure de même nature à
  une même frontière ; consultée seulement entre plusieurs candidats ; par
  défaut `UniformArbitration(seed)`, tirage uniforme reproductible.
- `NumberConverter` — passé au `Transcript`.

## 4.6 Architecture : un moteur sans entrées-sorties, des pilotes

Le moteur est une **machine à états pure** : il n'attend jamais et
n'appelle jamais rien de bloquant. `start()` puis `handle(événement)`
renvoient des **ordres** (`signals.py`) :

- événements : `MessagesReceived` (messages des participants réactifs
  reçus ensemble), `AskAnswered` et `SegmentGenerated` (réponse à la
  demande n° k), `WaitElapsed` (fin d'une attente de rythme) ;
- ordres : `SendToReactive` (opération ou `HAS_FLOOR` sur un relais),
  `ApplyToSpeculative` (opération à une copie LLM), `Ask` et `Generate`
  (poser la demande n° k), `Cancel` (annuler la demande n° k), `Wait`
  (attendre une durée).

Après chaque événement, le moteur fait avancer ses deux parties tant
qu'elles progressent : la partie spéculative d'abord (poser un lot,
franchir la fin d'un événement, produire la suite), puis la diffusion.

Un **pilote** exécute ces ordres et rapporte les événements :

- le **pilote en temps virtuel** (`VirtualPilot`, `virtual_pilot.py`) —
  horloge simulée, latences des LLM scriptées, aucune attente réelle :
  déroulés reproductibles à l'octet, pour les tests et les démos. Chaque
  participant LLM a sa file, traitée dans l'ordre ; une demande annulée
  qui n'a pas commencé est retirée de la file. En mode parallèle
  (`parallel=True`), les files avancent en même temps, chacune dans son fil,
  et les réponses sont rapportées dans l'ordre des files : même déroulé
  qu'en séquentiel, mais de vrais LLM sont interrogés ensemble. Le temps de
  calcul ne compte pas dans le temps virtuel : la partie avance au plus vite
  (régime sans humain) ;
- le **pilote temps réel** (`RealTimePilot`, `realtime_pilot.py`) —
  attentes réelles. Le moteur n'est touché que par le fil qui appelle
  `run` ; les autres fils lui rapportent par une file :
  - une **file par participant LLM**, traitée dans l'ordre par un fil :
    les opérations, puis les demandes ; la copie d'un participant est
    ainsi toujours à jour quand une demande lui est posée, et annuler une
    demande consiste à la retirer de la file si elle n'a pas commencé ;
  - un **fil lecteur par relais réactif**, qui rapporte les messages du
    participant par lots.

  Une attente de rythme est datée de l'échéance de l'attente précédente,
  non de son traitement : un léger retard du pilote ne s'accumule pas sur
  la diffusion. Le rattrapage est borné : si l'échéance est déjà passée
  quand l'attente est programmée (plus d'un tick de retard), elle repart
  de l'instant présent, sans rafale de ticks. Un LLM lent, lui, ne
  provoque aucun rattrapage : la diffusion attend l'anticipation (4.1),
  et reprend à l'arrivée de la réponse. Une exception d'un participant arrête
  le pilote et est relevée par `run` ; `stop()` l'arrête depuis n'importe
  quel fil. C'est la couche d'asynchronisme du moteur : les méthodes du
  participant restent synchrones (3.5). Un participant réactif scripté se
  joue en temps réel dans son propre fil (`ScriptedReactiveParticipant.run`).

Le moteur journalise en warning les anomalies (action LLM invalide, geste
incohérent avec l'état déclaré, message d'un participant inconnu), en info
les situations normales qu'il ignore (message hors tour).

# 5. Organisation du code

- `jidar.transcript` — `model/` (`entities.py`, `core.py`, `transcript.py`),
  `cut_points.py`, `vowel_sounds.py`, `normalization.py`, `pacing.py`,
  `presentation.py`.
- `jidar.protocol` — ce que le moteur et les participants s'échangent
  (3) : `action.py` (le catalogue), `operation.py` (les opérations de
  copie), `reactive.py` (les messages de la voie réactive), `relay.py`
  (le relais et sa file, `BatchQueue`), `speculative.py` (le protocole
  de la voie spéculative, `LlmSegment`, `Interruption`).
- `jidar.participants` — ceux qui jouent : `scripted_human.py` et
  `scripted_llm.py` (les doubles scriptés, 3.6), `llm/` (`actions.py`,
  `prompt.py`, `sheet.py`, `participant.py`, 7).
- `jidar.inference` — `service.py` (l'interface du service d'inférence),
  `fake.py` (son double déterministe), `sglang.py` (l'adaptateur SGLang), 7.
- `jidar.engine` — `engine.py` (le moteur), `actions.py` (règles des
  actions et des gestes), `writer.py` (l'écrivain et la diffusion tick
  par tick), `policies.py`, `signals.py` (événements et ordres),
  `jobs.py` (le travail d'un participant LLM, commun aux pilotes),
  `virtual_pilot.py`, `realtime_pilot.py` (4) ; les pilotes sont exportés
  par `jidar.engine`.
- `data/` — les données hors du code (7.5) : fiches des modèles
  (`modeles/`), consignes (`consignes/`), profils (`profils.md`).
- `demos/` — `demo_transcript.py` (le transcript), `demo_speculation.py`
  et `demo_exchange.py` (le moteur en temps virtuel), `demo_engine.py` (une
  scène en temps réel), `demo_llm.py` (des LLM réels sur SGLang) ;
  `tests/` — miroir de `src/`.

# 6. Écarts connus avec le code

À résorber ; chaque point disparaît de cette liste quand le code est
aligné.

- **Participant LLM (section 7).** Codé, avec deux manques : le MJ LLM n'a
  pas encore de section de consignes (la fiche ne lui donne que le tronc
  commun), et le pilotage des apartés ne lui est pas proposé (7.4) ; les
  échéances du travail de fond attendent la phase 4b.
- **Documents.** Le transcript les porte (stockage à part, annotations
  d'octroi et de révocation, état des accès, rendu), mais le protocole ne
  permet pas de les piloter : reporté (spec annexe C). Ce support est
  provisoire et sera revu avec les décisions.

# 7. Participant LLM et service d'inférence (phase 4a)

Conception arrêtée avec Benjamin le 12 novembre 2026, codée le 13.
Attentes envers le service, format des prompts et choix provisoires :
`doc/service-llm.md`. Règle directrice : changer de modèle ou de serveur ne
touche ni au moteur, ni au participant LLM.

## 7.1 Trois couches

- **`LlmParticipant`** — implémente `SpeculativeParticipant` (3.5). Il tient
  sa copie, le profil du participant, la fiche du modèle (7.5) et ses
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

- `tokenize(text) -> list[int]` — un morceau de texte, avec cache : le même
  texte n'est jamais tokenisé deux fois ; `detokenize(tokens)`, pour les
  traces.
- `chat_skeleton(options) -> ChatSkeleton` — les textes du gabarit de chat du
  modèle autour des messages (7.3).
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
Une fin de tour sur le dernier token permis est reconnue même rapportée en
fin `length`. `/tokenize` pour les morceaux et pour
découvrir le gabarit (`check_skeleton` vérifie que l'assemblage par morceaux
redonne le rendu du serveur). Priorités sans
préemption et annulation vérifiées sur la machine de Benjamin
(`exps/sglang_priorite/`).

## 7.3 Construction des prompts (forme A)

- **Messages** (`doc/service-llm.md`, § 3) : système = consignes génériques
  (fichier désigné par la fiche) ; utilisateur = profil du participant, la
  ligne « Transcript de la partie, jusqu'à l'instant présent : », le
  transcript, la balise de tâche ; assistant = pré-remplissage éventuel.
- **Gabarit découvert, pas réécrit.** Au démarrage, le service rend une
  conversation factice contenant des marqueurs (gabarit du modèle, options de
  la fiche : raisonnement désactivé) et la découpe autour d'eux : textes
  avant le système, entre système et utilisateur, entre utilisateur et
  assistant (ouverture de la réponse).
- **Tokenisation par morceaux** : les textes du gabarit, les consignes et le
  profil sont tokenisés d'un bloc ; le transcript et les balises, **mot par
  mot** (un mot avec les blancs qui le précèdent) ; puis les listes sont
  mises bout à bout. Le découpage d'un événement ne change pas quand il
  s'allonge : le début du prompt est stable par construction, et seuls les
  mots nouveaux sont tokenisés. Seuls l'espace et le retour à la ligne
  séparent les mots (pas les espaces insécables, spec I.4). Les tokens de
  chaque événement rendu sont gardés tant que l'événement ne change pas : le
  participant les oublie pour les événements que ses opérations de copie
  touchent.
- **Transcript** : rendu de la copie (2.9) jusqu'à un marqueur, plus les
  pensées du participant à leur place (spec III.4) : le silence est figé à
  son début, la ligne `[Yoko - pensée]` porte les tokens de la pensée tels
  que générés (un par tick), les annotations perçues s'y insèrent à leur
  frontière, et le silence reprend après une pensée finie.
- **Lot** : chaque fin est construite en entier ; le tronc est leur plus
  long préfixe commun, qui s'arrête donc à la **dernière frontière entre
  mots avant le début du lot** : un mot coupé au début du lot est tokenisé
  entier avec chaque fin. La fin k : le texte jusqu'à la frontière k (sans
  les annotations de cette frontière, 3.5), un retour à
  la ligne, puis `<agir> {nom}, à cet instant ({état}) :`, la liste numérotée
  des actions possibles à cette frontière (spec I.7) et « Réponds par un
  seul chiffre. » (forme `liste_etat` ; d'autres formes selon la fiche).
  L'état dit qui parle, si c'est en plein mot, ou depuis combien de temps
  dure le silence.
- **Génération** : le transcript finit par la locution (ou la pensée) en
  cours, au moins son en-tête `[{nom} parle]`, suivie du marqueur
  `<ta parole>` (`<ta pensée>`) ; puis la balise `<parler> {nom}` (ou
  `<penser> {nom}`). La réponse est pré-remplie avec les derniers mots ou
  balises du transcript (douze, fiche), à travers les lignes, retours à la
  ligne gardés ; un token de pensée y compte pour un mot. Elle commence par un
  mot et finit à la fin du transcript, sans espace finale (les tokens portent
  l'espace qui les précède). Une parole générée commence obligatoirement par une
  espace (contrainte `( {jeu de caractères})?`) : elle ne peut pas prolonger
  le dernier mot (« chat » → « chaton »), puisqu'un segment ne s'arrête
  jamais en plein mot. Une pensée n'a pas cette contrainte : flux de tokens
  coupé n'importe où, elle peut reprendre en plein mot.

## 7.4 Le participant LLM

**`ask(event_index, start, end)`** — résout le lot entier avant de
répondre :

1. construire le tronc et une fin par frontière de `]start, end]` ;
2. `score` avec tous les chiffres pour candidats ; garder les numéros des
   actions possibles, renormaliser (la masse tombée ailleurs est un
   indicateur de diagnostic) ;
3. corriger le **moment** d'agir, pas le choix de l'action (spec III.2) :
   avec h = 1 − p(rien) et q(a) = p(a) / h pour a ≠ rien, l'exposant k de la
   fiche donne 1 − h' = (1 − h)^k, puis p'(rien) = 1 − h' et
   p'(a) = h' · q(a) ; autrement dit p'(rien) = p(rien)^k, les autres actions
   se partageant le reste dans leurs proportions. Puis tirer frontière par
   frontière, dans l'ordre ;
4. à la première action tirée :
   - une action du catalogue (I.7) : la renvoyer (`Interruption`) ; le lot
     s'arrête là ;
   - **commencer à penser** (silence) : la pensée commence aussitôt ; le
     participant génère ses premiers tokens (un par tick restant du lot,
     spec III.4), puis se réinterroge sur la suite du lot, la pensée
     désormais dans son contexte ; pendant la pensée, les actions possibles
     comprennent « arrêter de penser » ;
   - **arrêter de penser** : de même, il se réinterroge sur la suite du lot,
     où il ne pense plus ; les tokens de pensée déjà générés au-delà sont
     jetés.

   Pendant une pensée, chaque lot commence par générer les tokens de pensée
   de ses ticks, pour que chaque fin les contienne jusqu'à sa frontière ; la
   pensée s'arrête aussi d'elle-même quand le modèle émet sa fin de tour.

   Penser et arrêter de penser n'existent que pour lui : le moteur ne les
   voit jamais (spec III.4). Il ne répond au moteur qu'une fois le lot
   entièrement résolu, toutes ses requêtes internes portant l'échéance du
   lot.

**`generate()`** — demande N tokens (fiche), coupe à la dernière frontière
entre mots ; `final` si le modèle a émis sa fin de tour dans ce qu'on garde.
Sans mot entier, il redemande avec deux fois plus de tokens, jusqu'à 8 N,
puis renonce (segment vide final). Un segment vide n'est permis que final
(3.5). Le premier segment ne commence pas par une espace, les suivants si.

**`cancel(request_id)`** — déclenche le jeton de la demande si elle est en
cours ; sinon la note, et son appel lèvera `RequestCancelled` dès l'entrée
(7.2, 7.6).

**Actions envisageables** (spec I.7, III.4) : « ne rien faire » en tête ;
prendre la parole (ou commencer un silence, sur sa propre locution) ; aux
frontières entre mots et dans les silences, lever ou baisser la main,
demander ou annuler un aparté (joueurs) ; dans un silence, penser ou
arrêter de penser. Le pilotage des apartés par un MJ LLM n'est pas encore
proposé (6).

**Pensées** : tenues par le participant, ancrées à des marqueurs de sa copie,
rendues dans son transcript à leur place (`[Yoko - pensée] …`) ; repliées
avec l'anticipation quand celle-ci est jetée — une pensée qui commence au
marqueur même de la troncature reste, vide : l'action d'un autre à cette
frontière ne l'annule pas (spec I.3).

## 7.5 Fiche du modèle

Un fichier TOML par modèle, en données (`data/modeles/`) ; les textes sont
des fichiers à part, hors du code : consignes (`data/consignes/`, une
section par partie, choisies selon le rôle), profils (`data/profils.md`).

- modèle servi, options du gabarit de chat (raisonnement désactivé) ;
- fichier de consignes ; forme de `<agir>` ; libellés des actions (« penser »
  en réflexion longue pour Gemma) ;
- réglages de tirage (température, top-k, top-p), contrainte de caractères ;
- exposant correctif k (spec III.2, 7.4) ; N, la taille d'un segment.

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
