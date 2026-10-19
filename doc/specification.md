# Spécification — Système de jeu de rôle assisté par LLM

**Statut :** document vivant. Il décrit l'état courant du système ; son
historique est dans git.

**Portée :** ce document décrit le fonctionnement du système — ce que les
participants perçoivent et peuvent faire, les mécaniques et les
comportements attendus. Il ne décrit pas l'implémentation : la référence
technique (structures de données, protocole, moteur) est
`doc/conception.md`, qui renvoie aux sections de ce document. Les
comportements du moteur, cas par cas, sont dans `doc/moteur-cas.md`.

## 0. Objectif et principes fondateurs

### 0.1 Objectif du projet

Permettre à des humains et des agents LLM de jouer ensemble à un jeu de
rôle sur table, en reproduisant autant que possible la sensation d'un
dialogue vécu en temps réel — et non un échange de messages à la manière
d'un forum. Cela implique en particulier : la possibilité de couper la
parole (à un humain comme à un agent), la perception du temps qui passe (y
compris pendant les silences), la possibilité de demander la parole sans
la couper, et des connaissances ou accès différenciés entre participants
(documents privés, informations asymétriques, apartés).

### 0.2 Participants

Un participant est soit un agent LLM, soit un humain, jouant un personnage
joueur (PJ) ou le maître de jeu (MJ). Le système ne distingue pas
fondamentalement un agent d'un humain dans le modèle du transcript : les
deux sont soumis aux mêmes mécaniques — c'est tout l'objet de la Partie I.
Les différences de traitement relèvent des Parties II et III.

Chaque partie possède un unique MJ (humain ou agent) et N joueurs (humains
ou agents), N ≥ 1.

### 0.3 Conventions de nommage

Tout texte destiné à être lu par un participant — contenu d'une locution
ou message d'interface inséré dans le flux (annonce d'un silence, d'un
aparté) — est rédigé en français. Les identifiants techniques (types
d'événements, noms d'actions, champs de structures de données, concepts
internes non affichés tels quels) sont en anglais.

### 0.4 Les quatre activités du système

Le système est destiné à servir quatre activités distinctes, qui
s'articulent entre elles :

- **Écriture de scénario** — production, en amont de toute partie, du
  graphe de connaissance d'un MJ (trame, lieux, personnages, enjeux).
  Activité itérative, jamais strictement achevée.
- **Maîtrise de scénario** — un MJ fait vivre un scénario existant à des
  joueurs, à travers les mécaniques de la Partie I. Cela suppose en
  général un scénario déjà écrit (et amendable en cours de partie).
- **Simulation de joueur** — un agent LLM tient le rôle d'un joueur plutôt
  qu'un humain. Au niveau du transcript, cela ne change rien ; l'usage
  propre de cette activité est de servir de testeur (voir ci-dessous).
- **Validation de scénario** — boucle itérative des trois activités
  précédentes : un scénario écrit est maîtrisé pour des joueurs simulés,
  la partie est analysée, le scénario est amendé en conséquence. Ce cycle
  se réitère jusqu'à l'obtention d'un scénario jugé robuste, avant d'être
  proposé à de véritables joueurs. Le détail du mécanisme d'analyse et de
  révision post-partie reste à spécifier (Annexe C).

---

# Partie I — Interface participant / système

Cette partie décrit intégralement ce qu'un participant, quelle que soit sa
nature, peut percevoir et faire. Rien ici ne dépend de si le participant
est un humain ou un agent LLM — cette question est traitée dans les
Parties II et III, qui ne font qu'implémenter ce contrat.

### I.1 Transcript, événements, vue

Le **transcript** est la source de vérité de tout ce qui s'est passé dans
la partie. C'est une liste ordonnée d'**événements** structurés — pas une
simple chaîne de texte. Ce choix est motivé par des besoins qui
nécessitent de raisonner sur des données structurées : distinguer les
points de coupure valides, calculer des durées de silence, gérer des
visibilités différenciées par événement, permettre l'octroi ou le retrait,
à tout moment, de l'accès d'un participant à un document.

La liste des événements est **strictement séquentielle** : tout ce qui
arrive pendant un événement est une annotation rattachée à cet événement
(I.2) ; une action de coupure (prise de parole d'un tiers, aparté, I.6)
met fin à l'événement en cours, la suite est un nouvel événement. Il n'y a pas
d'horloge globale : la durée de chaque événement est exprimée en ticks
(I.3), et le temps de la partie en est entièrement dérivé.

Chaque événement porte une **visibilité** : l'ensemble des participants
pouvant le percevoir. Par défaut, un événement est visible par tous ; il
peut être restreint à un sous-ensemble (apartés).

Chaque participant détient sa propre copie du transcript, qui ne contient
que ce qui lui a été diffusé (I.3) et qui lui est visible. Le rendu de
cette copie en texte formaté (ex. `[MJ Alice parle]`, `[Silence 4.1 s]`)
est sa **vue**. Deux participants n'ont généralement pas la même vue. Le
rendu est une couche séparée et interchangeable : le format texte par
défaut est décrit dans la conception ; un autre consommateur (la
construction du prompt d'un participant LLM, une IHM) peut fournir le
sien.

### I.2 Événement principal et annotation

On distingue deux catégories d'événements.

Les **événements principaux** existent de plein droit dans la liste
ordonnée du transcript : locution (I.4), silence (I.5), et les événements
d'aparté (I.8) — déclenchement, ajout ou retrait d'un participant, fin.

Les **annotations** sont des contenus rattachés à un événement principal,
qui ne modifient ni ne rompent cet événement pour les participants n'y
ayant pas accès : lever ou baisser la main, demander ou annuler un aparté
(I.7), octroyer ou révoquer l'accès à un document (I.9). Ce sont les
actions d'insertion (I.6).

Une annotation porte :

- un type (`hand_raise`, `hand_lower`, `aside_request`,
  `aside_request_cancel`, `document_grant`, `document_revoke`) ;
- un auteur ;
- une visibilité propre, sous-ensemble de celle de l'événement auquel elle
  est rattachée, et qui inclut toujours son auteur ;
- un contenu propre ou des données structurées, le cas échéant (par
  exemple le document et ses destinataires pour un octroi).

L'annotation ne porte pas elle-même sa position : c'est l'événement
principal qui la contient qui la range à la frontière où elle a lieu
(I.3), à l'issue d'un tick.

Une annotation ne se rattache qu'à une locution ou à un silence — les
événements d'aparté, instantanés, n'ont pas de frontière intérieure. Une
annotation ne porte jamais elle-même d'autres annotations. Plusieurs
annotations peuvent avoir lieu à la même frontière (deux mains levées au
même instant) ; elles s'affichent alors par ordre d'auteur.

**Exemple.** Charlie dit : « J'accepte qu'on me bande les yeux mais pas
qu'on me lie les mains. » Au milieu de cette phrase, Benjamin demande
secrètement un aparté au MJ Alice.

Vue de Benjamin et d'Alice :
`[Charlie parle] J'accepte qu'on me bande les yeux [Benjamin demande un aparté] mais pas qu'on me lie les mains.`

Vue des autres participants :
`[Charlie parle] J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains.`

Il n'y a ici qu'un seul événement principal (la locution complète de
Charlie), portant une annotation `aside_request` positionnée à l'endroit
voulu — aucune duplication, aucune fausse impression de reprise de parole.

**Annotations parallèles invisibles entre elles.** Deux participants
peuvent produire, au même moment, des annotations mutuellement invisibles
(deux demandes d'aparté par exemple). La question de leur ordre relatif
ne se pose pas : elles ne seront jamais lues l'une à côté de l'autre. Plus
généralement, l'ordre total du transcript n'a de signification narrative
que projeté à travers la visibilité d'un participant donné.

La pensée d'un participant LLM n'est ni un événement ni une annotation :
elle n'existe pas dans le transcript (III.4).

### I.3 Diffusion, ticks et frontières

Le partage de la conversation aux participants s'appelle la **diffusion**.

Le **tick** est l'unité de diffusion : une portion atomique d'un
événement. La décomposition en ticks dépend du type d'événement :

- une locution est découpée par les mots, les syllabes et la ponctuation
  (I.4) — par exemple « J'aime les chatons » se divise en 7 ticks
  `J|'aime| l|es| ch|at|ons` ;
- un silence se divise en ticks de durée égale, paramètre du système
  (0,1 s par défaut) — un silence de 0,5 s compte 5 ticks ;
- un événement instantané (événement d'aparté) dure exactement un tick.

**Numérotation.** Les ticks d'un événement sont numérotés **à partir de
0** : un événement de n ticks a les ticks 0 à n − 1. Une **frontière** est
le moment entre deux ticks successifs ; les frontières d'un événement de n
ticks sont numérotées de 0 à n — la frontière b est entre le tick b − 1 et
le tick b (la frontière 0 est le début de l'événement, la frontière n sa
fin). Une position dans le transcript est un couple (événement,
frontière), appelé **marqueur**. Les actions des participants ont lieu aux
frontières.

**Durée des ticks.** Un tick de silence dure le paramètre du système. La
durée d'un tick de locution est donnée par une **politique de rythme**
interchangeable, qui peut se fonder sur le contenu du tick et sur sa
locution (longueur de la syllabe, ponctuation, fin de phrase) — jamais sur
les événements voisins. La politique par défaut attribue 0,1 s à chaque
tick.

**Le présent.** Le **présent** est la frontière « entendu » : le moment
jusqu'où la conversation a été diffusée aux participants humains, au
rythme du temps réel. Ce qui précède le présent est le **passé**,
immuable. Ce qui le suit est le **futur anticipé** : du contenu déjà
produit mais pas encore entendu — le texte d'un humain déjà saisi mais pas
encore diffusé, le texte généré par un LLM, le prolongement d'un silence.
Le futur anticipé peut être remis en cause par une action (I.4) ; le passé
jamais.

**Diffusion réelle et diffusion anticipée.** En théorie, la diffusion
révèle la conversation un tick après l'autre, en laissant à chaque
participant la possibilité d'agir à chaque frontière. En pratique :

- les participants humains reçoivent la conversation tick par tick, au
  rythme du présent — jamais de contenu au-delà du présent, donc jamais de
  contenu qui sera remis en cause ;
- les participants LLM reçoivent le contenu dès qu'il est produit, par
  blocs, y compris le futur anticipé : ils voient par exemple la locution
  d'un humain dès qu'elle est saisie, avant que les autres humains ne
  l'aient entendue. Il leur appartient d'agir de manière intègre — décider
  de leur action à chaque frontière sans tenir compte des ticks suivants.
  Quand une action remet en cause le futur anticipé, ils en sont informés
  (le contenu jeté leur est retiré).

**Toute action à une frontière remet en cause ce qui suit.** Le transcript
ne s'écrit qu'à sa fin : une action à une frontière du futur anticipé
(prendre la parole, lever la main, …) jette tout ce qui avait été anticipé
après elle. Prolonger la même locution ou le même silence est un simple
ajout. Le contenu produit par un humain n'est jamais jeté par une action
qui ne lui retire pas la parole (I.4).

### I.4 Locution

Une **locution** est l'ensemble du texte prononcé par un participant lors
d'une prise de parole, depuis le moment où il commence à parler jusqu'au
moment où il s'arrête (de lui-même, ou parce qu'on lui coupe la parole). Un
seul participant — le **locuteur** — a la parole à un instant donné.

Une locution est produite progressivement : son texte arrive par morceaux,
toujours coupés entre deux mots (un morceau ne finit jamais sur un mot
incomplet), et chaque morceau prolonge la locution. Le découpage en ticks
d'un mot terminé ne change jamais quand la locution se prolonge.

Avant toute diffusion, le texte d'une locution subit deux traitements :
une normalisation, puis un découpage en ticks.

Dans les exemples, `⍽` note l'espace insécable (U+00A0) et `|` les
points de coupure.

**Normalisation.**

- les espaces multiples sont réduits à un seul, les espaces de bordure
  sont retirés ;
- l'espace insécable est préservé à l'intérieur du texte : il n'est ni
  converti ni plié, il soude les caractères qu'il entoure (voir le
  découpage ci-dessous) ; il est retiré aux bordures comme tout espace ;
- les apostrophes droites et typographiques sont unifiées (`'`) ;
- les abréviations courantes sont développées, selon une table
  configurable : « M.⍽Dupont » ou « M. Dupont » → « Monsieur Dupont »,
  « Mme Dupont » → « Madame Dupont » ; une abréviation n'est développée
  que suivie d'une espace (sécable ou insécable), qui devient sécable ;
- les symboles sont écrits en toutes lettres, selon une table configurable
  (`€`, `%`, lettres grecques, …) ;
- les nombres sont écrits en toutes lettres, de manière contextuellement
  correcte (« 1853 » → « mille huit cent cinquante-trois », « 3,5 » →
  « trois virgule cinq ») ; la conversion d'un nombre ne dépend que du
  texte qui le précède, jamais du texte qui le suit.

**Découpage en ticks.** Le texte est une suite de **groupes** — les suites
maximales de caractères autres que l'espace sécable (U+0020) — séparés par
des espaces sécables. Les points de coupure sont :

1. **entre deux groupes** : à chaque espace sécable précédé et suivi d'un
   caractère non espace (« espace » incluant l'insécable) ; l'espace est
   porté par le tick qui commence le groupe suivant ;
2. **à l'intérieur d'un groupe** : avant chaque son voyelle du groupe, juste
   après la dernière lettre qui précède ce son. Si le premier son voyelle
   du groupe n'est précédé d'aucune lettre, il n'y a pas de coupure avant
   lui.

Le critère 2 porte sur le **son** voyelle — le noyau de la syllabe — et non
sur la lettre voyelle : les consonnes qui ouvrent une syllabe restent avec
le tick précédent, un son peut s'écrire avec plusieurs lettres, et
certaines lettres ne portent aucun son :

| Mot | Découpage | Principe |
| --- | --- | --- |
| guépard | `gu\|ép\|ard` | le u de « gue » ne porte pas de son ; le son démarre à l'accentué |
| paon | `p\|aon` | une nasale est un seul son |
| gateau | `g\|at\|eau` | « eau » est un seul son |
| créancier | `cr\|é\|anc\|i\|er` | une voyelle accentuée est toujours un son à part entière |
| les | `l\|es` | le e final des mots courts (le, les, mes…) est prononcé |
| oeil | `oe\|il` | « oe » est un seul son ; la ligature œ se lit comme « o » + « e » |

Les sons voyelles sont repérés mot par mot ; un mot composé avec trait
d'union est analysé d'un bloc, le e qui précède le trait d'union étant un
e intérieur (« couvre-toi » → `c|ouvr|e-t|oi`, mais « porte-avions » →
`p|orte|-av|ions`, le e s'élidant devant la voyelle).

Les caractères qui ne sont pas des lettres — apostrophe, trait d'union,
ponctuation, espace insécable — situés entre la dernière lettre et le son
voyelle partent avec le son : « J'aime » → `J|'aime`, « peut-être » →
`p|eut|-être`, « (bonjour) » → `(b|onj|our)`. Un tick est ainsi une unité
de parole : jamais un espace seul, jamais un tick qui finit par un espace,
jamais une ponctuation seule tant qu'elle n'est pas séparée de son mot
par une espace sécable.

Exemples :

- « J'aime les chatons » → `J|'aime| l|es| ch|at|ons` (7 ticks) ;
- « aime oeil » → `aime| oe|il` (le premier son du groupe « oeil » n'est
  précédé d'aucune lettre : pas de coupure avant lui) ;
- « Il dit (bonjour). » → `Il| d|it| (b|onj|our).`

**Espaces et ponctuation.** Une espace sécable sépare toujours deux
groupes : une ponctuation séparée de son mot par une espace sécable forme
un tick à elle seule (« Bonjour ! » → `B|onj|our| !`). Il appartient au
participant d'écrire insécables les espaces qui accompagnent une
ponctuation — avant une ponctuation fermante (`Bonjour⍽!` →
`B|onj|our⍽!`), après une ponctuation ouvrante (`«⍽oui⍽»`, `—⍽Viens`).

**Familles.** L'ensemble des points de coupure, qui correspond par
définition aux ticks de la locution, est appelé **famille complète**. La
**famille restreinte** ne contient que les points du critère 1 : ce sont
les frontières entre groupes, c'est-à-dire entre mots.

Une action d'un participant peut avoir lieu pendant une locution : soit
elle la coupe — elle y met fin —, soit elle s'y insère sans y mettre fin
(actions de coupure et d'insertion, I.6). Indépendamment de cette
distinction, certaines actions peuvent avoir lieu à n'importe quelle
frontière de la famille complète, d'autres seulement aux frontières de la
famille restreinte : ces dernières sont appelées **actions discrètes**,
dans le sens où elles évitent de s'immiscer au milieu d'un mot et ne
gênent ainsi pas la lecture de la conversation. Une action discrète n'est
pas forcément une insertion : déclencher un aparté est discret et coupe la
locution.

À une frontière donnée, la liste des actions envisageables pour un
participant résulte du croisement entre : le type de frontière (famille
restreinte ou non), l'état du participant (I.7), son état de main et son
état de demande d'aparté.

Le tableau suivant décrit l'effet perçu des issues possibles pendant une
locution.

| Déclencheur | Action | Effet perçu |
| --- | --- | --- |
| Un autre participant | Prend la parole | La locution est tronquée à la frontière de l'action ; ce qui suit et n'a pas été entendu est jeté — y compris le texte déjà saisi par un locuteur humain (couper la parole évite un spoil). Le nouveau locuteur devient l'auteur d'une nouvelle locution. |
| N'importe quel participant | Action d'insertion (lever ou baisser la main, demander ou annuler un aparté) | Une balise `[X lève la main]` est insérée à la frontière de l'action, sans changement de locuteur. La suite de la locution intègre cette annotation : le texte déjà saisi par un locuteur humain est conservé ; le texte généré par un locuteur LLM est régénéré, l'annotation étant désormais dans son contexte. |
| Le locuteur | S'arrête (`stop_speaking`) | La locution se termine — pour un humain, à la fin du texte qu'il a transmis ; pour un LLM, à la frontière de son choix (famille complète) ou à la fin de son texte. Un silence commence (I.5). |

Ce tableau n'inclut pas le pilotage d'un aparté (I.8) ni l'accès aux
documents (I.9).

### I.5 Silence

La durée d'un silence n'est jamais décidée à l'avance. Un silence commence
dès qu'une locution s'arrête sans qu'un autre participant ne prenne la
parole, et la partie elle-même commence par un silence : personne n'a la
parole, le MJ la prend comme tout autre participant.

Tant que le silence dure, la vue de chaque participant affiche la durée
écoulée, sous la forme `[Silence X.X s]`, avec une valeur croissante. Le
silence se prolonge par blocs d'une durée fixe (paramètre du système, par
exemple 10 ticks, soit 1 s), tant que personne n'agit.

Le silence prend fin dès qu'un participant prend la parole ; sa durée
devient alors définitive. Si l'action ne consiste pas à prendre la parole
(par exemple lever la main), la balise correspondante est insérée à la
frontière de l'action et le silence se poursuit : la vue affiche le
silence écoulé, la balise, puis le silence qui reprend
(`[Silence 2.3 s] [Benjamin lève la main] [Silence 1.0 s]`).

Celui qui vient de terminer sa locution n'a aucun statut particulier
pendant le silence qui suit : il est interrogé exactement comme tout autre
participant.

### I.6 Actions de coupure, actions d'insertion, arbitrage

Les actions des participants (I.7, I.8, I.9) sont de deux natures,
indépendamment de la famille de frontières où elles sont permises (I.4) :

- les **actions de coupure** mettent fin à l'événement en cours et en
  ouvrent un autre : prendre la parole, s'arrêter de parler, déclencher,
  modifier la composition de ou terminer un aparté ;
- les **actions d'insertion** s'insèrent dans l'événement en cours sans y
  mettre fin, sous forme d'annotation (I.2) : lever ou baisser la main,
  demander ou annuler un aparté, octroyer ou révoquer un document.

**Invariant.** Lorsque plusieurs participants agissent de manière
concurrente, le résultat est unique, et un participant n'est jamais exposé
à un contenu déjà remis en cause par ce résultat. Cet invariant s'applique
uniformément quelle que soit la nature des participants en présence.

**Règles d'arbitrage.** L'arbitrage porte sur les actions qui ont lieu à
une même frontière.

1. **Les actions d'insertion ne sont jamais concurrentes entre elles.** À
   une même frontière, elles sont toutes retenues : plusieurs
   participants peuvent lever la main au même instant. Elles s'appliquent
   aussi en même temps qu'une action de coupure à cette frontière : les
   annotations sont rattachées à l'événement auquel la coupure met fin.
2. **Les actions de coupure sont exclusives.** À une même frontière, une
   seule est retenue :
   - prendre la parole l'emporte sur s'arrêter de parler — le silence
     qu'aurait ouvert l'arrêt n'a pas lieu ;
   - une action humaine l'emporte sur une action LLM : un humain ne fait
     jamais l'expérience d'une action tentée puis ignorée, expérience à
     laquelle un LLM est par construction insensible — rien n'empêche un
     LLM déterminé d'agir à la frontière suivante ;
   - entre participants de même nature, une politique d'arbitrage
     départage (par défaut, un tirage uniforme ; d'autres politiques sont
     envisageables : priorité au MJ, au dernier orateur, …).

La manière dont un participant LLM décide de ses actions est décrite en
III.2.

### I.7 Catalogue d'actions et états d'un participant

Actions disponibles (avec leur identifiant) :

- **Prendre la parole** (`take_floor`) — un participant qui n'est pas le
  locuteur coupe une locution ou un silence en cours et devient le nouveau
  locuteur. Le locuteur qui vient de s'arrêter peut de même **reprendre la
  parole** pendant le silence qui suit.
- **S'arrêter de parler** (`stop_speaking`) — réservée au locuteur, sur sa
  propre locution : il commence un silence, à n'importe quelle frontière
  de la famille complète — potentiellement en plein milieu d'un mot. Cela
  permet de marquer une hésitation ou de ménager une ouverture pour un
  autre participant (ex. « pourriez-vous [silence 1.2 s] oublier tout
  ça »).
- **Lever la main** (`raise_hand`) — signale l'intention de parler sans
  couper. Disponible uniquement si la main est baissée.
- **Baisser la main** (`lower_hand`) — symétrique, disponible uniquement si
  la main est levée.
- **Ne pas agir** — action par défaut : « ne rien faire », ou
  « continuer à parler » pour le locuteur.
- **Demander un aparté** (`request_aside`) — joueur uniquement, annulable
  (`cancel_aside_request`). Visible uniquement du MJ et du demandeur. Un
  joueur n'a jamais plus d'une demande en attente.
- Le pilotage d'un aparté par le MJ — déclencher (`aside_start`), ajouter
  ou retirer un participant (`aside_add`, `aside_remove`), terminer
  (`aside_end`) — est détaillé en I.8.

Lever ou baisser la main et demander ou annuler un aparté produisent les
annotations `hand_raise`, `hand_lower`, `aside_request` et
`aside_request_cancel` (I.2).

Certaines de ces actions ne sont pas exerçables par tout participant
quelle que soit son implémentation ; ces restrictions relèvent des
Parties II et III.

La consultation et la prise de note du graphe de connaissance ne figurent
volontairement pas dans ce catalogue : ce ne sont pas des actions sur
l'axe locution, elles n'entrent jamais en conflit d'arbitrage avec les
actions ci-dessus (Partie III).

**Main levée : une convention, pas un droit formel.** Rien dans le modèle
n'empêche un participant de couper malgré une main levée en attente —
aucune priorité de parole n'est créée. Son efficacité repose entièrement
sur des consignes comportementales (Partie II, Annexe B).

**État d'un participant.** Il se décompose en deux axes indépendants :

- axe locution : silence / un autre participant parle / je parle
  (mutuellement exclusifs) ;
- axe aparté : hors aparté / dans un aparté en cours / absent d'un aparté
  en cours.

Un participant absent d'un aparté en cours est **gelé** : il n'est
interrogé sur aucune action, quel que soit l'état de l'axe locution du
flux principal pendant ce temps (I.8). L'état de la main et l'état de
demande d'aparté sont indépendants de ces deux axes : ils ne
conditionnent pas l'ouverture de l'action correspondante, seulement
laquelle des deux variantes (lever/baisser, demander/annuler) est
proposée.

**L'état est déduit des événements.** L'état du jeu — mains levées,
demandes d'aparté en attente, aparté en cours et sa composition, accès aux
documents — est entièrement déduit de la succession des événements et des
annotations du transcript. Une action qui contredit l'état est refusée :
jamais lever une main déjà levée, ni baisser une main baissée ; jamais
deux demandes d'aparté en attente pour un même joueur, ni d'annulation
sans demande. Une action jetée parce qu'elle suivait une coupure (I.3)
perd son effet : la main redevient levable. Déclencher un aparté ne
consomme pas une demande d'aparté : seule l'annulation la lève.

Tableau des actions par état :

| Action | Silence (hors aparté) | Un autre parle (hors aparté) | Je parle (hors aparté) | Silence (aparté) | Un autre parle (aparté) | Je parle (aparté) |
| --- | --- | --- | --- | --- | --- | --- |
| Prendre / reprendre la parole | Oui | Oui (coupe)² | — | Oui | Oui (coupe)² | — |
| S'arrêter de parler | Non | Non | Oui² | Non | Non | Oui² |
| Lever / baisser la main¹ | Oui | Oui³ | Oui³ | Oui | Oui³ | Oui³ |
| Ne pas agir | Oui | Oui | Oui | Oui | Oui | Oui |
| Demander un aparté / annuler la demande | Oui si joueur | Oui si joueur³ | Oui si joueur³ | Oui si joueur | Oui si joueur³ | Oui si joueur³ |
| Déclencher un aparté | Oui si MJ | Oui si MJ³ | Oui si MJ³ | Non | Non | Non |
| Ajouter / retirer un participant de l'aparté | Non | Non | Non | Oui si MJ | Oui si MJ | Oui si MJ |
| Terminer l'aparté | Non | Non | Non | Oui si MJ | Oui si MJ | Oui si MJ |

¹ Seule l'action correspondant à l'état courant de la main est proposée.
² À toute frontière de la famille complète. ³ Aux frontières de la
famille restreinte uniquement.

Ces restrictions (², ³) ne s'appliquent qu'aux frontières d'une
locution ; elles ne s'appliquent pas pendant un silence. Un participant
absent d'un aparté en cours n'a aucune action possible : il n'est pas
interrogé.

### I.8 Apartés

Un aparté permet au MJ d'isoler temporairement un sous-ensemble de
participants dans un échange privé. Seul le MJ peut le déclencher
(`aside_start`), modifier sa composition (`aside_add` / `aside_remove`) et
le terminer (`aside_end`). Le MJ fait toujours partie de l'aparté qu'il
pilote : il ne peut pas s'en retirer, et il peut déclencher un aparté dont
il est l'unique participant. Un joueur peut demander secrètement un aparté
(`request_aside`, annulable), visible uniquement du MJ et du demandeur
(I.2) ; le MJ décide d'y donner suite.

Pendant l'aparté, le mécanisme de tick s'applique normalement, mais
restreint aux seuls participants de l'aparté. Les participants absents
sont gelés : ils ne perçoivent rien en temps réel de ce qui s'y passe, et
aucune action ne leur est proposée. Il ne s'agit pas d'un flux perçu en
parallèle par les absents, mais d'une pause complète de leur point de vue
— leur vue ne montre ni silence ni aucune progression pendant toute la
durée de l'aparté.

**Révélation aux absents.** Le choix du niveau de révélation est fait par
le MJ à la fin de l'aparté (pas à son déclenchement, puisque le contenu
réel n'est pas connu à l'avance), porté par l'événement de fin d'aparté
(`reveal_level`) :

- **Ne pas révéler** (`none`) — aucune trace dans la vue des absents.
- **Révéler sans les participants** (`event_only`) — un marqueur générique
  `[Un aparté a eu lieu]`, sans détail, notamment sans indication de sa
  durée.
- **Révéler avec les participants** (`event_and_participants`) — le
  marqueur précise la liste complète des participants ayant pris part à
  l'aparté à un moment ou un autre (y compris ceux ayant rejoint ou quitté
  en cours de route), pas seulement les présents à la fin.

Puisque le choix de révélation n'est connu qu'à la fin, les absents ne
perçoivent rien en temps réel pendant que l'aparté se déroule : le
marqueur, le cas échéant, est inséré dans leur vue au moment de la fin de
l'aparté, à la place de l'aparté tout entier — jamais sous forme d'un
silence dont la durée refléterait celle de l'aparté. Si, durant l'aparté,
un des participants change son état de main, une balise est ajoutée pour
ceux qui n'ont pas pu témoigner du changement d'état. Cela vaut aussi
après l'ajout d'un participant à l'aparté.

À la fin de l'aparté, la parole revient à celui qui avait la parole avant
le début de l'aparté. Cela permet notamment de faire un aparté non révélé
en plein milieu de la locution d'un absent de l'aparté.

**Perception des participants de l'aparté eux-mêmes.** Un participant
ayant pris part à l'aparté conserve, dans sa vue, le contenu détaillé de
l'échange vécu : ce contenu fait partie intégrante de son historique, au
même titre que n'importe quelle autre locution — pas un objet consultable
après coup sur le modèle des documents (I.9). Le marqueur inséré chez les
participants de l'aparté n'est donc pas nécessairement identique à celui
inséré chez les absents.

**Contraintes de composition.** Les apartés ne s'imbriquent pas : le MJ ne
peut pas déclencher un aparté dans un aparté en cours. Il doit d'abord
terminer l'aparté courant, ce qui rouvre nécessairement au moins un tick
de flux principal, pendant lequel n'importe quel participant — y compris
le MJ, à égalité pour l'arbitrage (I.6) — peut agir. S'il veut faire
évoluer la composition d'un échange en cours sans repasser par le flux
principal, le MJ modifie la composition de l'aparté existant plutôt que de
le fermer et d'en ouvrir un nouveau — il s'agit alors du même aparté (même
historique), pas de deux épisodes distincts. On n'ajoute à l'aparté qu'un
participant qui n'en fait pas partie, on n'en retire qu'un participant qui
en fait partie. Un joueur dans un aparté peut demander un aparté ; le MJ
peut l'interpréter comme une demande d'aparté sans les autres joueurs
présents.

Un joueur peut demander un aparté alors qu'il est lui-même en train de
parler — cas qui devrait se présenter souvent en pratique : la demande
s'insère dans sa locution sans y mettre fin (action d'insertion, I.6). Le
MJ peut déclencher un aparté pendant sa propre locution ou celle d'un
autre : le déclenchement met fin à la locution en cours (action de
coupure, I.6).

### I.9 Documents : partage

Un document est un contenu textuel autonome, partagé avec certains
participants. Ce peut être un artefact existant dans la fiction — une
lettre, une recette, un écrit sur une porte, un article de journal — mais
pas nécessairement : le passé du PJ joué par un participant, les règles de
la partie, etc. La seule contrainte est la taille : un document reste de
taille raisonnable (une recette oui, un livre de recettes non). Il est
distinct des graphes de souvenirs et de connaissance (Partie III).

**Contenu :** texte uniquement en V1 (pas d'images, cartes ou plans).

**Création :** uniquement par le MJ, potentiellement déclenchée par une
action d'un joueur (ex. « j'écris une lettre » → le MJ en fixe le contenu
→ un document est créé).

**Stockage :** chaque document est un objet séparé (identifiant, contenu,
métadonnées dont son titre), référencé par les annotations d'octroi et de
révocation — il n'est pas dupliqué dans le transcript.

**Octroi** (`document_grant`) : annotation rattachée à l'événement en
cours, désignant le document et ses destinataires. On n'octroie pas un
document à un participant qui y a déjà accès.

**Révocation** (`document_revoke`) : annotation symétrique, retirant
l'accès d'un ou plusieurs participants à un document à compter de cet
instant ; elle suppose que ces participants y avaient accès. Elle ne
modifie ni ne supprime rien de ce qui existe déjà dans le transcript :
l'octroi initial reste visible dans l'historique, de même que toute
allusion passée au document. Seul l'accès effectif au contenu est concerné
— un participant peut toujours avoir des souvenirs ou des notes qui
décrivent un document auquel il avait accès.

**Visibilité :** la visibilité de l'annotation détermine qui perçoit le
marqueur d'octroi ou de révocation. Pour octroyer un document à un ou
plusieurs participants sans que les autres n'en aient connaissance, le MJ
le fait dans le cadre d'un aparté (I.8).

**Ensemble accessible :** chaque participant dispose, à tout instant, d'un
ensemble de documents actuellement accessibles, qui évolue au fil des
octrois et des révocations. La manière dont cet ensemble est porté au
contexte d'un participant relève de la Partie III pour les LLM, de la
Partie II (point ouvert) pour les humains.

---
