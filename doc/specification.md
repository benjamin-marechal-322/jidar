# Spécification — Système de jeu de rôle assisté par LLM

**Statut :** document vivant. Il décrit l'état courant du système ; son
historique est dans git.

**Portée :** ce document décrit le fonctionnement du système — ce que les
participants perçoivent et peuvent faire, les mécaniques et les
comportements attendus. Il ne décrit pas l'implémentation : la référence
technique (structures de données, protocole, moteur) est
`doc/conception.md`, qui renvoie aux sections de ce document. Les
comportements du moteur, cas par cas, sont dans `doc/moteur-cas.md`.

# 0. Objectif et principes fondateurs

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
cette copie en texte formaté (ex. `[MJ Alice parle]`, `[Silence 4,1 s]`)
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
événements d'aparté, réduits à leur tick d'ouverture (I.3), n'en portent
pas. Elle peut se rattacher dès le tick d'ouverture : à la frontière 1,
avant le premier mot d'une locution ou le premier tick d'un silence. Une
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

**Fin d'un événement.** Une locution ou un silence terminé porte sa
**fin** : l'action qui l'a terminé et son auteur. Une locution se termine
parce que son locuteur a dit ce qu'il avait à dire (`stop_speaking`),
parce qu'il s'est coupé lui-même pour ouvrir un silence (`start_silence`),
parce qu'un autre participant a pris la parole (`take_floor`), ou parce
que le MJ a piloté un aparté (`aside_start`, `aside_add`, `aside_remove`,
`aside_end`). Un silence se termine par une prise de parole ou par le
pilotage d'un aparté. Un événement en cours n'a pas encore de fin ; les
événements d'aparté, instantanés, n'en portent pas. Une locution achevée
dont la fin n'a pas encore été entendue peut encore être coupée : sa fin
devient celle de la coupure. La fin est perçue avec l'événement ; elle
permet au rendu de distinguer une locution achevée d'une locution
interrompue (par exemple `[Benjamin coupe la parole]`).

**La fin dit ce qui suit.** Une locution terminée par son locuteur
(`stop_speaking`, `start_silence`) est suivie d'un silence ; une locution
ou un silence terminé par la prise de parole d'un participant est suivi
de la locution de celui-ci ; terminé par le pilotage d'un aparté, de
l'événement d'aparté correspondant. Un événement d'aparté est toujours
suivi d'un silence. Ce silence peut durer 0 s, si quelqu'un prend la
parole dès son ouverture (I.5).

La pensée d'un participant LLM n'est ni un événement ni une annotation :
elle n'existe pas dans le transcript (III.4).

### I.3 Diffusion, ticks et frontières

Le partage de la conversation aux participants s'appelle la **diffusion**.

Le **tick** est l'unité de diffusion : une portion atomique d'un
événement. La décomposition en ticks dépend du type d'événement :

- tout événement commence par un **tick d'ouverture**, sans contenu et
  sans durée : il marque le début de l'événement — une prise de parole, le
  début d'un silence, le déclenchement, la modification ou la fin d'un
  aparté ;
- une locution compte ensuite les ticks de son texte, découpé par les
  mots, les syllabes et la ponctuation (I.4) — par exemple « J'aime les
  chatons » donne les 7 ticks `J|'aime| l|es| ch|at|ons`, et la locution
  compte 8 ticks avec son tick d'ouverture ;
- un silence compte ensuite des ticks de durée égale, fixée par le
  système (0,1 s) — un silence de 0,5 s compte 5 ticks de
  silence, 6 avec son tick d'ouverture ; il peut n'en compter aucun : il
  dure alors 0 s ;
- un événement d'aparté n'a que son tick d'ouverture.

**Numérotation.** Les ticks d'un événement sont numérotés **à partir de
0** : un événement de n ticks a les ticks 0 à n − 1. Une **frontière** est
le moment entre deux ticks successifs ; les frontières d'un événement de n
ticks sont numérotées de 0 à n — la frontière b est entre le tick b − 1 et
le tick b (la frontière 0 est le début de l'événement, la frontière n sa
fin). Une position dans le transcript est un couple (événement,
frontière), appelé **marqueur**. Les actions des participants ont lieu aux
frontières.

Le tick 0 est le tick d'ouverture ; la frontière 1, qui le suit, est le
début du contenu — avant le premier mot d'une locution, avant le premier
tick d'un silence. On peut y agir comme à toute frontière : lever la main
quand quelqu'un commence à parler, prendre la parole dès qu'un silence
commence.

**Durée des ticks.** Un tick d'ouverture ne dure rien. Un tick de silence
dure 0,1 s, durée fixée par le système et commune à tous les participants. La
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

**La fin d'un événement et l'ouverture du suivant.** La fin d'un événement
(I.2) est diffusée dans le même mouvement que le tick d'ouverture de
l'événement suivant, une fois réglée la frontière qui les sépare (II.1,
III.2) ; plus généralement, des ticks sans durée qui se suivent sont
diffusés dans le même mouvement. Rien ne se place entre les deux : une
action qui arrive ensuite a lieu après le tick d'ouverture. Par exemple,
Zorro coupe Alice à la fin de sa phrase ; Benjamin prend la parole juste
après l'ouverture de la locution de Zorro, avant que Zorro ait dit un
mot :

```
[MJ Alice parle] Bonjour, comment allez-vous ? [Zorro coupe la parole]
[Zorro parle] [Benjamin coupe la parole]
[Benjamin parle] Pardon, une question.
```

Si la prise de parole de Benjamin avait été traitée à la frontière même
où Zorro coupe Alice — reçue pendant le dernier tick d'Alice —, elle
aurait eu lieu à la place de celle de Zorro (I.6, II.5).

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

**Les actions d'une même frontière sont indépendantes.** Un participant
qui décide d'agir à une frontière n'a pas connaissance des autres actions
à cette frontière ; une action à une frontière remet en cause ce qui la
suit, pas les autres actions de cette frontière — sous réserve de
l'arbitrage entre actions de coupure (I.6).

### I.4 Locution

Une **locution** est l'ensemble du texte prononcé par un participant lors
d'une prise de parole, depuis le moment où il commence à parler jusqu'au
moment où il s'arrête (de lui-même, ou parce qu'on lui coupe la parole). Un
seul participant — le **locuteur** — a la parole à un instant donné.

Une locution commence à la prise de parole, par son tick d'ouverture
(I.3), avant tout texte. Elle est produite progressivement : son texte
arrive par morceaux, toujours coupés entre deux mots (un morceau ne finit
jamais sur un mot incomplet), et chaque morceau prolonge la locution. Une
locution peut s'achever sans texte : son locuteur rend la parole sans
avoir rien dit, ou on la lui prend avant son premier mot. Le découpage en ticks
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
  découpage ci-dessous) ; il est retiré aux bordures comme tout espace.
  L'espace fine insécable (U+202F) se comporte de même ;
- les apostrophes droites et typographiques sont unifiées (`'`) ;
- les symboles sont écrits en toutes lettres, selon une table configurable
  (`€`, `%`, lettres grecques, …) ;
- les nombres sont écrits en toutes lettres, de manière contextuellement
  correcte (« 1853 » → « mille huit cent cinquante-trois », « 3,5 » →
  « trois virgule cinq ») ; la conversion d'un nombre ne dépend que du
  texte qui le précède, jamais du texte qui le suit.

Aucune de ces règles ne dépend du texte qui suit : une locution arrive par
morceaux, et ce qui vient ensuite n'est pas encore connu. Les abréviations
ne sont donc pas développées (« M. Dupont » reste tel quel) : c'est au
participant d'écrire les mots tels qu'il les prononce.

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
| créancier | `cr\|é\|anc\|i\|er` | une voyelle accentuée est un son à part entière |
| aïeul | `aï\|eul` | devant une voyelle prononcée, le ï vaut « ille » : il ne porte pas de son |
| les | `l\|es` | le e final des mots courts (le, les, mes…) est prononcé |
| oeil, œil | `oe\|il`, `œ\|il` | « oe » est un seul son, comme la ligature œ (« œu » aussi : `c\|œur`) |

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

- « J'aime les chatons » → `J|'aime| l|es| ch|at|ons` (7 ticks de texte,
  après le tick d'ouverture de la locution) ;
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
les frontières entre groupes, c'est-à-dire entre mots. Le début du texte
(frontière 1, après le tick d'ouverture) et la fin du texte connu en font
partie.

Une action d'un participant peut avoir lieu pendant une locution : soit
elle la coupe — elle y met fin —, soit elle s'y insère sans y mettre fin
(actions de coupure et d'insertion, I.6). Les actions de coupure peuvent
avoir lieu à n'importe quelle frontière de la famille complète : une
coupure interrompt de toute façon la lecture. Les actions d'insertion, elles,
n'ont lieu qu'aux frontières de la famille restreinte : elles sont dites
**discrètes**, dans le sens où elles évitent de s'immiscer au milieu d'un
mot et ne gênent ainsi pas la lecture de la conversation.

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
| Le locuteur | Termine sa locution (`stop_speaking`) | La locution s'achève avec ce qu'il avait à dire — pour un humain, à la fin du texte qu'il a transmis ; pour un LLM, à la fin de son dernier segment. Un silence commence (I.5). |
| Le locuteur | Commence un silence (`start_silence`) | La locution s'arrête inachevée — pour un humain, à la fin du texte qu'il a transmis ; pour un LLM, à la frontière de son choix (famille complète), ce qui suit et n'a pas été entendu étant jeté. Un silence commence (I.5). |

Ce tableau n'inclut pas le pilotage d'un aparté (I.8) ni l'accès aux
documents (I.9).

### I.5 Silence

La durée d'un silence n'est jamais décidée à l'avance. Un silence commence
quand une locution s'achève de la main de son locuteur (`stop_speaking`,
`start_silence`) et après chaque événement d'aparté (I.8) ; la partie
elle-même commence par un silence. Pendant un silence, personne n'a la
parole ; le MJ la prend comme tout autre participant.

Un silence dure tant que personne ne prend la parole ni ne pilote un
aparté. Il peut durer 0 s : si quelqu'un agit ainsi dès son ouverture, il
n'a que son tick d'ouverture. Le rendu peut ne pas afficher un silence de
0 s ; les annotations qu'il porte, elles, restent affichées.

Tant que le silence dure, la vue de chaque participant affiche la durée
écoulée, sous la forme `[Silence X,X s]`, avec une valeur croissante. Le
silence se prolonge par blocs d'une durée fixe (paramètre du système, par
exemple 10 ticks, soit 1 s), tant que personne n'agit.

Le silence prend fin dès qu'un participant prend la parole ; sa durée
devient alors définitive. Si l'action ne consiste pas à prendre la parole
(par exemple lever la main), la balise correspondante est insérée à la
frontière de l'action et le silence se poursuit : la vue affiche le
silence écoulé, la balise, puis le silence qui reprend
(`[Silence 2,3 s] [Benjamin lève la main] [Silence 1,0 s]`).

Celui qui vient de terminer sa locution n'a aucun statut particulier
pendant le silence qui suit : il est interrogé exactement comme tout autre
participant.

### I.6 Actions de coupure, actions d'insertion, arbitrage

Les actions des participants (I.7, I.8, I.9) sont de deux natures,
indépendamment de la famille de frontières où elles sont permises (I.4) :

- les **actions de coupure** mettent fin à l'événement en cours et en
  ouvrent un autre : prendre la parole, commencer un silence, déclencher,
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
   Ces actions ont été décidées indépendamment les unes des autres (I.3).
2. **Les actions de coupure sont exclusives.** À une même frontière, une
   seule a lieu. Elles se classent par **priorité** : piloter un aparté
   (le déclencher, en modifier la composition, le terminer), puis prendre
   la parole, puis commencer un silence. Le pilotage d'un aparté passe en
   premier parce que c'est le MJ qui mène la partie. Une fin de locution
   — terminer sa locution, ou, pour un humain, commencer un silence, qui
   prend effet à la fin de son texte (I.7) — n'est pas une coupure et
   passe après toutes : tant qu'elle n'est pas diffusée, une coupure à la
   même frontière la remplace (I.2).
   - **Entre actions LLM**, la plus prioritaire a lieu ; à priorité
     égale, une politique d'arbitrage départage (par défaut, un tirage
     uniforme ; d'autres politiques sont envisageables : priorité au
     dernier orateur, …).
   - **Entre une action humaine et une action LLM**, l'action humaine
     l'emporte sur une action LLM de priorité égale ou inférieure, qui
     n'a pas lieu : un humain ne fait jamais l'expérience d'une action
     tentée puis ignorée, expérience à laquelle un LLM est par
     construction insensible — rien n'empêche un LLM déterminé d'agir à
     la frontière suivante. Face à une action LLM plus prioritaire — un
     aparté piloté par un MJ LLM —, l'action humaine est reportée à la
     frontière suivante et examinée à nouveau (II.5) : elle a lieu si
     l'humain fait partie de l'aparté, elle est refusée s'il en est absent
     (II.1).
   - **Entre actions humaines**, rien n'est arbitré : elles sont traitées
     une à une, dans l'ordre où elles arrivent (II.5). Une action de
     coupure humaine clôt sa frontière : l'action humaine suivante a lieu
     à la frontière suivante, si bien que deux prises de parole presque
     simultanées donnent deux coupures successives, et non une seule.
     Seule une fin de locution, qui ne clôt pas sa frontière, peut être
     remplacée par une coupure humaine traitée après elle.

La manière dont un participant LLM décide de ses actions est décrite en
III.2.

### I.7 Catalogue d'actions et états d'un participant

Actions disponibles (avec leur identifiant) :

- **Prendre la parole** (`take_floor`) — un participant qui n'est pas le
  locuteur coupe une locution ou un silence en cours et devient le nouveau
  locuteur. Le locuteur qui vient de s'arrêter peut de même **reprendre la
  parole** pendant le silence qui suit ; pour un humain, la reprendre
  avant que la fin de sa locution soit diffusée annule cette fin (II.1).
- **Terminer sa locution** (`stop_speaking`) — le locuteur signale qu'il a
  dit ce qu'il avait à dire : la locution s'achève à la fin de son texte,
  un silence commence. Ce n'est pas une coupure : rien n'est jeté. Pour un
  humain, c'est un geste explicite (II.1) ; pour un LLM, c'est son dernier
  segment (III.1).
- **Commencer un silence** (`start_silence`) — réservée au locuteur, sur sa
  propre locution : il se coupe lui-même et commence un silence, à
  n'importe quelle frontière de la famille complète — potentiellement en
  plein milieu d'un mot ; ce qui suit et n'a pas été entendu est jeté. Cela
  permet de marquer une hésitation ou de ménager une ouverture pour un
  autre participant (ex. « pourriez-vous [silence 1,2 s] oublier tout
  ça » : le locuteur se coupe après « pourriez-vous », puis reprend la
  parole). Pour un humain, elle prend effet à la fin du texte qu'il a
  transmis, comme terminer sa locution : rien n'est jeté. Son interface
  l'envoie d'elle-même quand il ne tape plus depuis un certain temps
  (II.1).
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

Un participant absent d'un aparté en cours est **gelé** : il attend la fin
de l'aparté et n'est interrogé sur aucune action (I.8). L'état de la main et l'état de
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
sans demande. Une action LLM jetée parce qu'elle suivait une coupure
(I.3) perd son effet : la main redevient levable. Le geste d'un humain,
lui, n'est jamais perdu : son état déclaré est réinscrit (II.1).
Déclencher un aparté ne consomme pas une demande d'aparté : seule
l'annulation la lève.

Tableau des actions par état :

| Action | Silence (hors aparté) | Un autre parle (hors aparté) | Je parle (hors aparté) | Silence (aparté) | Un autre parle (aparté) | Je parle (aparté) |
| --- | --- | --- | --- | --- | --- | --- |
| Prendre / reprendre la parole | Oui | Oui (coupe)² | — | Oui | Oui (coupe)² | — |
| Terminer sa locution | Non | Non | Oui | Non | Non | Oui |
| Commencer un silence | Non | Non | Oui² | Non | Non | Oui² |
| Lever / baisser la main¹ | Oui | Oui³ | Oui³ | Oui | Oui³ | Oui³ |
| Ne pas agir | Oui | Oui | Oui | Oui | Oui | Oui |
| Demander un aparté / annuler la demande | Oui si joueur | Oui si joueur³ | Oui si joueur³ | Oui si joueur | Oui si joueur³ | Oui si joueur³ |
| Déclencher un aparté | Oui si MJ | Oui si MJ² | Oui si MJ² | Non | Non | Non |
| Ajouter / retirer un participant de l'aparté | Non | Non | Non | Oui si MJ | Oui si MJ² | Oui si MJ² |
| Terminer l'aparté | Non | Non | Non | Oui si MJ | Oui si MJ² | Oui si MJ² |

¹ Seule l'action correspondant à l'état courant de la main est proposée.
² À toute frontière de la famille complète. ³ Aux frontières de la
famille restreinte uniquement.

Ces restrictions (², ³) ne s'appliquent qu'aux frontières d'une
locution ; elles ne s'appliquent pas pendant un silence. Un humain agit au
présent (II.1) : ses actions de coupure prennent effet au présent, même au
milieu d'un mot — sauf commencer un silence, qui, comme terminer sa
locution, prend effet à la fin du texte qu'il a transmis ; ses actions
d'insertion attendent la frontière entre mots suivante (³). Un participant absent d'un aparté en cours n'a aucune
action possible : il n'est pas interrogé ; pour un humain, voir II.1.

### I.8 Apartés

Un aparté permet au MJ d'isoler temporairement un sous-ensemble de
participants dans un échange privé. L'aparté est **transparent** : tout le
monde sait qu'il a lieu et qui y prend part ; seul son contenu est privé.

**Pilotage.** Seul le MJ peut déclencher un aparté (`aside_start`),
modifier sa composition (`aside_add` / `aside_remove`) et le terminer
(`aside_end`). Le MJ fait toujours partie de l'aparté qu'il pilote : il ne
peut pas s'en retirer, et il peut déclencher un aparté dont il est l'unique
participant. Un joueur peut demander secrètement un aparté
(`request_aside`, annulable), visible uniquement du MJ et du demandeur
(I.2) ; le MJ décide d'y donner suite.

**Ce que voient les participants.**

- Le déclenchement, les changements de composition et la fin de l'aparté
  sont des événements visibles de tous, qui nomment les participants
  concernés (par exemple `[Aparté : MJ Alice, Benjamin]`,
  `[Charlie rejoint l'aparté]`, `[Fin d'aparté]`).
- Le contenu de l'aparté — locutions, silences, annotations — n'est visible
  que de ses participants. Ceux-ci le conservent dans leur vue, au même
  titre que n'importe quelle autre locution.
- Les participants absents de l'aparté sont **gelés** : ils ne perçoivent
  rien du contenu, aucune action ne leur est proposée, et ils ne sont pas
  interrogés. Leur vue montre le début de l'aparté, puis sa fin ; ils
  savent qu'ils attendent, humains comme LLM.
- Si, pendant l'aparté, un participant change son état de main, les
  absents en sont informés juste avant la fin de l'aparté
  (`[Aparté : MJ Alice, Zorro] [Zorro baisse la main] [Fin d'aparté]`).
  De même, un participant qui rejoint un aparté en cours découvre, juste
  avant son arrivée, les changements de main survenus avant elle
  (`[Aparté : MJ Alice, Zorro] [Zorro baisse la main] [Benjamin rejoint
  l'aparté] … [Fin d'aparté]`).

**Début et fin.** Déclencher un aparté est une action de coupure (I.6) : la
locution en cours se termine à la frontière du déclenchement, et ce qui
n'avait pas été entendu est jeté, comme pour toute coupure. Un aparté
commence sans locuteur, et à sa fin, personne n'a la parole : un silence
commence, pendant lequel chacun — y compris celui qui parlait avant
l'aparté — peut prendre la parole, dès son ouverture s'il le veut : le
silence dure alors 0 s (I.5).

**Contraintes de composition.** Les apartés ne s'imbriquent pas : le MJ ne
peut pas déclencher un aparté dans un aparté en cours. Il doit d'abord
terminer l'aparté courant, ce qui rouvre nécessairement au moins un tick
de flux principal — le tick d'ouverture du silence qui suit la fin de
l'aparté —, à la frontière duquel n'importe quel participant peut agir —
le MJ y compris, un nouvel aparté l'emportant alors sur une prise de
parole (I.6). S'il veut faire
évoluer la composition d'un échange en cours sans repasser par le flux
principal, le MJ modifie la composition de l'aparté existant : il s'agit
alors du même aparté, pas de deux épisodes distincts. On n'ajoute à
l'aparté qu'un participant qui n'en fait pas partie, on n'en retire qu'un
participant qui en fait partie ; un participant ajouté découvre le contenu
de l'aparté à partir de son arrivée. Modifier la composition est une
action de coupure (I.6) : la locution en cours se termine, et un silence
commence avec la nouvelle composition, sans locuteur. Un joueur dans un
aparté peut demander un aparté ; le MJ peut l'interpréter comme une
demande d'aparté sans les autres joueurs présents.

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

# Partie II — Spécificités humaines

Cette partie ne redéfinit rien du contrat de la Partie I : elle décrit
uniquement comment un participant humain l'honore, à travers son
interface (IHM).

### II.1 Saisie et diffusion réelle

Un participant humain demande la parole (`take_floor`) ; dès qu'elle lui
est accordée, sa locution s'ouvre — il le voit à son tick d'ouverture
(ci-dessous) —, et le texte qu'il saisit la prolonge. L'interface peut le
laisser commencer à taper avant, et n'envoie son texte qu'une fois sa
locution ouverte. L'interface ne
transmet jamais un mot incomplet : le texte est transmis par mots
complets, avec un léger différé qui permet à l'humain de corriger le mot
en cours et l'avant-dernier avant qu'ils ne deviennent visibles des
autres ; un mot transmis ne peut plus être corrigé. Le différé est
volontairement léger, pour qu'une coupure par un autre participant ne soit
pas frustrante ; son réglage est un détail de l'interface.

**Fin de la locution.** La fin de la locution est un geste explicite
(`stop_speaking`) : la locution se termine à la fin du texte transmis —
sans texte s'il n'a rien transmis. Quand l'humain ne tape plus depuis un
certain temps, l'interface commence un silence (`start_silence`) : la
locution se termine de même, à la fin du texte transmis, mais inachevée ;
quand il se remet à taper, l'interface redemande la parole (`take_floor`)
et attend de l'avoir pour transmettre la suite. Le délai d'inactivité est
un réglage de l'interface. Tant qu'elle n'est pas diffusée, une fin de
locution peut encore changer : une coupure d'un autre participant à la
même frontière la remplace (I.6) ; une prise de parole de l'humain
lui-même l'annule, et sa locution continue comme s'il ne l'avait pas
terminée.

Le texte transmis est révélé progressivement aux autres humains, tick par
tick (à la granularité de la famille complète, I.4), à un rythme temps
réel qui reproduit le temps qu'il faudrait pour prononcer chaque syllabe.
Un tick n'est diffusé qu'une fois connues les éventuelles actions des
participants LLM à la frontière qui le précède (III.2) : la diffusion
peut s'arrêter à une frontière en attendant leur réponse, mais ne la
franchit pas, et ne dépasse jamais une action déjà connue — un
participant humain n'est jamais exposé à du texte qui serait de toute
façon jeté. Une action LLM à la frontière où la diffusion attend prend
effet au présent. Le tick d'ouverture d'une locution est diffusé, avec la
fin de l'événement que la prise de parole a coupé, dès que la frontière de
la prise de parole est réglée (I.3) — sans attendre la réponse des LLM sur
la frontière 1 : le plus souvent aussitôt.

Les actions d'un humain prennent effet **au présent** (I.3) — à la
frontière où le système les traite (II.5) : il agit sur ce qu'il a
entendu. Une action de coupure — prendre la parole, et pour le
MJ piloter un aparté — coupe au présent, même au milieu d'un mot ; une
action d'insertion est inscrite à la première frontière permise (état
déclaré, ci-dessous).

**Gelé.** Un humain absent d'un aparté en cours est gelé (I.7) : son
interface n'autorise aucune action (II.3). Une action qui arrive pourtant
pendant qu'il est gelé — partie juste avant que son interface connaisse
l'aparté, par exemple — est traitée selon sa nature, à tout moment de
l'aparté : une prise de parole est refusée ; un geste
modifie son état déclaré, comme tout geste, et le transcript s'y conforme
à la première frontière où il n'est plus gelé — à la fin de l'aparté, ou
à son ajout dans l'aparté. Un geste humain n'est jamais perdu.

**État déclaré.** Lever ou baisser la main, demander ou annuler un aparté
sont pour l'humain des gestes d'interface (un bouton, une touche) : chacun
modifie son **état déclaré** — l'état de sa main et de sa demande
d'aparté tel qu'il l'a voulu, au présent. Le système tient cet état
indépendamment du transcript, et le transcript s'y conforme à la première
frontière où l'action est permise ; un léger délai est sans importance :

- **Inscription.** Le geste est inscrit (annotation, I.2) à la première
  frontière permise à partir du présent : au présent s'il tombe entre deux
  mots ou pendant un silence, à la frontière entre mots suivante s'il
  tombe au milieu d'un mot (actions discrètes, I.4).
- **Réinscription après une coupure.** Si une action remet en cause cette
  frontière — une prise de parole avant la fin du mot, par exemple —,
  l'inscription est jetée avec le reste (I.3), puis refaite aussitôt à la
  frontière de cette action : la fin d'une locution coupée est toujours
  une frontière permise. Un geste humain n'est jamais perdu.
- **Retrait.** Un geste qui ramène l'état déclaré à l'état inscrit avant
  que le présent n'ait atteint l'inscription l'annule : l'annotation est
  retirée, sans laisser de trace — lever puis baisser la main pendant un
  même mot ne laisse rien au transcript. Une fois atteinte par le
  présent, l'inscription appartient au passé : le geste contraire est
  inscrit à son tour.

Un geste se valide contre l'état déclaré (I.7) : une main levée en attente
d'inscription ne se lève pas une seconde fois.

**Perte de la parole.** Un humain voit qu'il a la parole à l'ouverture de
sa locution, et qu'il la perd à la fin de celle-ci posée par un autre
(I.2). Il appartient à l'interface de rendre la perte
de parole visible — y compris s'il continue de taper :
mettre en évidence que le texte saisi ne sera pas diffusé, ou lui
permettre de reprendre la parole.

**Espaces et ponctuation.** Les espaces qui accompagnent une ponctuation
doivent être insécables (I.4) ; l'interface peut les insérer d'elle-même
(avant `!`, `?`, `:`, `;`, `»`, après `«`).

### II.2 Convention de la main levée

Le modèle (I.7) ne crée aucun droit formel de priorité de parole associé à
la main levée. Un participant humain est informé de cette convention
(céder la parole face à une main levée en attente, ou lever soi-même la
main plutôt que de couper directement un participant en train de parler),
mais reste entièrement libre de l'ignorer — aucune application ni
contrainte n'est imposée côté interface.

### II.3 Attente pendant un aparté

Un participant humain absent d'un aparté en cours le sait par sa vue, qui
montre le début de l'aparté et ses participants (I.8). L'interface met en
évidence l'attente (par exemple un indicateur visuel) jusqu'à la fin de
l'aparté, et n'autorise aucune action pendant ce temps (pour une action
partie juste avant, voir II.1).

### II.4 Point ouvert — accès aux documents

La manière dont un participant humain consulte l'ensemble des documents
qui lui sont actuellement accessibles (I.9) n'est pas spécifiée à ce
stade. À trancher : interface dédiée, notification à l'octroi,
consultation à la demande, etc.

### II.5 Retour à l'interface

Une interface humaine sait toujours ce que le système a fait de ce
qu'elle lui a envoyé : c'est ce qui permet de montrer à l'humain ce qui
s'est passé, et de voir les erreurs de l'interface elle-même.

**Numérotation.** Les messages sont numérotés dans les deux sens, pour
chaque participant. Chaque côté les traite dans l'ordre de leurs numéros,
quel que soit leur ordre d'arrivée ; un message reçu deux fois n'a d'effet
qu'une fois.

**Une requête à la fois.** Le système prend les requêtes des humains à
la frontière où se trouve le présent, une fois achevée la diffusion du
tick qui la précède et connues les actions des LLM à cette frontière
(III.2) ; jusque-là, elles attendent — le plus souvent une fraction de
seconde. Il les traite alors une par une, dans l'ordre de leurs numéros
pour un participant, dans l'ordre d'arrivée entre participants, chacune
complètement :

- un texte prolonge la locution de son auteur ; une fin de parole
  s'inscrit à la fin du texte transmis, et une prise de parole qui
  l'annule la retire (II.1) ; un geste modifie l'état déclaré (II.1) ;
  puis le système passe à la requête suivante ;
- une action de coupure — prendre la parole, piloter un aparté — clôt la
  frontière : elle y prend effet, avec les gestes traités avant elle et
  les insertions des LLM, puis le présent avance, et les requêtes
  suivantes attendent la frontière suivante. Si une action LLM plus
  prioritaire a lieu à cette frontière (I.6), c'est elle qui prend
  effet, et l'action humaine attend, avec les requêtes qui la suivent,
  la frontière suivante, où elle est examinée à nouveau et reçoit alors
  sa réponse : recevable si l'humain fait partie de l'aparté,
  irrecevable s'il en est absent.

Les gestes sont inscrits une fois les requêtes de la frontière traitées
(II.1) : lever puis baisser la main pendant le même tick ne laisse pas
de trace. Deux humains qui prennent la parole pendant le même tick l'obtiennent
l'un après l'autre : le second coupe le premier à la frontière 1 de sa
locution.

**Recevable ou irrecevable.** Chaque requête est d'abord contrôlée contre
l'état du jeu au présent, ou à la frontière où elle prend effet (I.7,
II.1), et contre l'état déclaré pour un geste. Le système répond, dès
qu'il la traite, qu'elle est **recevable**, ou **irrecevable** avec la
raison : pas la parole, main déjà levée, gelé par un aparté, réservé au MJ, caractère
interdit dans un texte, etc. Rien n'est corrigé en silence : une requête
mal formée est irrecevable.

**Achevée.** Une requête recevable reçoit ensuite exactement un message
d'**achèvement**, quand le présent atteint son effet, ou quand il ne
l'atteindra plus. Il dit ce qu'elle est devenue :

| Requête | Achevée quand | Ce qu'elle est devenue |
| --- | --- | --- |
| Prendre la parole, piloter un aparté | le présent atteint la coupure | effectuée |
| Texte | le présent dépasse son dernier tick, ou une coupure jette ceux qu'il n'a pas encore dépassés | diffusé en entier, en partie ou pas du tout : ticks diffusés, ticks jetés, total |
| Terminer sa locution, commencer un silence | le présent atteint la fin de la locution, ou une coupure la devance, ou une prise de parole du même humain l'annule (II.1) | effectuée, ou sans effet |
| Reprendre la parole avant que sa fin soit diffusée | aussitôt | effectuée : sa fin est retirée ; une coupure déjà réglée à cette frontière a lieu quand même |
| Geste (main, demande d'aparté) | le présent atteint son annotation, ou un geste contraire la retire avant (II.1) | inscrit, ou annulé |
| Geste contraire d'un geste que le présent n'a pas encore atteint | aussitôt | sans effet : il annule le premier |

Une requête achevée n'a donc pas forcément abouti : un texte coupé à
moitié est achevé, avec la part diffusée et la part jetée.

**La parole** n'a pas de message à part : elle se lit dans la vue. Un
humain a la parole dès l'ouverture de sa locution, et jusqu'à sa fin,
quelle qu'en soit la cause (II.1).

**Exemple.** Alice et Benjamin demandent la parole pendant le même tick
de silence ; la requête d'Alice arrive la première. Le système la traite
à la frontière où se trouve le présent ; celle de Benjamin attend la
frontière suivante, la frontière 1 de la locution d'Alice.

```
Alice    → système : n° 4, prendre la parole
système  → Alice   : n° 4 recevable ; fin du silence (prise de parole
                     d'Alice) ; ouverture de la locution d'Alice ; n° 4 achevée
Benjamin → système : n° 7, prendre la parole
système  → Benjamin: n° 7 recevable ; fin de la locution d'Alice (prise de
                     parole de Benjamin) ; ouverture de la locution de
                     Benjamin ; n° 7 achevée
```

Alice reçoit les mêmes opérations que Benjamin : elle voit sa locution
s'ouvrir, puis se terminer.

Benjamin a coupé Alice juste après l'ouverture de sa locution : les vues
montrent `[MJ Alice parle] [Benjamin coupe la parole]`, puis la locution
de Benjamin. (Des règles pour protéger la parole des humains dans ce cas
pourront s'ajouter plus tard.)

---

# Partie III — Spécificités LLM

Cette partie décrit comment un participant LLM honore le contrat de la
Partie I, ainsi que tout ce qui n'a, par construction, aucun effet sur le
transcript ou sur ce que perçoivent les autres participants (pensées et
graphes de mémoire et de connaissance en particulier).

Un participant LLM reçoit le contenu du transcript qui lui est visible dès
qu'il est produit, futur anticipé compris (I.3) ; il ne connaît pas la
position du présent. Il est sollicité de deux manières : on lui demande
s'il veut agir sur une portion de la conversation (III.2), et, quand il a
la parole, ce qu'il veut dire (III.1).

### III.1 Génération par segments

Si le locuteur est un participant LLM, sa locution n'est pas générée en
une seule fois mais par segments successifs, chacun d'environ N tokens (N
est un paramètre, III.9). Le découpage ne change pas ce que le modèle
répond : chaque génération continue la précédente, comme si la réponse
était générée d'un seul tenant. Le segment s'arrête à la dernière fin de
mot de ce qui est généré ; le mot peut-être inachevé qui suit n'est pas
régénéré, il attend en réserve, et la génération suivante le prolonge. Sans
fin de mot dans une réserve de R fois N tokens (R est un paramètre, III.9),
la locution s'arrête.

- sa locution s'ouvre quand il prend la parole (tick d'ouverture, I.3),
  et un premier segment est généré ; un premier segment vide et final
  rend la parole sans rien dire : la locution s'achève sans texte ;
- chaque segment se termine entre deux mots, et indique s'il est le
  dernier de la locution (`final` — signifié par le token de fin de tour
  du modèle, ou par un saut de ligne : une locution tient sur une ligne,
  et ce que le modèle écrit après le saut de ligne est écarté) ;
- si le segment n'est pas le dernier, le segment suivant est généré dans
  la continuité, par anticipation (III.3) ;
- si une action de coupure survient avant la fin du segment courant, tout
  texte non encore diffusé est écarté ;
- si une action d'insertion survient (une main levée, par exemple), le
  texte qui suit l'annotation est écarté et régénéré, l'annotation étant
  désormais dans le contexte du locuteur (I.4) ; la réserve est jetée
  aussi, et la génération repart de la locution telle qu'inscrite au
  transcript — y compris quand
  l'annotation est inscrite à la frontière même de sa prise de parole :
  la prise de parole est maintenue (I.3), toute la locution est
  régénérée ;
- si la diffusion atteint la fin du dernier segment, la locution se
  termine — sa fin est `stop_speaking` (I.2) — et un silence commence
  (I.5).

Le locuteur LLM peut aussi se couper lui-même à une frontière de sa
propre locution (`start_silence`, I.7), en réponse à la demande d'action
qui porte sur elle (III.2) : le texte qui suit est écarté, un silence
commence ; il peut ensuite reprendre la parole.

### III.2 Décision des actions

**Lots.** Pour limiter la latence perçue tout en évitant un appel LLM à
chaque syllabe pour chaque participant, un participant LLM n'est pas
interrogé tick par tick mais par **lots** de M ticks (M est un paramètre,
III.9) : on lui demande s'il souhaite agir sur le lot, et il répond soit
« ne pas agir », soit une ou plusieurs actions, chacune à une frontière
du lot. Les lots se suivent, un lot après l'autre ; un lot ne chevauche
jamais deux événements, et il est plus court que M ticks quand le contenu
connu s'arrête avant (la fin de ce qu'un humain a transmis, par exemple).
Tout participant LLM non gelé est interrogé sur chaque lot qui lui est
visible — y compris le locuteur sur sa propre locution : il pourrait lever
la main ou commencer un silence. Le tick d'ouverture d'une locution ou
d'un silence fait partie du premier lot : un participant LLM peut agir à
la frontière 1 — lever la main quand quelqu'un commence à parler, ou
prendre la parole dès qu'un silence commence, c'est-à-dire répondre dès
qu'un locuteur a fini, sans le couper.

**Score d'intention.** À chaque frontière d'un lot, le participant LLM
détermine son intention, sous l'hypothèse qu'aucune action n'a eu lieu
aux frontières précédentes du lot. On détermine d'abord la liste des
actions effectivement envisageables à cette frontière (croisement type de
frontière / état du participant / état de main / état de demande d'aparté,
I.7) — « ne pas agir » en fait toujours partie. La question est formulée
avec ces actions numérotées de 1 à n. Le score retenu pour chaque action
correspond directement aux probabilités des tokens de réponse
correspondants, lues dans la distribution de sortie du modèle, plutôt
qu'à un score continu demandé explicitement. Pour un lot de M ticks, cela
représente M requêtes, effectuées en parallèle si possible.

**Tirage.** À chaque frontière, le participant tire au hasard, selon sa
distribution, s'il agit ou s'il ne fait rien ; dès qu'il agit à une
frontière, sa réponse s'arrête à cette frontière. Les tirages sont
indépendants d'une frontière à l'autre : la probabilité cumulée d'agir sur
un lot croît donc avec la longueur M de celui-ci, même pour un participant
faiblement enclin à agir à chaque frontière prise isolément — comportement
voulu, qui reproduit un participant en tension tout au long d'un lot
plutôt qu'un participant qui ne se prononce qu'une fois. Le modèle qui
produit ces distributions doit disposer, dans son contexte, du rythme
auquel ces tirages ont lieu, afin de produire des probabilités calibrées à
cette granularité. Un paramètre correctif ajuste empiriquement l'effet de
la fréquence des ticks sur le taux d'action, sans changer le mécanisme
(III.9, Annexe C) : un exposant k_a, dans ]0, 1], pour chaque action et
chaque situation — « prendre la parole » dans un silence et en coupant
quelqu'un ont chacune le leur ; lever ou baisser la main, en revanche,
gardent le même qu'on ait la parole ou non, puisque la main peut servir à
autre chose qu'à demander la parole (Benjamin, 1er décembre 2026 ; y
revenir obligerait à dire que la main ne sert qu'à demander la parole). La probabilité p(a) d'une action est celle
que le modèle donne à sa réponse, telle quelle, sans renormalisation sur
les actions envisageables : une réponse hors de la liste vaut « ne pas
agir » — un modèle qui comprend mal la question, à une frontière, n'agit
pas pour autant au hasard (Benjamin, 30 novembre 2026). Chaque action autre
que « ne pas agir » devient p'(a) = 1 − (1 − p(a))^k_a, et « ne pas agir »
prend le reste, p'(ne pas agir) = 1 − Σ p'(a). Autrement dit, si le modèle répond
comme si on lui demandait d'agir dans un horizon plus long que le tick,
k_a ramène la probabilité de l'action à l'échelle du tick (avec k_a = 0,1,
dix tirages successifs redonnent la probabilité d'origine) ; k_a = 1 la
laisse telle quelle. Un exposant ne fait que freiner son action : il règle
sa fréquence, celles des autres n'en dépendent pas (Benjamin, 29 novembre
2026).

**Intégrité causale.** Le participant reçoit le lot en entier, et souvent
la suite : il lui appartient de décider de son action à chaque frontière
sans tenir compte des ticks suivants (I.3). Les annotations d'une
frontière comptent, pour une décision à cette frontière, parmi ce qui
suit : elles relèvent des actions de cette frontière, dont le participant
n'a pas connaissance (I.3).

**Résolution du lot.** Le lot est réglé quand tous les participants LLM
interrogés ont répondu. Le résultat est soit « aucune action LLM sur ce
lot », soit une frontière d'action connue à l'avance :

- la frontière la plus précoce l'emporte : toute action remet en cause ce
  qui suit sa frontière (I.3), les actions à des frontières ultérieures
  sont jetées — elles ont été décidées sans connaître la première ;
- à cette frontière, les actions concurrentes sont arbitrées selon I.6 ;
- une action contraire à l'état du participant ou au type de frontière
  (I.7) est ignorée : c'est un défaut du participant, pas une action.

La diffusion réelle (II.1) n'attend pas que le lot soit réglé : un tick
est diffusé dès que les actions à la frontière qui le précède sont
connues. Elle s'arrête au premier des trois événements suivants — une
action humaine, la frontière d'action LLM ainsi déterminée, ou une
frontière dont les réponses sont encore attendues. Les requêtes humaines
ne sont traitées à une frontière qu'une fois connues les actions LLM à
cette frontière (II.5). Une coupure humaine l'emporte alors sur une
coupure LLM de priorité égale ou inférieure ; face à une coupure LLM
plus prioritaire, elle est reportée à la frontière suivante, où elle a
lieu si l'humain fait partie de l'aparté et est refusée sinon (I.6). Une
insertion humaine s'ajoute aux insertions LLM.

**Option — une coupure humaine règle sa frontière.** Pour réduire la
latence, une coupure humaine pourrait régler sa frontière : les réponses
LLM encore attendues à cette frontière seraient abandonnées, insertions
comprises (un LLM ne fait pas l'expérience d'une action ignorée, I.6). Non
retenue à ce stade : à reconsidérer si la latence se fait sentir.

**Option — lot raccourci.** Quand une action remet en cause le contenu à
partir d'une frontière f située à l'intérieur d'un lot dont les réponses
sont attendues, les réponses restent valables pour les frontières
jusqu'à f incluse (intégrité causale) : le lot peut être raccourci à f
plutôt que reposé, et le lot suivant commence à f. Sans cette
optimisation, le lot est reposé.

Ce mécanisme est identique pendant un silence (I.5) : le lot est une
fenêtre de M ticks de silence, sans la restriction par famille de
frontières puisqu'il n'y a pas de texte.

### III.3 Anticipation

L'incertitude côté LLM est entièrement résolue lot par lot (III.2), avant
la diffusion réelle aux humains. Seule reste l'incertitude humaine, sur
laquelle le système fait un pari optimiste — aucun humain n'agira — pour
réduire la latence perçue :

- **Inter-lots** — dès qu'un lot est réglé sans action LLM, le lot
  suivant est soumis aux participants LLM, pendant la diffusion réelle.
- **Prolongement du silence** — le silence est prolongé par blocs (I.5)
  avant d'être entendu, et ses lots sont soumis à l'avance.
- **Inter-segments** — une fois un segment entier réglé sans action LLM,
  le segment suivant peut être généré et soumis par avance pendant la
  diffusion réelle du segment courant. Un seul segment d'avance est
  utile : le segment suivant ne pouvant servir qu'après la diffusion
  complète du précédent, anticiper davantage n'apporte aucun gain.

Une **politique d'anticipation** décide s'il faut chercher à produire la
suite — prolonger le silence ou générer le segment suivant — selon
l'avance prise sur le présent.

Si le pari est démenti (un humain agit), le travail anticipé après son
action est jeté sans conséquence sur la cohérence du transcript : le coût
d'un pari raté est purement computationnel.

**Latence sèche incompressible.** Dès qu'une action se produit
effectivement, tout le travail anticipé en aval est perdu et doit être
régénéré. Cette latence dépend directement de N : plus N est grand, plus
elle est importante à chaque action, même si un N grand réduit par
ailleurs la fréquence des appels de génération en régime sans action — un
compromis à arbitrer empiriquement (III.9). Le premier segment d'une prise
de parole est le seul autre moment où une latence sèche est
structurellement incompressible : aucune anticipation n'a alors encore pu
être engagée.

### III.4 Pensée

Une pensée est une parole silencieuse qu'un participant LLM s'adresse à
lui-même, disponible pendant un silence (`start_thinking`). Elle n'est
jamais perçue par aucun autre participant, et elle n'existe pas dans le
transcript : le reste du système n'en a aucune connaissance. Elle est
propre au participant LLM, qui l'écrit dans son propre contexte (III.6),
où elle reste et influe sur la suite de son comportement — comme le
montre la vue de Benjamin ci-dessous. Les effets décrits ci-dessous
relèvent de la manière dont le participant LLM construit sa propre vue.

Commencer à penser fige, dans la vue du penseur, le compteur
`[Silence X,X s]`. Comme une locution, une pensée tient sur une ligne :
elle s'arrête d'elle-même quand le modèle finit son tour ou passe à la
ligne. Elle est générée comme une locution (III.1) : par générations
successives d'environ P tokens (P est un paramètre, III.9), chacune
continuant la précédente, la pensée s'allongeant jusqu'à la dernière fin
de mot, le reste attendant en réserve ; sans fin de mot dans une réserve
de R fois P tokens, elle s'arrête. Le participant peut aussi, à tout moment, décider d'arrêter
de penser (`stop_thinking`) : cela ouvre, dans sa vue, un nouveau silence,
compté depuis la fin de la pensée. La durée perçue est la somme des
silences et du temps de la pensée : le temps passé à penser s'y ajoute
réellement, il n'est pas escamoté.

**Exemple.** Alice (MJ) vient de parler puis de s'arrêter. Vue de
Benjamin :

`[MJ Alice parle] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 0,1 s]`

À 2,3 s, Benjamin commence à réfléchir, puis arrête sa pensée. Vue de
Benjamin :

`[MJ Alice parle] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 2,3 s]`
`[Benjamin - pensée] Suis-je sûr qu'il est vide ? [Silence 0,1 s]`

Après 1,0 s de silence supplémentaire, Benjamin prend la parole. Vue de
Benjamin :

`[MJ Alice parle] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 2,3 s]`
`[Benjamin - pensée] Suis-je sûr qu'il est vide ? [Silence 1,0 s]`
`[Benjamin parle] Je m'arrête pour écouter, qu'est-ce que j'entends ?`

Alice, elle, n'a eu aucune pensée pendant ce même silence ; sa vue
montre :

`[MJ Alice parle] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 3,9 s]`
`[Benjamin parle] Je m'arrête pour écouter, qu'est-ce que j'entends ?`

La pensée est diffusée dans la vue de son auteur au rythme d'exactement un
token généré par tick de silence (0,1 s) : quand le silence avance
d'un tick pour les autres participants, la pensée diffuse un token
supplémentaire pour le penseur. Plusieurs tokens qui forment ensemble un
même caractère (un caractère rare, écrit en octets) ne comptent que pour un
tick. Ce qui est généré mais pas encore diffusé est à venir : le penseur ne
le voit pas encore. La granularité syllabique n'est pas
nécessaire ici, puisque personne d'autre ne perçoit la pensée en train de
se former : on se contente de vérifier, à la granularité de la famille
restreinte, si une action doit interrompre la pensée en cours ou si le
participant décide de l'arrêter.

Dans l'exemple, Benjamin génère une pensée de 6 tokens avant de l'arrêter :
6 × 0,1 s = 0,6 s. La durée perçue par Alice (3,9 s) est bien la somme des
deux silences perçus par Benjamin (2,3 + 1,0 s) et du temps de diffusion de
sa pensée (0,6 s).

**Action d'un tiers pendant une pensée.** Deux cas :

- une action de coupure (I.6) — un autre participant prend la parole,
  déclenche ou termine un aparté : la pensée en cours est purement et
  simplement terminée, comme le silence l'aurait été pour un participant
  qui ne pensait pas ;
- une action d'insertion (I.6) — lever ou baisser la main, demander ou
  annuler un aparté : elle s'insère dans le flux de pensée du penseur, non
  pas au milieu d'un mot, mais à la fin du mot en cours — le penseur la
  voit donc avec un léger retard ; la suite de la pensée est alors
  régénérée avec cette annotation présente dans le contexte — exactement le
  même principe que pour une locution (I.4) — et le participant reste en
  mode pensée, libre de la poursuivre ou de l'arrêter.

Comme pendant une locution, le penseur ne se voit proposer d'actions
discrètes (lever ou baisser la main, demander ou annuler un aparté)
qu'entre deux mots de sa pensée : au milieu d'un mot, il peut seulement
continuer, arrêter de penser ou prendre la parole. Ses propres annotations
tombent donc toujours à une fin de mot.

### III.5 Mémoire et connaissance : structure

Au-delà du transcript, qui reste la source de vérité factuelle et
exhaustive, chaque participant LLM construit et consulte ses propres
représentations de ce qu'il sait — de la même manière qu'un joueur humain
ne rejoue pas la partie depuis un enregistrement complet, mais depuis ce
qu'il en a retenu et noté. Ces représentations n'ont, par construction,
aucun effet sur le transcript ni sur ce qu'un tiers perçoit : elles
n'appartiennent donc pas au contrat d'interface (Partie I), mais
entièrement à cette implémentation.

Ces représentations se distinguent selon deux axes indépendants : un axe
de nature (mémoire, involontaire, vs connaissance, délibérée) et un axe de
rôle (joueur vs MJ) — soit quatre espaces, mais structurellement deux types
seulement :

|  | Souvenirs | Connaissance |
| --- | --- | --- |
| **Joueur** | souvenirs du joueur (pas du PJ qu'il incarne) | notes prises en cours de partie |
| **MJ** | souvenirs du MJ | scénario et notes fusionnés |

À ces deux types s'ajoute un troisième système, orthogonal : les documents
(I.9), gérés séparément (contenus octroyés et révoqués), référençables
depuis un graphe de connaissance mais jamais depuis un graphe de
souvenirs.

Chaque espace est représenté sous forme de graphe : un ensemble de nœuds
reliés par des liens, à la manière d'un wiki — un choix uniforme qui permet
un mécanisme unique de sélection par pertinence (III.6), paramétré par type
de graphe plutôt que réinventé pour chacun.

Un nœud porte au minimum :

- un identifiant technique, stable et opaque — invariant si le nœud est
  renommé ou reformulé, notamment lors de la consolidation ;
- un contenu textuel qui porte l'intégralité du sens du nœud (y compris,
  le cas échéant, la nature de ses liens) ;
- des liens sortants non typés vers d'autres nœuds du même graphe, portés
  par une mention inline dans le texte du nœud — si la nature d'un lien a
  besoin d'être exprimée, elle l'est dans le texte des nœuds concernés, pas
  dans une métadonnée du lien ;
- une liste ordonnée de post-scriptums (PS), éventuellement vide (voir
  plus bas).

**Un nœud du graphe de souvenirs porte en outre** une liste d'expressions
clés, au plus R (III.9), chacune isolant un unique concept (ex. « cheveux
roux », pas « jolie femme aux cheveux roux ») plutôt que de le noyer dans
une formulation composite — elles servent exclusivement au mécanisme de
rappel par expressions clés (III.6) et ne sont jamais montrées telles
quelles à un participant. **Un nœud du graphe de connaissance ne porte pas
d'expressions clés** : sa découvrabilité en cours de session repose
uniquement sur la navigation par liens (III.6), cohérent avec le fait que
ce graphe est plus restreint en volume que celui des souvenirs (III.5.c).

Un lien sortant est porté par une mention inline dans le texte du nœud,
sous la forme `[texte affiché](#identifiant)` — une syntaxe proche du lien
Markdown, qui délimite sans ambiguïté la portée exacte de la mention, y
compris en cas de mentions adjacentes ou imbriquées. Le texte affiché peut
varier librement d'une rédaction à l'autre ; seul l'identifiant compte pour
la résolution du lien.

Un nœud est borné en taille (paramètre Q, en tokens, III.9). Si un nœud
dépasse ce plafond, sa scission en plusieurs nœuds est traitée par la
consolidation légère (III.6) au rebuild suivant — jamais en cours de
session, pour les mêmes raisons de cache qui interdisent toute réécriture
d'un nœud déjà présent dans un contexte actif.

**Post-scriptum (PS).** Un PS est un contenu attaché à un nœud existant,
sans jamais en réécrire le corps. Il permet de faire évoluer ce qu'un nœud
représente sans rouvrir son contenu déjà rédigé — utile en particulier pour
un nœud déjà injecté dans un contexte en cours, ou pour un nœud long terme
dont la réécriture est par ailleurs réservée à la consolidation (III.5.a).

Un PS n'est pas un nœud : il ne porte pas d'identifiant et ne peut donc
jamais être la cible d'un lien inline, ni d'un autre PS. Il porte en
revanche :

- un contenu textuel ;
- pour un PS attaché à un nœud de souvenirs, ses propres expressions clés,
  qui s'ajoutent à celles du nœud porteur pour le rappel par expressions
  clés (III.6) — un PS n'est jamais indexé pour lui-même, il enrichit
  l'indexation du nœud auquel il est attaché ; un PS attaché à un nœud de
  connaissance n'a pas d'expressions clés, par cohérence avec l'absence
  d'expressions clés du nœud lui-même ;
- d'éventuels liens sortants inline vers des nœuds du même graphe,
  exactement comme un nœud (mais jamais vers un PS) ;
- sa position dans la liste ordonnée des PS du nœud porteur, ce qui lui
  permet de faire référence à un PS antérieur du même nœud (ex.
  « Contrairement à ce qui a été écrit au-dessus, […] »).

Quand un nœud est sélectionné (III.6), l'ensemble de ses PS, dans leur
ordre, est sélectionné avec lui — un nœud et ses PS forment un seul bloc de
contenu du point de vue de la sélection.

Un PS peut être créé aussi bien sur un nœud court terme que long terme
(III.5.a), par les mêmes processus de fond que ceux qui créent des nœuds
(III.5.b, III.7) — voir ces sections pour le déclenchement.

Les PS accumulés sur un nœud ne sont jamais perdus, mais peuvent être
digérés — c'est-à-dire assimilés au corps du nœud, la liste de PS
redevenant vide ou partielle en conséquence — par l'un des deux niveaux de
consolidation (III.5.a, III.6) :

- la **consolidation légère**, déclenchée à chaque rebuild de sélection,
  peut réécrire un nœud court terme pour y intégrer ses PS (en le scindant
  le cas échéant s'il devient trop volumineux, III.9), et peut fusionner
  entre eux les PS d'un nœud long terme sans toucher au corps de ce
  dernier ;
- la **consolidation lourde**, entre deux sessions (III.5.a), reste seule
  habilitée à intégrer des PS au corps d'un nœud long terme.

Ces graphes sont strictement privés à leur participant : aucun autre
participant, y compris le MJ pour la connaissance ou les souvenirs d'un
joueur, n'y a accès pendant la partie. Seul un outillage hors-jeu
(débogage, analyse) peut consulter n'importe quel graphe, au même titre
qu'il a accès à l'intégralité du transcript — ce n'est pas une exception au
cloisonnement en jeu. L'accès d'un participant à ses propres graphes n'est
jamais une action du catalogue I.7 : voir III.6 pour la manière dont
chaque graphe est effectivement porté à son contexte.

#### III.5.a Graphe de souvenirs

Le graphe de souvenirs vise à simuler le comportement d'une mémoire
humaine, non à tenir un journal fidèle. Deux conséquences :

**Imperfection dès l'écriture.** Un nœud de souvenir n'est jamais une copie
fidèle d'un événement du transcript, y compris à sa création : il est
généré par un LLM instruit de reproduire les biais d'une mémoire humaine en
formation (attention sélective, interprétation immédiate, oubli ou
déformation de détails) — y compris pour les souvenirs à court terme, qui
sont déjà une reconstruction partielle. Seul le transcript garde une trace
fidèle. Un souvenir peut ainsi légitimement évoquer un document ou une note
qui a depuis changé : le graphe de souvenirs n'est pas qu'une
représentation de l'état courant des choses, c'est aussi un historique de
ce qui a été vécu.

**Cloisonnement strict.** Un nœud de souvenir ne porte jamais de lien
sortant vers un autre graphe (connaissance ou document), même pour le même
participant. Un participant peut se souvenir d'avoir écrit une note ou lu
un document, mais ce souvenir n'est pas structurellement relié à la note
ou au document en question : il devra, comme un humain, aller la chercher
dans sa connaissance. Choix délibéré de fidélité comportementale, pas une
limitation technique.

Deux niveaux de mémoire, portés par un statut sur chaque nœud :

- **court terme** — créés à la volée pendant la session en cours,
  l'équivalent d'une mémoire de la journée ;
- **long terme** — issus de la consolidation, qui n'a lieu qu'entre deux
  sessions, jamais pendant, l'équivalent du sommeil.

Un nœud court terme peut lier un nœud long terme existant. Aucun nœud long
terme ne peut être modifié en dehors de la consolidation. Pendant la
partie, la sélection par pertinence (III.6) interroge indifféremment le
court terme de la session en cours et le long terme accumulé.

Métadonnées d'historique (en plus du contenu et des liens) : date de
création, trace des rappels (chaque sélection ou injection en contexte),
date de dernière modification. Elles sont ignorées par le mécanisme de
sélection (III.6) — elles ne doivent influencer ni ce qui est jugé
pertinent, ni la présentation du contenu au LLM — et servent uniquement à
la consolidation, pour décider quoi renforcer, estomper ou fusionner.

**Consolidation.** Deux niveaux, de portée différente :

- La **consolidation lourde**, décrite ci-après, a lieu entre deux
  sessions (jamais pendant), et reste le seul moment où un nœud long terme
  peut voir son corps réécrit — notamment pour y intégrer le contenu de ses
  post-scriptums (III.5).
- La **consolidation légère** (III.6), déclenchée à chaque rebuild de
  sélection pendant une session, a une portée plus restreinte : elle peut
  réécrire un nœud court terme pour y intégrer ses PS (en le scindant si
  besoin, III.9), et peut fusionner entre eux les PS d'un nœud long terme
  sans toucher au corps de ce dernier. Elle ne procède à aucune des
  opérations propres à la consolidation lourde (renforcement ou estompage
  de nœuds, fusion de nœuds distincts, émergence de nœuds d'abstraction).

Entre deux sessions, le graphe de souvenirs est retravaillé par un LLM
instruit de reproduire un comportement de mémoire humaine plausible — non
un résumé optimal ni une compression sans perte. Ce processus intègre les
nœuds court terme de la session écoulée dans le long terme, peut renforcer
ou estomper des nœuds existants, fusionner des nœuds proches, digérer les
post-scriptums accumulés sur un nœud, qu'il soit court ou long terme, et
faire émerger des nœuds d'abstraction absents de toute expérience directe
(ex. après avoir rencontré séparément une licorne et un chat cornu, tous
deux magiques, un nœud « animal à une corne, capable de magie » peut
émerger, lié aux deux nœuds d'origine). Les nœuds court terme de la session
écoulée sont ensuite vidés du graphe actif — le transcript, lui, garde une
trace exhaustive de la session ; il n'y a donc pas de perte d'information
au niveau du système, seulement au niveau de ce que le participant « se
rappelle » activement.

#### III.5.b Processus de création des souvenirs

La création de souvenirs est confiée à un processus de fond dédié,
distinct du participant-acteur qui vit la scène. Choix délibéré : la
mémoire est involontaire par construction, elle ne doit donc pas dépendre
du jugement de l'acteur sur ce qui « mérite d'être retenu » — un tel
jugement relève du domaine délibéré de la connaissance (III.5.c).

Déclencheurs : à chaque changement de locuteur ; au début et à la fin
d'une pensée ; au bout d'un plafond P de tokens non encore soumis au
processus (III.9), pour éviter qu'une locution ou une pensée très longue ne
laisse un volume trop important à digérer d'un coup — plafond appliqué par
participant, chacun avec son propre curseur, sans couper la locution ou la
pensée en cours : le dépassement déclenche l'appel au prochain point de
coupure atteint.

**Question posée.** Le processus reçoit la conversation récente (même vue
que l'acteur) et le contexte actuel du participant (sélection initiale et
zone conversation, III.6), et répond à une question fermée : y a-t-il
quelque chose à retenir ? Si oui, il peut créer un ou plusieurs nœuds
court terme, ou ajouter un post-scriptum à un nœud existant, court ou long
terme (III.5). La création d'un nœud produit, dans le même appel, son
contenu, ses liens sortants éventuels et ses expressions clés (III.5) —
ces dernières ne font l'objet d'aucun traitement ultérieur séparé.

**Portée limitée**, par contraste avec la consolidation : ce processus peut
relier ou faire interagir des nœuds existants, mais son action doit rester
légère (créer un nœud, ajouter un post-scriptum), sans réévaluation
profonde du graphe ni réécriture d'un nœud existant. Le travail plus lourd
(fusion, estompage, émergence d'abstractions, intégration des
post-scriptums au corps d'un nœud) reste réservé aux deux niveaux de
consolidation (III.5.a, III.6).

#### III.5.c Graphe de connaissance

Le graphe de connaissance rassemble ce qu'un participant sait et a choisi
de noter, de manière délibérée et contrôlée — par opposition au graphe de
souvenirs, involontaire et imparfait par construction.

Pour un joueur, il correspond aux notes prises en cours de partie sur ce
qu'il vit en tant que joueur, pas en tant que PJ — strictement privé, y
compris vis-à-vis du MJ. Pour le MJ, il fusionne ce qui relèverait, pour un
humain, à la fois du scénario préparé en amont et des notes prises en cours
de partie (ex. « éviter les araignées, Benjamin est arachnophobe ») ; aucune
distinction structurelle n'est faite entre un nœud écrit avant la partie
et un nœud ajouté ou amendé en cours de session.

Un nœud de connaissance peut porter un lien vers un document (I.9) auquel
le participant a accès. Plus généralement, la bibliothèque personnelle de
documents d'un participant peut elle-même être représentée comme un
sous-graphe du graphe de connaissance : un nœud-racine dont le contenu sert
d'index (brève description de chaque document accessible), avec des liens
sortants pointant vers les documents eux-mêmes en tant que feuilles. Cela
permet au mécanisme de sélection (III.6) de naviguer ce sous-graphe
exactement comme le reste de la connaissance, la racine servant
d'aiguillage sémantique avant d'atteindre le contenu complet d'une feuille.
Cette représentation en sous-graphe est un choix propre aux participants
LLM ; elle n'a aucune incidence sur le modèle de partage des documents
décrit en I.9.

**Post-scriptums.** Comme pour le graphe de souvenirs (III.5), un nœud de
connaissance peut porter des post-scriptums. Ils permettent, par exemple,
au MJ de faire évoluer une note existante — « éviter les araignées,
Benjamin est arachnophobe » complétée plus tard par un PS « sauf en cas de
danger plus grand, cf `<#id>` » — sans rouvrir le nœud d'origine. La
création d'un PS de connaissance suit les mêmes déclencheurs que le rappel
en cours de session (III.6).

Contrairement au graphe de souvenirs, le graphe de connaissance ne connaît
pas de distinction court terme / long terme ; la digestion des PS
accumulés (assimilation au corps du nœud, scission si trop volumineux)
relève donc uniquement de la consolidation légère au rebuild (III.6) — il
n'y a pas ici de consolidation lourde inter-session équivalente à
III.5.a : les connaissances étant nettement moins volumineuses que les
souvenirs, la consolidation légère suffit.

### III.6 Sélection par pertinence

Le système repose sur deux mécanismes de sélection par pertinence, de
nature différente et appliqués à des moments différents : le **rappel en
cours de session**, continu et localisé, et le **scoring de rebuild**,
ponctuel et global. Les deux graphes (souvenirs, connaissance — ce dernier
incluant les documents, atteints comme ses feuilles) en bénéficient
également.

**Structure du contexte d'un participant.** Le contexte soumis à un appel
LLM pour un participant donné se décompose en quatre parties, dans cet
ordre :

1. les instructions de base (rôle, consignes comportementales, Annexe B) ;
2. la **sélection initiale** : un ensemble figé de nœuds (souvenirs et
   connaissance, documents compris), déterminé au dernier rebuild ;
3. la **zone conversation** : le déroulé, dans l'ordre chronologique, de
   tout ce qui s'est produit depuis ce rebuild — la vue du participant
   (I.1) et ses pensées (III.4), nœuds nouvellement créés ou modifiés par un post-scriptum
   (III.5), nœuds existants rappelés en cours de session, révocations de
   documents (I.9) ;
4. l'instruction spécifique de l'appel (génération d'un segment, de
   pensée, ou demande d'action).

Seule la partie 4 est réécrite à chaque appel ; les parties 1 à 3 ne sont
jamais modifiées une fois écrites, seulement complétées par la fin — la
partie 3 s'allonge au fil de la session, jusqu'au prochain rebuild. Cette
contrainte découle directement de la nature du KV cache d'un LLM : toute
modification en amont de la fin du contexte invalide le cache de tout ce
qui suit, ce qui serait prohibitif appliqué à chaque appel. Le futur
anticipé jeté par une action (I.3) est la seule exception : il est retiré
de la fin de la zone conversation, ce qui ne coûte que le recalcul de ce
qui le remplace.

**Rappel en cours de session.** Quand un nœud existant du graphe, non
encore présent dans le contexte, devient pertinent au regard de la
conversation en cours, il est ajouté à la suite de la zone conversation.
Le mécanisme dépend du graphe concerné :

- pour le **graphe de souvenirs**, deux mécanismes, indépendants,
  alimentent ce rappel : la **navigation par liens** (un nœud déjà présent
  dans le contexte porte des liens inline vers d'autres nœuds, III.5, qui
  deviennent des candidats directs) et le **rappel par expressions clés**
  (score HNSW, voir plus bas) ;
- pour le **graphe de connaissance** (documents compris), seule la
  **navigation par liens** s'applique — il n'y a pas de rappel par
  expressions clés pour ce graphe.

Ce rappel est porté par un unique appel LLM par déclenchement (mêmes
déclencheurs qu'en III.8), qui produit les candidats du ou des mécanismes
applicables au graphe concerné. Aucun nœud n'est jamais retiré de la zone
conversation en cours de session : la sélection ne fait que croître entre
deux rebuilds. Ce processus tourne hors chemin critique.

**Rappel par expressions clés (score HNSW).** Ce mécanisme ne s'applique
qu'au graphe de souvenirs. Chaque nœud de ce graphe porte des expressions
clés, indexées par embeddings via une structure de recherche de plus
proches voisins approchée de type HNSW, de complexité sous-linéaire en
nombre de nœuds : une requête n'est donc jamais comparée à l'ensemble du
graphe, seulement à une poignée de candidats retrouvés par la structure
d'index. Le **score additif** d'un nœud candidat pour une requête donnée
est la somme des scores de similarité entre chacune des expressions clés
de la requête et les expressions clés de ce nœud qui leur sont les plus
proches — y compris celles apportées par ses post-scriptums (III.5). Il
n'y a pas de formule logique explicite (ET/OU) à construire : un nœud qui
répond à plusieurs expressions clés de la requête à la fois obtient un
score cumulé plus élevé qu'un nœud qui n'en satisfait qu'une seule. La
qualité de ce mécanisme dépend directement de la qualité de formulation
des expressions clés : un mot polysémique mal isolé (ex. « argent » pour
le métal, confondu avec « argent » au sens de monnaie) peut produire un
faux positif ; une stratégie de reformulation en cas de faux positif
récurrent reste un point ouvert (Annexe C). Ce mécanisme ne sert qu'au
rappel en cours de session pour les souvenirs ; il n'intervient ni pour la
connaissance, ni dans le scoring de rebuild, qui repose sur un mécanisme
distinct décrit ci-dessous.

**Rebuild.** Quand la taille du contexte dépasse un seuil S_max
(paramètre, III.9), le système procède à un rebuild :

1. un appel LLM dédié reçoit l'intégralité du contexte du participant tel
   qu'il existe au moment du déclenchement (sélection initiale + zone
   conversation), avec une instruction ajoutée demandant d'attribuer un
   score de pertinence pour la suite à chacun des nœuds actuellement
   présents dans ce contexte ;
2. les nœuds les mieux scorés sont retenus pour former la nouvelle
   sélection initiale, jusqu'à une taille cible S_cible (paramètre, exprimé
   en tokens ou en proportion de S_max, III.9) ;
3. la **consolidation légère** est appliquée à l'ensemble des nœuds
   présents dans le contexte au déclenchement du rebuild qui portent des
   post-scriptums — qu'ils soient ou non retenus dans la nouvelle
   sélection initiale : un nœud court terme portant des post-scriptums peut
   être réécrit pour les y intégrer (avec scission en plusieurs nœuds si le
   résultat dépasse la taille maximale Q, III.5, III.9) ; les
   post-scriptums d'un nœud long terme peuvent être fusionnés entre eux,
   sans modification du corps de ce dernier (III.5.a) ;
4. la zone conversation est vidée. *(Point ouvert : faut-il ré-agréger une
   portion de conversation récente après le rebuild, et sous quelle forme
   — voir Annexe C.)*

**Cas particulier des documents révoqués.** Une révocation (I.9) survenue
en cours de session ne retire rien rétroactivement du contexte déjà
constitué : le document reste tel quel dans la zone conversation jusqu'au
rebuild suivant, pour les mêmes raisons de cache que celles gouvernant le
reste de la sélection. À compter de la révocation, le document concerné
n'est simplement plus éligible ni au rappel en cours de session, ni à la
nouvelle sélection initiale du prochain rebuild — il en disparaît alors
naturellement, sans traitement spécifique.

La sélection courante n'est donc pas un état édité en continu par
remplacement de nœuds faibles : elle procède du couple rappel en ajout
(pendant la session, par liens et/ou par expressions clés selon le graphe)
/ reconstruction complète par scoring dédié (au rebuild).

### III.7 Prise de note dans la connaissance

Ce qui entre dans le graphe de connaissance résulte d'un choix délibéré
(III.5.c) — mais ce caractère volontaire concerne la nature de ce qui est
retenu (un souvenir s'impose, une note se choisit), pas nécessairement le
fait qu'il faille une action bloquante et explicite pour la produire.
Mécaniquement, la prise de note repose sur un processus de fond très
proche de celui de III.5.b, avec les mêmes déclencheurs que le rappel en
cours de session (III.6). Comme pour un nœud de souvenir, la création d'un
nœud de connaissance, ou l'ajout d'un post-scriptum à un nœud existant
(III.5), produit, dans le même appel, son contenu, ses liens sortants
éventuels et ses expressions clés le cas échéant.

**Aucune action de catalogue, aucun coût sur l'axe locution.** Consulter
ou noter quelque chose dans sa connaissance — y compris naviguer jusqu'à un
document via le nœud-racine — n'est pas une action du catalogue I.7 : cela
peut se produire en parallèle de n'importe quel état du participant,
exactement comme un joueur humain peut griffonner une note sans que cela
l'empêche d'écouter. Cela ne fige rien, n'interrompt rien, et n'entre
jamais en conflit d'arbitrage (I.6) avec une autre action.

**Conscience de la prise de note.** Le participant LLM possède
l'information dans son contexte de son état de prise de note (par exemple
l'identifiant du nœud qu'il est en train de modifier, la position du
curseur).

**Coût maîtrisé par consigne plutôt que par seuil dur.** Pour éviter une
accumulation excessive de notes ou de post-scriptums, on ne fixe pas de
plafond mécanique : le processus reçoit une consigne l'invitant à rester
anecdotique (la plupart des sollicitations doivent aboutir à « rien à
noter ») et à éviter de dupliquer ce qui est déjà couvert par un nœud
existant ou un PS existant sur ce nœud, visible via le contexte courant. Ce
choix relève de la même famille de décisions que les autres consignes
comportementales du système (Annexe B) : préférer un jugement LLM guidé par
une consigne bien formulée plutôt qu'un critère dur, quand le critère
pertinent est de toute façon un jugement de valeur difficile à figer
mécaniquement.

### III.8 Les processus de fond

Deux familles de processus de fond, selon leur rythme de déclenchement.

**Processus continus**, qui partagent un même rythme de déclenchement :

- changement de locuteur ;
- changement de mode d'expression parole ↔ pensée, dans les deux sens ;
- plafond P de tokens non traités, par participant (III.9).

| Processus | Rôle |
| --- | --- |
| Création de souvenirs (III.5.b) | Décide s'il y a quelque chose à retenir dans le graphe de souvenirs ; crée un nœud court terme, ou ajoute un post-scriptum à un nœud existant (court ou long terme, III.5). |
| Rappel en cours de session — souvenirs (III.6) | Ajoute à la zone conversation les nœuds de souvenirs devenus pertinents, par navigation de liens ou par expressions clés. |
| Prise de note (III.7) | Décide s'il y a quelque chose à noter délibérément dans le graphe de connaissance ; crée un nœud, ou ajoute un post-scriptum. |
| Rappel en cours de session — connaissance (III.6) | Ajoute à la zone conversation les nœuds de connaissance (documents compris) devenus pertinents, par navigation de liens uniquement. |

**Processus ponctuel**, déclenché par un événement distinct — le
franchissement du seuil S_max (III.9), pas les déclencheurs ci-dessus :

| Processus | Rôle |
| --- | --- |
| Scoring et reconstruction de sélection (III.6) | Score chaque nœud présent dans le contexte pour décider de la nouvelle sélection initiale. |
| Consolidation légère (III.6) | Digère les post-scriptums des nœuds présents dans le contexte au déclenchement : réécriture d'un nœud court terme pour y intégrer ses PS (avec scission si besoin), fusion des PS entre eux pour un nœud long terme. |

Chacun de ces processus est un appel LLM ponctuel, hors chemin critique,
chargé d'une tâche précise sans interaction itérative avec
l'environnement — par opposition à un participant, qui perçoit et agit
réellement dans la partie. Les deux processus déclenchés au rebuild
peuvent être fusionnés en un seul appel ou rester distincts — question
laissée ouverte.

### III.9 Paramètres à calibrer empiriquement

Sept paramètres indépendants, de nature différente (contenu de génération,
temps, volume à digérer, taille de nœud, richesse d'indexation, taille de
contexte), ce qui exclut de les fusionner en un seul :

- **N** — taille du segment de génération, en tokens (III.1).
- **P** — taille d'une génération de pensée, en tokens (III.4) ; par
  défaut, N.
- **R** — facteur de réserve : sans fin de mot dans R fois N (ou P) tokens
  en réserve, la locution ou la pensée s'arrête (III.1, III.4) ; valeur
  indicative : huit.
- **M** — taille d'un lot, en ticks (III.2). La durée d'un bloc de silence
  (I.5) en est un multiple, pour que les lots d'un silence soient
  complets.
- **P** — plafond de tokens non digérés déclenchant les processus continus
  (III.5.b, III.6, III.7), par participant.
- **Q** — taille maximale d'un nœud de souvenir ou de connaissance, en
  tokens (III.5).
- **R** — nombre maximal d'expressions clés par nœud de souvenirs (III.5),
  valeur indicative : dix. Ne s'applique pas aux nœuds de connaissance,
  qui n'ont pas d'expressions clés.
- **S_max** — seuil de taille du contexte d'un participant (en tokens)
  déclenchant un rebuild (III.6).
- **S_cible** — taille cible de la nouvelle sélection initiale après un
  rebuild (III.6), exprimée soit en tokens, soit en proportion de S_max.

N et M gouvernent le compromis entre latence perçue par les humains et
débit de génération — M gouverne en outre, via les exposants correctifs
évoqué en III.2, le taux d'action LLM perçu à longueur de lot égale. P
gouverne un compromis voisin mais distinct, propre aux processus continus
de la mémoire et de la connaissance : un P trop grand laisse s'accumuler un
volume trop important à digérer d'un coup ; un P trop petit sollicite ces
processus trop fréquemment pour peu de matière nouvelle à chaque fois. Q
gouverne le compromis entre richesse descriptive d'un nœud et coût en
tokens dans le contexte : un Q trop petit empêche de décrire correctement
le concept porté par le nœud et de le lier suffisamment à d'autres nœuds ;
un Q trop grand pèse sur le remplissage du contexte de chaque participant.
Q intervient notamment dans la consolidation légère (III.6) : c'est le
seuil qui détermine si un nœud, une fois ses post-scriptums digérés dans
son corps, doit être scindé en plusieurs nœuds. R gouverne la richesse du
rappel par expressions clés pour les souvenirs : un R trop petit prive un
nœud de traits pourtant pertinents pour de futurs rappels ; un R trop grand
dilue l'indexation et alourdit chaque création de nœud. S_max et S_cible
gouvernent un compromis propre au rebuild : un S_max trop grand laisse
grossir le contexte au point de dégrader la latence de génération et
retarde la digestion des post-scriptums accumulés ; un S_max trop petit
déclenche des rebuilds trop fréquents, chacun coûtant un appel de scoring
sur un contexte entier. S_cible gouverne un compromis symétrique : trop
proche de S_max, il ne laisse que peu de marge de croissance avant le
rebuild suivant ; trop petit, il perd une part importante de ce qui avait
été jugé pertinent.

Pour la suite de cette spécification, on suppose que des valeurs de N, M,
P, Q, R, S_max et S_cible satisfaisant ces contraintes ont été trouvées
empiriquement.

---

# Annexe A — Lexique

- **Action de coupure** — action qui met fin à l'événement en cours et en
  ouvre un autre : prendre la parole, commencer un silence, piloter un
  aparté. Les actions de coupure sont exclusives à une même frontière
  (I.6).
- **Action d'insertion** — action qui s'insère dans l'événement en cours
  sans y mettre fin, sous forme d'annotation : main, demande d'aparté,
  octroi et révocation de document (I.6).
- **Action discrète** — action permise uniquement aux frontières de la
  famille restreinte, c'est-à-dire entre deux mots (I.4) : les actions
  d'insertion. Les actions de coupure, elles, sont permises à toute
  frontière.
- **Annotation** — contenu rattaché à un événement principal, à une de ses
  frontières, qui ne modifie ni ne rompt cet événement pour les
  participants n'y ayant pas accès (I.2).
- **Aparté** — échange privé entre le MJ et un sous-ensemble des
  participants ; transparent : son début, sa composition et sa fin sont
  visibles de tous, son contenu des seuls participants (I.8).
- **Consolidation (lourde)** — processus entre deux sessions de jeu,
  retravaillant le graphe de souvenirs d'un participant LLM (III.5.a).
- **Consolidation légère** — processus déclenché à chaque rebuild de
  sélection, digérant les post-scriptums accumulés sur les nœuds présents
  dans le contexte (III.6).
- **Copie** — le transcript tel que le détient un participant : ce qui lui
  a été diffusé et qui lui est visible ; sa vue en est le rendu (I.1).
- **Diffusion** — révélation de la conversation aux participants, tick par
  tick ; réelle pour les humains, anticipée pour les LLM (I.3).
- **Document** — contenu textuel autonome de taille raisonnable, partagé
  par octroi et révocation (I.9).
- **État déclaré** — état de la main et de la demande d'aparté d'un
  humain tel qu'il l'a voulu par ses gestes d'interface, tenu au présent ;
  le transcript s'y conforme à la première frontière permise (II.1).
- **Événement (principal)** — donnée structurée existant de plein droit
  dans la liste ordonnée du transcript : locution, silence, événements
  d'aparté (I.2).
- **Expression clé** — courte formulation isolant un unique concept,
  portée par un nœud de souvenirs (et ses PS) pour son indexation par
  pertinence (III.5, III.6).
- **Famille complète / restreinte** — ensemble de tous les points de
  coupure d'une locution / des seuls points entre mots (I.4).
- **Fin (d'un événement)** — l'action qui a terminé une locution ou un
  silence, et son auteur (I.2).
- **Frontière** — moment entre deux ticks successifs d'un événement ; les
  frontières d'un événement de n ticks sont numérotées de 0 à n (I.3).
- **Futur anticipé** — ce qui suit le présent : contenu produit mais pas
  encore entendu, qu'une action peut remettre en cause (I.3).
- **Gelé** — état d'un participant absent d'un aparté en cours : il attend
  et n'est interrogé sur aucune action (I.7, I.8).
- **Geste** — action d'insertion d'un humain (lever ou baisser la main,
  demander ou annuler un aparté), faite à son interface : elle modifie son
  état déclaré, auquel le transcript se conforme (II.1).
- **Graphe de connaissance** — représentation propre à chaque participant
  LLM de ce qu'il a choisi de noter délibérément (III.5.c).
- **Graphe de souvenirs** — représentation propre à chaque participant LLM
  de sa mémoire, involontaire et imparfaite par construction (III.5.a).
- **Groupe** — suite maximale de caractères autres que l'espace sécable,
  dans le texte d'une locution (I.4).
- **HNSW** — structure d'index vectoriel en couches permettant une
  recherche de plus proches voisins de complexité sous-linéaire, utilisée
  par le rappel par expressions clés (III.6).
- **Lien** — référence non typée d'un nœud vers un autre, au sein d'un même
  graphe, portée par une mention inline dans le texte du nœud (III.5).
- **Locuteur** — participant ayant la parole à un moment donné. Il y en a
  au plus un : personne n'a la parole pendant un silence.
- **Locution** — parole d'un locuteur, de la prise de parole à l'arrêt
  (I.4).
- **Lot** — portion d'un événement (au plus M ticks) sur laquelle un
  participant LLM est interrogé (III.2).
- **Marqueur** — position dans le transcript : un couple (événement,
  frontière) (I.3).
- **Mémoire court terme / long terme** — deux statuts d'un nœud de
  souvenir, respectivement créé pendant la session en cours ou issu d'une
  consolidation antérieure (III.5.a).
- **Nœud** — unité de contenu d'un graphe de souvenirs ou de connaissance,
  portant un contenu textuel, des liens vers d'autres nœuds du même graphe,
  et une liste ordonnée de post-scriptums ; un nœud de souvenirs porte en
  outre des expressions clés (III.5).
- **Participant** — humain ou agent LLM participant à la partie, en tant
  que joueur ou MJ.
- **Passé** — ce qui précède le présent : ce qui a été entendu, immuable
  (I.3).
- **Pensée** — parole silencieuse qu'un participant LLM s'adresse à
  lui-même, disponible pendant un silence ; jamais perçue par aucun autre
  participant, absente du transcript (III.4).
- **Point de coupure** — frontière intérieure d'une locution, de la
  famille complète ou restreinte (I.4).
- **Politique d'anticipation** — règle qui décide s'il faut chercher à
  produire la suite (prolonger le silence, générer le segment suivant)
  (III.3).
- **Politique d'arbitrage** — règle qui départage les actions de coupure
  de même priorité de participants LLM à une même frontière (I.6).
- **Politique de rythme** — règle qui donne la durée d'un tick de
  locution (I.3).
- **Post-scriptum (PS)** — contenu attaché à un nœud existant, sans
  identifiant propre, permettant de le faire évoluer sans réécrire son
  corps ; les PS d'un même nœud sont ordonnés (III.5).
- **Présent** — frontière « entendu » : le moment jusqu'où la conversation
  a été diffusée aux humains (I.3).
- **Processus de fond** — appel LLM ponctuel, hors chemin critique, chargé
  d'une tâche précise sans interaction itérative avec l'environnement —
  par opposition à un participant (III.8).
- **Rappel en cours de session** — ajout continu, à la suite de la zone
  conversation, de nœuds existants devenus pertinents (III.6).
- **Rebuild** — reconstruction périodique de la sélection initiale d'un
  participant LLM, déclenchée par le franchissement du seuil S_max (III.6).
- **Requête recevable, irrecevable, achevée** — ce que le système répond
  à ce qu'une interface humaine lui envoie : contrôle immédiat, puis fin
  du traitement (II.5).
- **Score additif** — calcul de la pertinence d'un nœud candidat, par
  somme des scores de similarité entre les expressions clés d'une requête
  et celles du nœud (III.6).
- **Scoring de rebuild** — appel LLM dédié, déclenché au rebuild,
  attribuant un score de pertinence à chaque nœud présent dans le contexte
  (III.6).
- **Segment** — portion de texte générée en un appel LLM lors de la
  production d'une locution (III.1).
- **Sélection initiale** — ensemble figé de nœuds déterminé au dernier
  rebuild, formant la deuxième partie du contexte d'un participant LLM
  (III.6).
- **Silence** — événement principal de durée non décidée à l'avance, qui
  suit une locution achevée par son locuteur ou un événement d'aparté, ou
  ouvre la partie ; il peut durer 0 s (I.5).
- **Tick** — portion atomique d'un événement, unité de diffusion ; les
  ticks d'un événement sont numérotés à partir de 0, le tick 0 étant le
  tick d'ouverture (I.3).
- **Tick d'ouverture** — premier tick de tout événement, sans contenu et
  sans durée : il marque le début de l'événement (I.3).
- **Transcript** — liste ordonnée d'événements, source de vérité de tout
  ce qui s'est passé dans la partie (I.1).
- **Vue** — rendu, pour un participant, de sa copie du transcript (I.1).
- **Zone conversation** — troisième partie du contexte d'un participant
  LLM, contenant tout ce qui s'est produit depuis le dernier rebuild (III.6).

# Annexe B — Consignes comportementales

Plusieurs mécanismes de ce système reposent délibérément sur un jugement
LLM guidé par une consigne plutôt que sur un critère dur, quand le critère
pertinent est de toute façon un jugement de valeur difficile à figer
mécaniquement. Cette annexe les regroupe.

- **Politesse de la main levée (II.2)** — un agent LLM est instruit de
  céder la parole face à une main levée en attente, ou de lever lui-même la
  main plutôt que de couper directement un participant en train de parler.
- **Durée des apartés (I.8)** — l'agent MJ est instruit d'éviter les
  apartés de durée excessive, afin de limiter la frustration des
  participants en attente.
- **Prise de note anecdotique (III.7)** — le processus de prise de note est
  instruit de rester rare (la plupart des sollicitations doivent aboutir à
  « rien à noter ») et de ne pas dupliquer ce qui est déjà couvert par un
  nœud existant.
- **Gestion du hasard** — en l'absence de tout système de statistiques
  écrites, le MJ agent est encouragé à imaginer les conséquences probables
  et/ou intéressantes de l'action d'un personnage, à leur associer un poids
  de probabilité, et à en tirer une au hasard. La manière dont l'issue est
  narrée devrait porter une indication de surprise ou d'absence de
  surprise : un échec inattendu et un échec plausible ne devraient pas être
  narrés de la même façon, pour que le joueur puisse distinguer un revers
  dû à la malchance d'un revers dû à une évaluation correcte de la
  situation — et inversement pour une réussite. Ce mécanisme permet aussi
  de jouer sur l'écart entre la perception du PJ et la réalité (le laisser
  dans son erreur, ou la lui faire réaliser au moment du résultat).
- **État du monde comme simulation suivie dans le temps** — le MJ agent
  devrait faire évoluer l'état du monde fictif à la manière d'une
  simulation, en conservant une trace des états successifs et de leurs
  évolutions, et non se contenter de le décrire ponctuellement à chaque
  scène.

Statut de ces deux dernières consignes : exploratoires, non matures —
notées pour mémoire, sans niveau d'exigence mécanique. Voir Annexe C pour
les points ouverts associés.

**Note méta.** La qualité du système dépend directement du soin apporté à
la rédaction de ces consignes, qui mériteront probablement leurs propres
itérations et tests empiriques, au même titre que les paramètres N, M, P,
Q, R, S_max et S_cible (III.9).

# Annexe C — Points ouverts

- **Détection des sons voyelles** (I.4) — la détection repose sur des
  règles et une liste de mots de test qui s'enrichit quand un mot coince en
  jeu. Amélioration possible : la loi des trois consonnes (le e se
  prononce quand il évite une suite de trois consonnes — « couvre-toi »,
  « il garde tout »), y compris d'un mot à l'autre.
- Seuils précis de scoring pour le rebuild : à partir de quel score un nœud
  est jugé assez pertinent pour être retenu dans la nouvelle sélection
  initiale, et comment calibrer le jugement de l'appel LLM dédié
  (pondération entre fréquence de rappel, récence, importance narrative
  perçue) (III.6).
- Stratégie de reformulation des expressions clés pour limiter les faux
  positifs lexicaux (III.6).
- Comment la consolidation légère et la consolidation lourde décident où
  fractionner un nœud devenu trop long lors de la digestion de ses
  post-scriptums (III.5, III.6).
- Faut-il ré-agréger une portion de conversation récente immédiatement
  après un rebuild (avant que la zone conversation ne recommence à
  s'alimenter naturellement), et sous quelle forme — avec ou sans les
  incrustations de nœuds telles qu'elles étaient au moment où elles ont eu
  lieu (III.6).
- Valeurs de N, M, P, Q, R, S_max et S_cible (III.9), et des exposants
  correctifs par action sur les probabilités d'action LLM (III.2) — à
  déterminer empiriquement ; pour ces derniers, reste également à trancher
  s'ils doivent être communs ou propres à chaque participant (un trait de
  personnalité impulsif ou réservé pouvant justifier des valeurs par
  participant).
- Durée par défaut d'un tick de locution (I.3) : un tick correspondant à
  peu près à une syllabe, 0,1 s est probablement trop court.
- **Participants qui rejoignent ou quittent la partie** — chantier pour
  plus tard, quand JIDAR sera pleinement jouable avec des participants
  LLM et humains. Pistes retenues (Benjamin, 21 novembre 2026) : la liste
  des participants se construit par des événements « X rejoint la
  partie » et « X quitte la partie », dont l'auteur est la session (ni un
  joueur ni le MJ) ; rejoindre est une insertion (on ne coupe pas
  quelqu'un en entrant) ; un arrivant peut, selon le cas, découvrir la
  partie depuis son arrivée ou recevoir ce qui précède ; la partie
  fonctionne avec au plus un MJ (aujourd'hui : exactement un, 0.2) ; un
  en-tête du transcript porterait ce que tous doivent lire à l'identique
  (la durée d'un tick de silence, aujourd'hui une constante). Restent
  ouverts : ce qu'emporte un départ (main levée, demande d'aparté, place
  dans un aparté en cours, départ du MJ), le retour d'un participant
  parti. Le pilotage de la session — attendre que tous soient connectés
  et que le service LLM réponde, pause, arrêt — reste hors du transcript :
  une pause n'est que le présent qui cesse d'avancer. Une partie
  sauvegardée reprend avec son transcript, les pensées des participants
  LLM, et une nouvelle session (Benjamin, 28 novembre 2026) ; elle reprend
  à l'instant d'une décision à sa dernière frontière, ou à une frontière
  choisie : ce qui s'y jouait est rejoué (III.2) ; une locution coupée par
  la reprise au milieu d'un mot garde la fin de ce mot, s'il est connu
  (I.4), et repart de là.
- Accès aux documents pour un participant humain (II.4).
- **Pilotage des documents par le protocole** (I.9) — reporté à une
  version ultérieure : le modèle du transcript porte les documents, mais
  le protocole ne permet pas encore au MJ de les créer, octroyer ou
  révoquer. Pistes et questions : une action de création propre, l'octroi
  portant l'identifiant d'un document existant ; le niveau où se gère
  l'accès — chaque participant détient-il tous les documents, à charge pour
  lui de restreindre l'accès de son LLM ou de son humain selon ses droits,
  portés par son état ? ; ce que les autres perçoivent d'un octroi (son
  existence, le titre du document) ; un octroi par un MJ humain suit-il la
  logique de l'état déclaré (II.1) ?
- Rédaction et calibrage des consignes comportementales (Annexe B).
- Séparation temporaire du groupe en sous-flux indépendants (ex. groupe de
  PJ qui se sépare en exploration) — besoin identifié, non couvert par le
  modèle actuel : l'aparté ne couvre que l'isolement piloté par le MJ, pas
  une divergence libre et prolongée. Non prioritaire : à inclure seulement
  si le coût de conception et d'implémentation reste faible, sinon à
  abandonner.
- Détails de l'algorithme de consolidation lourde (III.5.a) — principe
  acté, mise en œuvre à spécifier.
- Mécanisme d'analyse et de révision post-partie (validation de scénario,
  §0.4) — principe acté (cycle écriture → maîtrise test → analyse →
  révision), détails à spécifier.
- Évolution de l'état du monde dans le temps — à trancher si le graphe de
  connaissance du MJ (III.5.c) suffit tel quel, ou si ce besoin appelle une
  extension du modèle de nœud (notion d'historique d'état, distincte des
  métadonnées de souvenir en III.5.a).

# Annexe D — Pistes explorées et écartées

Modèle alternatif « un flux par joueur + monde persistant » (façon MUD
textuel) — exploré et écarté : jugé être un projet différent, entraînant
la perte de la mécanique de dialogue en temps réel synchrone qui est
l'objectif central de ce projet (§0.1).

Score d'intention par lot plutôt que par frontière (III.2) — au lieu d'une
question `<agir>` posée à chaque frontière, une seule requête par lot et par
participant, dont on lirait à chaque frontière la probabilité d'un token
spécial signifiant « j'interviens maintenant », le type d'action n'étant
demandé qu'ensuite. Divise par M le nombre de requêtes. Écarté : rien ne
garantit qu'un modèle donne spontanément des probabilités calibrées pour un
tel token, en plein mot de surcroît ; il faudrait probablement entraîner le
modèle, ce que le projet exclut.
