# Amendements — Spécification v0.12

Ce document enregistre les corrections, précisions et arbitrages apportés à la
spécification v0.12 au cours de l'implémentation de la phase 1 (module
`jidar.transcript`). Chaque amendement référence la section de la spécification
qu'il corrige ou précise. La spécification d'origine reste le texte de base ;
en cas de divergence, c'est cet amendement qui fait foi.

## A.1 — Correction du découpage de « J'aime les chatons » (I.3, I.4)

L'exemple de la section I.3 donne « J'aime les chatons » en 6 ticks
« J|'aime| les| ch|at|ons ». Il est incohérent avec le critère 3 de la famille
complète (coupure avant chaque son voyelle) appliqué au mot « les », dont le e
final est un son (schwa) à part entière.

Découpage corrigé — **7 ticks** :

```
J | 'aime | l | es | ch | at | ons
```

Règles associées, confirmées :

- l'apostrophe s'attache au mot qui suit : « J'aime » se coupe `J|'aime`,
  jamais `J'|aime` ;
- quand la coupure avant un son voyelle suit immédiatement une apostrophe, la
  coupure recule devant l'apostrophe : « et j'aime » se coupe en `et`, ` j`,
  `'aime` — l'apostrophe voyage avec le mot suivant ;
- le critère 3 s'applique à l'intérieur de chaque suite de lettres ; les
  suites non lettres (espaces, ponctuation) servent de limites naturelles.

## A.2 — Coupure au **son** voyelle, et non à la lettre (I.4, critère 3)

Le critère 3 (« avant un son voyelle ») est précisé ainsi : la coupure a lieu
au début du **son** voyelle (noyau de la syllabe), et non au début de la
lettre voyelle. Les consonnes qui ouvrent une syllabe restent collées au tick
précédent.

Exemples de référence :

| Mot | Découpage | Principe |
| --- | --- | --- |
| guépard | `gu|ép|ard` | le u de « gue » ne porte pas de son ; le son démarre à l'accenté |
| paon | `p|aon` | une nasale est un seul son : pas de coupure entre a et on |
| gateau | `g|at|eau` | « eau » est un seul son, coupure devant le e |
| créancier | `cr|é|anc|i|er` | l'accenté est toujours un son à part entière : il ne fusionne jamais avec une nasale suivante |
| les | `l|es` | le e final des mots courts (le, les, mes…) est prononcé |

Implémentation : base de règles **Python pur** dans
`src/jidar/transcript/vowel_sounds.py` (unités reconnues au plus long :
`eau`, `gue`/`gui`, nasales 3 lettres, digrammes à un seul son, u et e
silencieux selon contexte, accents toujours sonores), accompagnée d'un
**corpus de mots de test extensible**
(`tests/test_jidar/test_transcript/test_vowel_sounds.py`, ~50 mots couvrant
e muet, e prononcé, u sonore/silencieux, nasales, diphthongues). Chaque mot
qui coince en jeu s'ajoute au corpus — c'est le contrat d'extensibilité
remplaçant un analyseur phonétique externe.

Les points de coupure sont calculés en **une seule passe** sur le texte
(`cut_points`) : des **points primaires** (ponctuation, espaces sécables
précédés et suivis d'un caractère non espace — « espace » incluant
l'insécable, U+00A0 — valides pour les deux familles) et des
**points secondaires**
(sons voyelles — famille complète uniquement) ; la famille restreinte est
exactement l'ensemble des points primaires.

## A.3 — La pensée n'est pas un événement du transcript (I.2, III.4)

La section I.2 cite `thought` parmi les types d'annotations et la section III.4
décrit la pensée comme un flux « diffusé dans la vue de son auteur ».

Amendement : **la pensée n'est ni un événement principal, ni une annotation
du transcript.** Elle est purement locale au participant LLM qui pense :
générée, lue et oubliée par lui ; elle n'est jamais stockée dans le
transcript et le moteur n'en a aucune connaissance. Le type `thought` est
retiré du catalogue I.2.

Les effets perceptuels décrits en III.4 (compteur de silence figé dans la vue
de l'auteur pendant la pensée, durée perçue par les tiers égale à la somme
comprise le temps de pensée, diffusion d'un token par tick) sont conservés
mais relèvent de l'implémentation du participant LLM (phase 4), pas du
transcript. Le moteur arbitre uniquement sur les événements du transcript.

## A.4 — La vue : projection structurelle + présentation séparée (I.1)

La section I.1 définit une fonction de rendu `render(events, participant) ->
texte` : la vue d'un participant serait recalculée à la volée depuis la liste
d'événements. Ce couplage est abandonné.

Amendement — la vue est un **objet structurel, append-only, propre à chaque
participant** :

1. **Projection** (`src/jidar/transcript/view.py`, `ParticipantView`) :
   le transcript est projeté incrémentalement, événement par événement, dans
   la vue de chaque participant concerné. La vue ne contient que les
   **événements** visibles par son propriétaire ; les annotations ne sont
   pas stockées dans la vue — la présentation les lit vivement sur
   l'événement, filtrées par la visibilité au moment du rendu (A.17 §4). Un
   événement invisible ne produit aucun effet dans la vue ; pour un
   participant absent d'un aparté, seul le marqueur de révélation (niveau
   `event_only` ou `event_and_participants`) est projeté à la fin de
   l'aparté.
2. **Troncature au marqueur du présent** : le marqueur est un couple
   (index d'événement, tick) — comme III.2 — ; tout ce qui suit est coupé
   (`truncate_to`), annotations comprises, conformément à l'effet « Coupe la
   parole » du tableau I.4.
3. **Silence ouvert** : le tick de fin d'un silence est absent tant que le
   silence est ouvert ; la durée écoulée est rendue au tick courant et se fixe
   à la clôture (I.5).

Le **marqueur du présent** (couple index d'événement / tick, cf. III.2) est
exprimé, dans une vue projetée, dans **l'espace de la vue** : l'index est celui
du projeté, pas celui du transcript (les événements invisibles n'occupent pas
de place dans la vue). Le moteur (phase 2) convertit ses marqueurs transcript
vers l'espace de la vue avant toute troncature.

**Rétraction (A.21)** : le marqueur est exprimé dans **l'espace du
transcript** partout — la vue est un préfixe dense du transcript (un slot
par événement, la position est l'index du transcript) et le marqueur du
moteur s'applique à la vue tel quel, sans conversion ; l'obligation de
conversion ci-dessus est rétractée. Le point 1 « la vue ne contient que les
**événements** visibles par son propriétaire » est corrigé : la vue contient
un slot par événement — l'événement visible, `None` s'il est invisible,
l'événement d'un `aside_end` invisible à révélation non nulle.

**Rétraction (A.23, A.24)** : la classe `ParticipantView`
(`src/jidar/transcript/view.py`) est supprimée — la vue est la **réplique** :
une instance du **cœur** du transcript (`TranscriptCore`), sans présent
propre, mise à jour par les opérations du cœur filtrées par le moteur
(A.23) ; la troncature du point 2 est la `delete_after` du cœur, au
marqueur du transcript tel quel.

La **présentation** est une couche séparée et interchangeable
(`src/jidar/transcript/presentation.py`) qui transforme une vue structurelle
en texte (ou en toute autre forme de sortie). Un autre consommateur — par
exemple la construction du prompt d'un participant LLM en phase 4 — fournira
sa propre présentation sans toucher au transcript ni aux vues.

## A.5 — Format texte par défaut (complément de I.1)

Les exemples de la spécification (`[Silence 4.1 s]`, le scénario I.2) sont
retenus comme **cas de base**, à deux corrections près : la tête de locution
unifiée et raccourcie (ex. I.1 `[MJ Alice prend la parole]` →
`[MJ Alice parle]`, exemple I.2 `[Charlie]` → `[Charlie parle]`), et la
demande d'aparté simplifiée. Le format texte par défaut est spécifié par
l'ensemble des gabarits suivants (classe `TextFormat`,
`src/jidar/transcript/presentation.py`) :

| Événement / annotation | Gabarit |
| --- | --- |
| Locution (MJ ou joueur) | `[{name} parle]` |
| Silence | `[Silence {seconds:.1f} s]` |
| Lever la main | `[{name} lève la main]` |
| Baisser la main | `[{name} baisse la main]` |
| Demande d'aparté | `[{name} demande un aparté]` |
| Annulation de demande d'aparté | `[{name} annule sa demande d'aparté]` |
| Début d'aparté | `[Aparté : {names}]` |
| Ajout à l'aparté | `[{name} rejoint l'aparté]` |
| Retrait de l'aparté | `[{name} quitte l'aparté]` |
| Fin d'aparté | `[Fin d'aparté]` |
| Révélation à un absent (événement seul) | `[Un aparté a eu lieu]` |
| Révélation à un absent (avec participants) | `[Un aparté a eu lieu avec : {names}]` |
| Remise de document | `[Le document "{document}" est remis à : {names}]` |
| Retrait de document | `[Le document "{document}" est retiré à : {names}]` |

Conventions de rendu :

- `{name}` est le nom d'affichage : le MJ est toujours préfixé `MJ `
  (ex. `MJ Alice`), y compris dans les listes ;
- `{names}` est la liste des noms d'affichage séparés par `, ` ; un
  **deux-points précède systématiquement une liste de noms** (`Aparté : …`,
  `avec : …`, `remis à : …`) ;
- `{document}` est le titre du document (`metadata["title"]`, sinon son id),
  toujours entouré de guillemets doubles ;
- la demande d'aparté est toujours secrète et toujours adressée au MJ : le
  gabarit ne le précise pas ni ne nomme le destinataire ;
- les événements d'une vue sont assemblés par espaces simples ;
- une locution se rend `en-tête` + espace + corps ; le corps insère le texte
  des annotations au point de coupure après leur tick (A.17 §3), avec une
  espace simple entre chaque segment ;
- `[{name} lève la main]` etc. s'insèrent **dans** la locution en cours, à
  l'offset de l'annotation, sans rompre la locution (tableau I.4).

Cas de base du scénario I.2 (locution de Charlie, demande d'aparté de
Benjamin en plein milieu) :

- vues de Benjamin et d'Alice :
  `[Charlie parle] J'accepte qu'on me bande les yeux [Benjamin demande un aparté] mais pas qu'on me lie les mains.`
- vues de Charlie et de David :
  `[Charlie parle] J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains.`

## A.6 — Pacing en ticks par type d'événement (I.3, I.5)

Rappel de la définition I.3 du tick, précisée par type d'événement :

- **Silence** : ticks de durée égale, paramètre du système, valeur par défaut
  **0,1 s** (`SILENCE_TICK_DURATION`) — un silence de 0,5 s vaut 5 ticks ;
  l'événement porte le tick de début et le tick de fin, absent tant que le
  silence est ouvert, fixé à la clôture (I.5). Le temps écoulé d'un silence
  ouvert se calcule au tick courant et s'affiche en croissant.
- **Locution** : un tick par point de coupure atteint ; la durée de chaque
  tick est fournie par une **politique de pacing interchangeable**
  (`PacingPolicy`, `src/jidar/transcript/pacing.py`) qui reçoit le **texte du
  tick et son index** dans la locution — une politique syllabique peut donc
  fonder la durée sur le contenu, pas seulement sur la position ; la
  politique par défaut (`UniformPacing`) attribue 0,1 s par tick. Le silence
  ne passe pas par la politique : ses ticks ont une durée égale, paramètre du
  système.
- **Événements instantanés** : un tick (I.3).

Le temps du transcript est **totalement dérivé des ticks** : le module
transcript ne lit jamais l'horloge réelle ; c'est le moteur (phase 2) qui
décidera du rythme d'avancement des ticks.

## A.7 — Normalisation hybride (I.4)

La normalisation I.4 (« supprimer les doubles espaces, écrire les nombres et
les symboles en toutes lettres ») est précisée en pipeline :

1. **Règles mécaniques** (déterministes, sans réseau) :
   - suppression des espaces multiples (U+0020) et de bordure ; l'espace insécable (U+00A0) est préservé en interne (il soude les caractères qu'il entoure), retiré aux bordures comme tout espace de bordure ;
   - apostrophes droite/chevron remplacées par `'` ;
   - symboles écrits en toutes lettres selon un **tableau configurable**
     (`DEFAULT_SYMBOL_MAP` : lettres grecques, `€`, `%`, …) ;
   - nombres repérés par expression régulière `\d+(?:[.,]\d+)*` et convertis
     par un **convertisseur interchangeable** (interface `NumberConverter`).
2. **Passage contextuel LLM** (phase 4) : le convertisseur de production
   enverra uniquement les **portées numériques** (avec contexte restreint) à
   un LLM pour une écriture en lettres contextuellement correcte
   (« 1853 » → « mille huit cent cinquante-trois », « 3,5 » → « trois
   virgule cinq »). Un convertisseur factice déterministe
   (`FakeNumberConverter`, chiffre par chiffre) sert aux tests.

Invariant de conception : la partie mécanique vit dans le module
`jidar.transcript`, qui **n'effectue ni appel réseau ni appel LLM**. Le
passage contextuel (phase 4) est une implémentation **externe** de
l'interface `NumberConverter`, branchée par le moteur — pas par le module
transcript. Les tests du module n'ont donc besoin ni de réseau ni de LLM
(`FakeNumberConverter` suffit) et sont entièrement déterministes.

## A.8 — Portée des annotations et champ `content` (I.2)

Une **annotation se rattache à une locution** ou **à un silence** — les
deux cas prévus par I.2. La **position est un index de tick** (A.17 §3) :
le tick k que l'annotation ferme, posé au point de coupure après ce tick
(pour un silence, k dans la durée). Elle n'est pas un champ de l'objet
`Annotation` : c'est la clé de la map `annotations` de l'événement, dérivée par le module du **dernier tick** de l'événement (`len(ticks) - 1`
pour une locution, `duration_ticks - 1` pour un silence) :
`Transcript.add_annotation(type, author, visibility, …)` ne la prend pas en
argument et ne rattache l'annotation qu'au **dernier événement du
transcript** (I.4 : une action invalide tout ce qui suit — le moteur
supprime d'abord le contenu qui suit, A.17 §1).
`Transcript.add_annotation` échoue sur tout autre type d'événement : les
événements instantanés (un tick) n'ont pas de position intérieure à laquelle
rattacher une annotation.

C'est la portée consommée par la présentation par défaut : les annotations
d'une locution s'insèrent dans son texte au point de coupure après leur
tick (I.4, tableau des issues) ; les annotations d'un silence s'affichent
comme des marqueurs à la suite du marqueur `[Silence X.X s]`, conformément à
I.5 (« on insère la balise correspondante après le silence »). Le filtrage
par visibilité des annotations est un passage de la projection à la
présentation (A.4, A.17 §4) : la présentation les lit vivement sur
l'événement, et une annotation n'est affichée que lorsque le présent de la
vue atteint le tick suivant le sien.

Le champ `content` de l'annotation (« un contenu propre le cas échéant »,
I.2) est **conservé** — il fait partie du contrat de données — mais n'est pas
consommé par la présentation par défaut en phase 1. Les données structurées
d'une annotation (ex. `document_id` et `participants` pour un octroi de
document) se portent dans son champ `payload`.

## A.9 — Report de l'arbitrage du backend LLM (Partie III, doc d'inférence)

Le document « Fonctionnement et optimisation de l'inférence LLM (synthèse
Claude AI) » part de l'hypothèse **vLLM** (continuous batching, prefix
caching, intégration LMCache). L'alternative **ninfer + Qwen 3.8** n'est pas
écartée. L'arbitrage est **reporté à la phase 4** (participants LLM) : rien
dans les phases 1 à 3 ne dépend du choix, les interfaces de génération
(`SpeculativeParticipant`, politique de pacing, convertisseur de
nombres) sont conçues pour être branchées sur l'un ou l'autre backend.

## A.10 — Octroi et révocation de documents : des annotations (I.2, I.9)

L'I.9 décrit l'octroi (`document_grant`) et la révocation (`document_revoke`)
d'accès à un document comme des « événements du transcript », mais le
catalogue d'événements principaux de l'I.2 (locution, silence, apartés) ne
les inclut pas. Décision : l'octroi et la révocation sont des **annotations**
(types `AnnotationType.DOCUMENT_GRANT` / `DOCUMENT_REVOKE`), rattachées à
l'événement principal en cours (locution ou silence) au moment de l'action.
Leur `payload` porte `document_id` et `participants` (destinataires) ; la
visibilité de l'annotation détermine qui perçoit le marqueur — un octroi
confidentiel (note I.9) se fait dans un aparté, avec visibilité restreinte
aux participants de l'aparté.

Les documents eux-mêmes restent des objets stockés à part
(`Transcript.add_document`) et référencés par identifiant : ils ne sont pas
dupliqués dans le transcript.

## A.11 — Position dans le transcript : pas d'horodatage absolu stocké (I.1, I.5, III.2)

La position dans le transcript est le **couple (numéro d'événement, tick
dans l'événement)** — le marqueur de III.2, repère opérationnel du système
(vues, troncature, arbitrage). L'adjectif « horodatés » de l'I.1 n'est pas
une horloge globale stockée :

- la liste des événements principaux est **strictement séquentielle** : tout
  ce qui arrive pendant un événement est une annotation rattachée à cet
  événement ; une interruption (locution d'un tiers, aparté — I.4, I.8)
  tranche l'événement en cours, la suite est un nouvel événement ;
- la durée de chaque événement est soit **intrinsèque** au contenu
  (locution : nombre de points de coupure ; événement instantané : un tick),
  soit une **donnée** (le silence : sa durée) ;
- le `start_t` de l'I.5 n'est consommé nulle part : seul le `end_t` l'est,
  et seulement comme durée. Le silence porte donc `duration_ticks` (en ticks),
  **absente tant que le silence est ouvert, fixée à la clôture** — et plus de
  `start_tick`/`end_tick` absolus sur l'événement.

**Rétraction (A.19)** : le tick absolu de début d'événement est désormais
stocké sur l'événement (`start_tick`), invariant par la discipline de pile
— le paragraphe « jamais stockée » ci-dessus est rétracté ; la durée d'un
silence est strictement positive dès la création (règle de l'A.15
rétractée).

Le **tick absolu** d'un instant (somme des durées des événements
précédents) est une quantité **dérivée** : `Transcript.absolute_tick` la
calcule pour les consommateurs qui en ont besoin (moteur, rejouement,
debug). Elle n'est jamais stockée, ce qui empêche tout décalage après une
troncature (I.4) qui modifie le contenu — et la durée — d'une locution.

## A.12 — Production incrémentale des locutions (I.2, III.6)

Les participants produisent leur locution de façon incrémentale (le moteur
diffuse avec un différé), alors que l'I.2 décrit une locution insérée
complète. Décision : le transcript modélise la production incrémentale —
c'est lui qui tient le contenu « produit mais non révélé », en avance sur
le présent.

- `Transcript.add_locution` peut être appelée avec un texte **partiel** ; la
  dernière locution du transcript est ensuite prolongée par
  `Transcript.extend_locution(raw_text)`. L'extension normalise
  et découpe le **chunk seul**, greffé au texte normalisé existant — plus de
  base brute cumulée re-normalisée, plus de numéro coupé entre deux chunks
  (contrat de frontière de mot, A.17 §2) : le convertisseur de nombres
  reçoit le texte normalisé précédent plus le chunk comme contexte.
- Une locution est extensible tant qu'elle est le **dernier événement** du
  transcript (discipline de pile structurelle : pas d'index d'événement
  dans l'API, A.17 §1) — l'arbitrage de gel par position du présent est
  rétracté ; pas d'état « ouverte/fermée » à gérer.
- **Frontière de mot** (A.17 §2, rétractant la « zone de couture ») : les
  chunks sont séparés sur des frontières de mot — un chunk ne se termine
  jamais sur un mot ou un numéro incomplet (le moteur tamponne le mot
  inachevé) — et les coupures d'un mot terminé (suivi d'un espace) sont
  invariantes par extension : seul le chunk reçu est coupé. Conséquence :
  le moteur ne diffuse jamais un mot inachevé ; le différé de diffusion
  (un mot, un-deux mots) est un choix du moteur, la frontière de chunk
  étant toujours une borne de mot stable.
- **Rétracté (A.23, A.24)** : la `ParticipantView` détient une référence sur
  l'événement : elle grandit automatiquement avec l'extension, et son présent
  avance par `ParticipantView.extend_locution` — l'extension du transcript ne
  déplace pas le présent de la vue.

## A.13 — Silences : durée accumulée par extensions, gel structurel (I.1, I.5, III.6)

Le silence est soumis au même principe que la locution (A.12) : il n'est pas
construit en une fois. Son contenu est sa durée, qui s'accumule au fil du
présent :

- `Transcript.add_silence` crée le silence avec une durée initiale
  strictement positive (A.19 rétractant le « durée 0 » de l'A.15) ; le
  moteur l'étend par `Transcript.extend_silence(ticks)` à mesure que le
  présent traverse le silence (incrément strictement positif). Le silence
  est **gelé** quand le présent le dépasse strictement (A.14/A.15) — même
  règle de gel que la locution.
- `close_silence` est **supprimé** : plus de clôture explicite ni de durée
  imposée d'un coup — la durée est la somme des extensions, figée quand le
  présent dépasse strictement le silence (le « fixée à la clôture » de
  l'A.11 devient un gel au présent).
- **Rétracté (A.19)** : un silence sans durée **ne peut précéder aucun
  événement** : les événements anticipés qui le suivraient sont le produit
  d'une simulation qui a dû fixer sa durée pour les positionner (leurs ticks
  absolus en dépendent) — un silence sans durée au milieu de la spéculation
  serait aussi incohérent qu'une locution sans texte. Le silence sans durée
  est donc toujours le dernier événement du transcript (la frontière de
  production) ; la séquence ne peut être prolongée qu'après
  `extend_silence`. Le contrôle « un silence commité a une durée », qui
  vivait au commit (`Transcript.commit_to`), est **supprimé** : l'invariant
  est garanti à l'ajout, un silence sans durée ne peut jamais entrer dans
  le passé (A.15).
- `Transcript.event_tick_count` sur un silence renvoie la durée **accumulée
  à ce jour** : durée en cours pour le silence courant, durée finale pour un
  silence gelé.
- **Rétracté (A.23, A.24)** : « le présent de la vue » et
  `ParticipantView.silence_elapsed_ticks`/`advance_silence` sont supprimés —
  la réplique n'a pas de présent (effet interne du transcript, A.23) : la
  présentation la rend en entier, la durée d'un silence est celle portée par
  l'événement (A.19). La règle de fond est conservée : l'extension du
  transcript ne déplace pas le présent partagé (principe de l'A.12
  conservé).

## A.14 — Le présent comme frontière du transcript : passé, présent, futur anticipé (I.4, III.1, III.2, III.3)

Le transcript n'est pas seulement le registre du passé : c'est l'objet de
données central du moteur, qui porte **passé, présent et futur anticipé**
dans une seule séquence. La frontière est le **présent partagé** — le
marqueur de III.2, qui vit dans le transcript (`Transcript.present`, initial
`(-1, 0)`), avancé par `Transcript.commit_to(marker)` (monotone : le présent
ne recule pas).

Si le présent est à `(événement i, tick t)` :

- le **passé** = les événements avant `i`, entiers, + l'événement `i`
  jusqu'au tick `t` : immuable, alimente prompts et répliques — c'est ce
  préfixe
  commité que l'append-only de III.6 protège ;
- le **futur anticipé** = l'événement `i` à partir du tick `t`, + les
  événements après `i` : la queue non diffusée de l'événement en cours et
  les événements anticipés (III.1, III.3), certains ou non.

L'événement `i` est le seul à chevaucher la frontière ; qu'il soit une
locution ou un silence, c'est un événement d'une certaine durée en ticks,
dont la part future est modifiable. Les opérations de la frontière :

- **append** (`add_event`, `add_locution`, `add_silence`) : ajoute en queue —
  l'événement est commité ou spéculatif selon la position du présent ;
- **extend** (`extend_locution`, `extend_silence`) : grandit le **dernier
  événement** du transcript (discipline de pile structurelle : pas d'index
  d'événement dans la signature, A.17 §1) — l'arbitrage
  « événement non dépassé par le présent » est rétracté : pour intervenir
  sur un événement déjà dépassé, le moteur supprime d'abord le contenu qui
  suit (`delete_after`) ; à la frontière exacte (présent == fin de
  l'événement), l'événement reste extensible : c'est la frontière de
  production, le moteur a diffusé jusqu'à la fin du contenu généré et la
  génération continue (III.1, A.15) ;
- **`delete_after(marker)`** : tronque l'événement contenant le marqueur à
  son tick (texte, coupures, annotations, durée du silence) et supprime les
  événements suivants ; le marqueur doit être au présent ou après. C'est
  l'opération unique qui unifie la troncature d'I.4 (interruption : la queue
  non diffusée est écartée, l'événement reste tronqué) et le jet de la
  spéculation de III.3 (interruption humaine : `delete_after(présent)` — le
  coût du pari raté est purement computationnel, la cohérence du transcript
  n'est jamais mise en jeu) ;
- **`commit_to(marker)`** : avance le présent ; le marqueur doit pointer
  dans le contenu existant (le présent ne dépasse pas la durée accumulée
  d'un silence). La complétude du passé est garantie à l'ajout : un silence
  sans durée est toujours le dernier événement du transcript, il ne peut
  donc jamais être commité sans durée (A.15).

Le **moteur** (phase 2) produit le travail anticipé (génération des
lots/segments, III.2–III.3) et le matérialise dans la zone spéculative du
transcript ; côté participant, l'interface est le protocole
`SpeculativeParticipant` : la réplique re-exécute les opérations du cœur
par `apply(ReplicaOperation)` (append + troncature, A.24), la locution
est générée par segments par `generate()` (III.1), et les interruptions
sont portées par `ask()` (synchrones, sans version — une coupure du
transcript invalide les actions en attente, le moteur les purge à la
coupure, A.23). Chaque participant détient une **réplique** — une
instance
du cœur du transcript (A.24) — que le moteur met à jour par les
opérations du cœur, filtrées par la visibilité et par le présent
(A.23) : la voie humaine ne reçoit que du contenu commité (append-only,
jamais de troncature), la voie LLM reçoit le contenu commité et
spéculatif (append + troncature). **Rétraction** : le contexte d'un
participant LLM n'est plus « construit par le moteur depuis le
transcript » — c'est le rendu de sa réplique, mise à jour en continu par
le protocole (A.23, A.24).

**Couture** : rétracté par l'A.17 §2 — le concept de base brute
disparaît avec la production par chunks à frontière de mot. Après un
`delete_after` sur une locution, le texte tronqué normalisé est la nouvelle
base ; un numéro coupé par la troncature n'est pas reconstitué (la
frontière est choisie par le moteur).

## A.15 — Abandon de la notion de « silence ouvert » (A.13, A.14)

La machine à états « ouvert/fermé » du silence a été abandonnée avec la
suppression de `close_silence` (A.13), mais le vocabulaire « silence ouvert »
et la sémantique `duration_ticks = None` subsistaient. Décision : le silence
est un événement comme un autre, produit incrémentalement comme la locution ;
on ne parle plus de « silence ouvert » (ni de « locution ouverte »).

- `duration_ticks` **démarre à 0** dès la création (`add_silence`) : état
  honnête — le silence a duré 0 tick à ce jour. Plus de valeur nulle.
- **Règle de gel uniforme** (locution comme silence) : un événement est
  gelé quand le présent l'a **strictement dépassé** (position absolue du
  présent > fin de l'événement). À la frontière exacte (présent == fin),
  l'événement **reste extensible** — c'est la frontière de production : le
  moteur a diffusé jusqu'à la fin du contenu généré et la génération
  continue (III.1). La règle précédente (gel à présent == fin pour un
  événement « complet ») figeait un silence dont le présent avait rattrapé
  la durée accumulée et cassait le flux synchrone.
- **Annotation sur silence** : la position est bornée par la durée
  **accumulée** (on ne positionne pas à un instant pas encore arrivé) ;
  plus de borne absente pour un silence « ouvert ».
- **Rétracté (A.23, A.24)** : « `ParticipantView.silence_elapsed_ticks` » et
  le présent de la vue sont supprimés — la réplique n'a pas de présent
  (A.23) : elle porte la part **commitée** du silence (append-only, A.23),
  et la durée ne se fige que structurellement quand un événement succède
  (A.13, A.17).
- **Un silence sans durée est toujours le dernier événement du transcript**
  (la frontière de production) : on n'y ajoute pas d'événement tant qu'il
  n'a pas de durée (`add_event`, `add_locution` refusent) — la simulation
  qui produit les événements suivants a nécessairement fixé sa durée pour
  les positionner (leurs ticks absolus en dépendent). La phrase de l'A.13
  admettant qu'un silence sans durée puisse précéder des événements
  anticipés est rétractée ; le contrôle de durée au commit, devenu inutile,
  est supprimé.
- **Une locution vide est refusée** à l'ajout (`add_locution`) : comme le
  silence, elle aurait une durée nulle — la même incohérence (« locution
  sans durée »).

**Rétraction (A.19)** : la règle du silence sans durée (durée 0 à la
création, refus d'ajouter un événement derrière, refus d'annotation sur un
silence sans durée) est rétractée — la durée est strictement positive dès
la création (`add_silence(ticks)`), comme le texte non vide d'une locution.

## A.16 — Pacing : le contexte local de l'événement remplace l'index isolé (A.6)

La signature `tick_duration(tick, tick_index)` de l'A.6 était dysfonctionnelle :
l'index seul était un paramètre orphelin (une politique ne pouvait ni savoir
si le tick était le dernier de la phrase, ni ce qui le précède ou le suit),
et le texte du tick était passé séparément de l'événement dont il fait partie.

- `PacingPolicy.tick_duration` reçoit **l'index du tick dans la locution et la
  liste complète des ticks de la locution** :
  `tick_duration(tick_index: int, ticks: Sequence[str]) -> float`. Le texte du
  tick se dérive de la liste (`tick = ticks[tick_index]`) — une seule source
  de vérité, sans ambiguïté si deux ticks portent le même texte.
- La liste des ticks **est** le contenu de l'événement (partition du texte de
  la locution) : la politique peut reconstituer la locution par concaténation
  et fonder la durée sur le contexte local — ex. allonger le tick final (fin
  de phrase), pondérer par la ponctuation.
- **Hypothèse d'isolation locale** : la durée d'un tick ne dépend que des
  informations de son propre événement, pas des événements voisins. C'est la
  portée maximale de contexte concédée à la politique ; passer des événements
  voisins ou l'objet `Event` lui-même est écarté — la couche pacing reste
  découplée du modèle.
- Le silence reste exclu de la politique (`SILENCE_TICK_DURATION`, I.3) —
  inchangé.

## A.17 — Discipline de pile, production sans base brute, annotations en ticks (A.12, A.14, A.15)

Trois arbitrages de la phase 1 resserrent les opérations sur la zone
spéculative du transcript. Ils découlent du même principe : **le transcript
ne contient que du contenu normalisé** — pas de texte brut, pas de
représentation intermédiaire — et chaque opération locale ne regarde que le
dernier événement.

### 1. Discipline de pile : les opérations ne touchent que le dernier événement

`extend_locution`, `extend_silence` et `add_annotation` portent
**structurellement** sur le **dernier événement du transcript** : aucune de
ces méthodes ne prend d'index d'événement — opérer sur un événement non
dernier est **inexprimable** dans l'API, pas seulement rejeté. La règle de
gel par position du présent de l'A.14/A.15 est remplacée par cette
discipline : le moteur (phase 2) garantit qu'il n'y a rien derrière
l'événement qu'il veut modifier — pour intervenir sur une locution déjà
dépassée par le présent, il supprime d'abord le contenu qui suit
(`delete_after`), puis agit en bout de transcript. C'est une **obligation
du moteur**, pas du module.

Conséquence : la « zone de production » de l'A.12/A.15 se réduit au dernier
événement. L'extension à la frontière exacte (présent == fin de l'événement)
reste autorisée : c'est la frontière de production, le moteur a diffusé
jusqu'à la fin du contenu généré et la génération continue (III.1, A.15).

### 2. Production incrémentale sans base brute : le chunk, pas la base

L'A.12 décrivait une re-normalisation du texte brut cumulé à chaque
extension (numéro coupé entre deux chunks reconstruit). Amendement : **rien
n'est re-normalisé** — le transcript ne stocke plus de base brute.

- **Contrat de frontière de mot** : le texte brut d'une extension commence
  par un espace (`extend_locution` rejette le contraire). Les chunks sont
  séparés sur des **frontières de mot** : un chunk ne se termine jamais sur
  un mot ou un numéro incomplet — le mot inachevé est tamponné par le moteur
  (phase 2) et émis dans le chunk suivant. Une coupure intra-mot est une
  **fin de locution**, jamais une couture : la famille restreinte de points
  de coupure (frontières de mot, A.2) garantit que le chunk de suite
  commence par un espace.
- **Normalisation du chunk seul** : `extend_locution` normalise le chunk
  (`normalize_chunk`) et le greffe au texte normalisé existant. Le
  convertisseur de nombres reçoit le **texte normalisé précédant le chunk**
  plus le chunk comme contexte — la conversion d'un mot ne dépend que du mot
  et des mots précédents, jamais des mots suivants (qui n'existent pas
  encore en production incrémentale).
- **Coupures invariantes** : les coupures des mots terminés ne changent pas
  ; sont ajoutées (a) la coupure de frontière si le texte précédent se
  termine par une ponctuation — **rétracté par l'A.20** : la coupure finale
  de la base (A.20) couvre ce cas — et (b) les coupures du chunk, décalées
  de la longueur du texte précédent. L'espace de tête du chunk, quand il
  précède une ponctuation, est un point de coupure (I.4, critère 2) dans
  le texte complet — jamais une coupure de la partie (tête de texte) :
  c'est exactement la coupure finale de la base — le single-shot et
  l'incrémental convergent.
- **Troncature** : après `delete_after`, le texte tronqué normalisé est la
  nouvelle base — la phrase de couture de l'A.14 (re-normalisation de la
  base brute) est **rétractée** : plus de base brute, plus de couture.

### 3. Annotations : position en ticks, rattachement au dernier tick

- La **position d'une annotation est un index de tick** (0-based), plus un
  offset de texte : le tick k que l'annotation **ferme**, posé au point de
  coupure après ce tick. Pour un silence, k est l'index du tick dans la
  durée (le dernier tick est k = durée − 1). La position n'est ni un champ
  de l'objet `Annotation` (objet pur : type, auteur, visibilité, contenu,
  payload) ni un argument d'insertion (dérivée du dernier tick, point
  suivant) : c'est la clé du rattachement.
- `Transcript.add_annotation(type, author, visibility, content=None,
  payload=None)` rattache l'annotation **au dernier événement du
  transcript, sur son dernier tick** : pas d'index d'événement ni de
  position en argument — la position est **dérivée** du dernier tick
  (`len(ticks) - 1` pour une locution, `duration_ticks - 1` pour un
  silence) et sert de clé de la map ; un silence sans durée ne peut pas
  porter d'annotation. Une action à un instant invalide tout ce qui suit
  (I.4) — la suite de la locution intègre l'annotation — : le moteur
  supprime donc d'abord le contenu qui suit le tick d'insertion
  (`delete_after`), puis ajoute l'annotation en bout de transcript
  (point 1).
- `Event.annotations` est une **map ordonnée position -> annotations** :
  les clés (ticks) sont strictement croissantes à l'insertion (l'insertion
  ne se fait que sur le dernier tick), le dictionnaire est ordonné par
  position sans tri. **Aucune borne** au nombre d'annotations par position :
  deux mains levées simultanées, visibles par tous, sont légitimes —
  l'arbitrage des actions concurrentes est un point du moteur (point 1).
- **Troncature** : une annotation est conservée si et seulement si son tick
  k est strictement inférieur au nombre de ticks gardés — l'annotation posée
  sur le tick de coupure est conservée (comportement `offset <= boundary`
  de l'A.8 inchangé), l'annotation du tick coupé est jetée.
- **Affichage** : l'annotation apparaît quand k + 1 ticks ont été diffusés
  (présent strictement après son tick) ; pour un silence, quand la durée
  écoulée la dépasse. À position égale, les annotations s'affichent par
  ordre d'auteur.

### 4. Répliques : contenu filtré par le moteur, annotations lues vivement

- **Rétracté (A.23, A.24)** : la « vue » devient la **réplique** — une
  instance du cœur du transcript (A.24), sans présent propre : le présent
  est un effet interne du transcript qui décide ce que le moteur diffuse
  (A.23). La voie humaine ne reçoit que du contenu **commité**
  (append-only, jamais de troncature) ; la voie LLM reçoit le contenu
  commité et spéculatif (append + troncature). Le **contexte d'un
  participant LLM** (construction de prompt) est le rendu de sa réplique —
  plus « construit par le moteur depuis le transcript » (III.2–III.3). Le
  filtrage par visibilité est fait par le **moteur** avant d'appeler les
  participants : événement porté → opération d'ajout, sinon `skip_event`
  (slot vide).
- La réplique ne stocke pas de **snapshot d'annotations** : la
  présentation lit la map vivante de l'événement, filtrée par la visibilité
  du participant **au moment du rendu** (A.4 : le filtrage par visibilité
  est un passage de la projection à la présentation). L'annotation
  apparaît dès que la réplique la porte (opération du moteur). La mise à
  jour de la réplique reste append-only à la queue (KV cache, III.6) ; la
  troncature est la `delete_after` du cœur, au marqueur du transcript tel
  quel (III.2, A.24).
- **Rétracté (A.24)** : la réplique n'a plus de présent — le « présent de
  la vue au tick 0 du projeté » (fail-closed), `apply_event`,
  `extend_locution`/`advance_silence` du présent de la vue et `truncate_to`
  disparaissent. La réplique est **totalement rendable** : la
  présentation lit la réplique entière ; `locution_text_up_to` et
  `silence_elapsed_ticks` sont supprimés.

## A.18 — Structure des ticks : pas de tick espace, unité « oe » (I.4, critère 3)

Deux corrections à la structure des ticks de la famille complète, issues du
constat qu'**un tick est une unité de parole** — jamais un espace seul, et
jamais un tick qui finit par un espace :

1. **La coupure de son voyelle en début de mot est supprimée** (critère 3
   de I.4, après le recul d'apostrophe de l'A.1) : si le caractère
   immédiatement précédant le son est un espace, la coupure se fait
   **après** cet espace, pas avant la lettre. Points primaires inchangés —
   l'espace sécable précédé et suivi d'un caractère non espace (« espace »
   incluant l'insécable, U+00A0) reste le point de coupure de la famille
   restreinte. Avant, « aime oeil » produisait `aime | (espace seul) | o |
   eil` : un tick composé d'un espace seul, et la couture de l'A.17 (§2 :
   « base finissant par un espace » dans `extend_locution`) n'était que la
   conséquence de ce tick. Maintenant : `aime | oe | il` — les ticks sont
   `aime`, ` oe`, `il` (l'espace de tête est porté par le tick suivant).
   Conséquence : un
   texte tronqué (`delete_after`) ne finit **jamais** par un espace — le
   cas particulier « base finissant par un espace » est retiré de
   `extend_locution` : structurellement impossible.
2. **L'unité « oe » = un son /œ/** (digramme des mots écrits avec o + e :
   oeil, oeuf, choeur — la ligature œ se plie en « o » et passe par le
   digramme « ou » : cœur -> cour) : « oeil » se coupe `oe | il` (avant :
   `o | eil` — l'« e » avalé par la diphthongue « ei », la lettre o comptée
   pour un son à part). L'entrée morte « œu » de la table des digrammes est
   retirée : le pliage NFD ne produit jamais « œu ». « oui » est inchangé
   (`ou | i`).

Valeurs de référence : `ticks("aime oeil", FULL) == ["aime", " oe", "il"]`
(coupures 4 et 7), `ticks("aime oeil", RESTRICTED) == ["aime", " oeil"]` ;
« J'aime les chatons » inchangé (7 ticks) ; corpus : `oeil` → `oe|il`,
`oeuf` → un son, `choeur` → `ch|oeur`.

## A.19 — L'événement porte sa durée et sa position (I.1, I.5, A.11, A.13, A.15)

Deux champs sont désormais **stockés** sur `Event`, et invariants :

- **`start_tick`** : le tick absolu de début de l'événement. L'A.11
  déclarait la quantité « jamais stockée » — **rétracté textuellement** :
  sous la discipline de pile (A.17), elle est stockée à l'insertion en
  **O(1)** — `start = start + durée de l'événement précédent` (0 si
  premier) — et ne bouge jamais : toute mutation ne touche que le dernier
  événement (extension, ajout) ou tronque un événement et supprime la suite
  (`delete_after` : les positions des événements restants ne changent
  pas). `Transcript.absolute_tick(i)` renvoie `events[i].start_tick` —
  O(1), API publique conservée.
- **`duration_ticks`** : **unifié** en `int` pour tous les types —
  locution : nombre de ticks (= `len(cuts)` — les cuts sont les bornes des
  ticks fermés, A.20), silence : la durée donnée, événement instantané : 1,
  slot SKIP de la réplique : 0 (A.24).
  `Transcript.event_tick_count` renvoie la durée stockée (O(1), plus de
  matérialisation des ticks).

**La durée d'un silence est strictement positive dès la création** :
`add_silence(ticks)` exige une durée initiale strictement positive
(0/négatif rejetés) ; `add_event` refuse `EventType.SILENCE` (les silences
passent par `add_silence`, comme les locutions par `add_locution`). La
**règle de l'A.15 du silence sans durée est rétractée** : l'état « durée 0
dès la création », le rejet « on n'ajoute pas d'événement après un silence
sans durée » et le rejet « un silence sans durée ne peut pas porter
d'annotation » disparaissent — l'invariant **`duration_ticks ≥ 1` sur tout
événement** est garanti à la création, comme le texte non vide d'une
locution — le slot SKIP de la réplique (A.24) en est l'exception
documentée : il n'est pas un contenu de partie, sa durée est 0. La
troncature d'un silence garde une durée ≥ 1 (tick 0 supprime
l'événement entier).

**Ordre lexicographique des marqueurs** : `Marker` porte un ordre total
lexicographique sur `(event_index, tick)` (`@total_ordering`).
`commit_to` et `delete_after` contrôlent la monotonie par comparaison
lexicographique (`marker < present`) ; `Transcript._absolute` est
**supprimé**. Sémantique : chaque événement ayant une durée d'au moins
zéro tick — le slot SKIP (A.24) étant le cas d'égalité de frontière
documenté, même famille que la « face précédente » — une position
strictement avant (lexicographiquement) n'a jamais un tick absolu
supérieur au présent — le présent ne recule jamais. Le seul cas de tick
absolu égal est la **ré-expression du présent en arrière de la même
frontière** (la face précédente de l'instant) : elle est rejetée.

Code supprimé : `Transcript._absolute`, `Transcript._reject_append_after_zero_silence`,
le contrôle `position < 0` de `add_annotation`, la branche « base finissant
par un espace » de `extend_locution` (A.18), le `or 0` de `extend_silence`.

## A.20 — Les cuts : bornes des ticks fermés (I.4, A.17, A.19)

`Event.cuts` porte désormais **les bornes des ticks fermés**, pas seulement
les points de coupure internes du texte : la **dernière coupure est la fin
du texte** (`cuts[-1] == len(text)`, invariant maintenu par `add_locution`,
`extend_locution` et la troncature). La motivation : `extend_locution` ne
modifie jamais les ticks existants (frontière de mot, pas de
re-normalisation, A.17) — le dernier tick d'une locution partielle est donc
déjà entier et ne sera pas remis en cause ; la coupure finale rend cela
explicite et vérifiable.

- **Convention des bornes** : chaque coupure est la **fin d'un tick** —
  autant de coupures que de ticks — et la liste ne commence **jamais** par
  0 (`cuts[0] >= 1` pour `add_locution` comme pour `extend_locution`) :
  une coupure à 0 serait un tick vide. Les coupures d'une partie
  (`extend_locution`) sont strictement positives dans l'espace de tête de la
  partie : sa borne de tête n'est pas une coupure de la partie, c'est la
  coupure finale de la base qui la couvre et qui devient coupure interne de
  la locution finale (A.17 §2).
- Les ticks de la locution sont les segments entre bornes consécutives
  `[0, *cuts]` (plus de borne implicite `len(text)` dans les calculs) ;
  `duration_ticks == len(cuts)` (plus de `+ 1` implicite).
- **Position d'annotation** (A.17 §3) : l'annotation qui ferme le tick k est
  posée **à** `cuts[k]` — pour le dernier tick d'une locution, la borne
  droite est littéralement `cuts[-1]` (avant : borne implicite, fin du
  texte). La sémantique (position = index de tick 0-based) est inchangée.
- **Troncature** : `cuts[:tick]` et `text[:cuts[tick-1]]` — la branche
  « tick au-delà des coupures internes » disparaît.
- **`extend_locution`** : la coupure finale existante (au point de couture)
  couvre le cas « texte précédent se termine par une ponctuation » — le cas
  particulier **(a)** de l'A.17 §2 (« coupures invariantes ») est
  **rétracté** : seules les coupures du chunk strictement après l'ancienne
  coupure finale y sont ajoutées, puis la nouvelle coupure finale. Dans le
  texte complet, l'espace de tête du chunk est un point de coupure
  (I.4, critère 2) — jamais une coupure de la partie (tête de texte) :
  c'est la coupure finale de la base qui le porte, à la position même où
  le single-shot émet sa coupure — l'incrémental et le single-shot
  produisent des coupures identiques (invariance de chunking, A.12).
- `cut_points()` (I.4) est **inchangé** : il ne produit que des coupures
  internes (0 < position < len) ; la borne finale est un concept du modèle
  `Event`, pas un point de coupure du texte.

## A.21 — La vue : transcript local du participant, un seul espace d'indices (I.1, I.4, I.8, A.4)

**Rétracté (A.23, A.24)** : la « vue » (`ParticipantView`) — classe
dédiée, présent propre, `apply_event`, `extend_locution`/`advance_silence`,
`truncate_to`, `is_visible` — est supprimée. Le transcript local du
participant est désormais une **réplique** : une instance du **cœur du
transcript** (`TranscriptCore`) — la structure et les opérations
d'ajout/suppression, sans présent, sans validation, sans logique de
visibilité. Le filtrage est fait par le **moteur** avant d'appeler les
participants : l'événement visible (ou l'`ASIDE_END` invisible à
révélation non nulle — le marqueur de révélation est porté par toutes les
répliques, I.8) est transmis par l'opération d'ajout correspondante,
sinon le slot est réservé vide (`skip_event`). Le présent est un effet
interne du transcript (A.23) : il décide ce que le moteur diffuse, il ne
se diffuse pas. Se conservent de l'A.21 : la **densité** — un slot par
événement du transcript, la position est l'index du transcript — et
l'**espace d'indices unique** : le marqueur du transcript (III.2)
s'applique à la réplique tel quel, sans conversion. Voir A.24.

## A.22 — L'événement porte l'état du jeu, le transcript valide les actions (I.7, I.8, I.9, A.17)

L'I.7 déclare que l'état « est déduit de la succession de ces événements »
et interdit de lever une main déjà levée ou de baisser une main baissée. Le
transcript rend désormais cette déduction explicite et contraignante :
chaque événement porte l'état à son début, et chaque action est validée
contre l'état courant. L'état stocké est la **mémoïsation** de la déduction,
prouvablement égale à l'état replié sur la séquence des événements — la
validation garantit la cohérence, la discipline de pile (A.17) garantit que
le préfixe gardé n'est jamais réécrit.

1. **Snapshot `GameState`** (`src/jidar/transcript/model/entities.py`) : un seul
   objet immuable — `hands_raised` (mains levées), `aside_requests`
   (demandes d'aparté en attente), `aside` (aparté en cours, ses
   participants), `documents` (accès, paires identifiant de document /
   participant, I.9). L'axe locution — silence / un autre parle / je parle
   (I.7) — n'est pas stocké : il est structurel, porté par le dernier
   événement du transcript. `INITIAL_STATE` est l'état vide.
2. **État au début de l'événement** : nouveau champ `Event.state` — la
   `GameState` à l'instant où l'événement démarre. Calculé **une fois, à
   l'insertion, en O(1)** (à partir de l'état courant) et invariable
   ensuite : la discipline de pile (A.17) n'écrit qu'au dernier événement ou
   tronque la suite, donc le snapshot d'un événement gardé n'est jamais
   réécrit. Le premier événement porte `INITIAL_STATE` ; le snapshot de
   l'événement i+1 est l'état après les effets complets de l'événement i —
   son effet propre (apartés) puis ses annotations à l'ordre des ticks. Les
   annotations ajoutées à un événement ne modifient pas son snapshot (état
   de début). **Affiné par l'A.25** : le snapshot est posé par le **cœur**
   (`TranscriptCore`) depuis son état courant — plus de paramètre `state`
   fourni par la couche.
3. **État courant** : `Transcript.state` — l'état après le dernier
   événement et ses annotations, l'état auquel la prochaine action s'exerce.
   Maintenu en O(1) à chaque opération : `add_event` / `add_locution` /
   `add_silence` (snapshot, puis effet propre de l'événement),
   `add_annotation` (effet de l'annotation), `delete_after` (**rollback en
   O(1)** : les snapshots du préfixe gardé sont invariants — l'état courant
   est replié une fois, depuis le snapshot du dernier événement gardé dont
   les annotations sont déjà filtrées par la troncature). Une action jetée
   par la coupure perd son effet : la main redevient levable (I.4 : une
   coupure invalide tout ce qui suit). **Affiné par l'A.25** : cet état est
   porté par le **cœur** (`TranscriptCore.state`) — l'algorithme (effets en
   O(1), rollback en O(1) à la troncature) est inchangé, déporté dans le
   cœur : le transcript moteur et chaque réplique le maintiennent chacun
   sur la séquence qu'ils portent.
4. **Validation** : le transcript refuse les actions qui contredisent
   l'état courant (`ValueError` explicite). L'arbitrage des actions
   concurrentes (I.6) reste un point du moteur — le transcript valide
   l'impossible, pas le concurrent :
   - **Mains** (I.7) : jamais lever une main déjà levée, jamais baisser une
     main baissée ;
   - **Demandes d'aparté** (I.7) : joueur uniquement, une demande en
     attente par joueur, l'annulation suppose une demande en attente. Le
     déclenchement de l'aparté ne consomme pas la demande — seule
     l'annulation (explicite) la lève ;
   - **Apartés** (I.8) : pas d'imbriquement ; le payload `participants`
     d'un `ASIDE_START` est présent, non vide, sans doublon, connu et
     **inclut le MJ** (il pilote l'aparté) ; l'ajout suppose un aparté en
     cours et un participant connu non membre ; le retrait suppose un
     aparté en cours, un participant connu membre, **non le MJ** (il ne
     peut pas se retirer de l'aparté qu'il pilote) ; `ASIDE_END` suppose un
     aparté en cours. Le payload `reveal_participants` d'un `ASIDE_END`
     n'est pas validé (il exigerait l'historique de la composition de
     l'aparté — point du moteur, phase 2).
   - **Documents** (I.9) : les destinataires d'un octroi ou d'une révocation
     sont présents, non vides et connus ; pas d'octroi en double, la
     révocation suppose l'accès.
5. **État du monde et visibilité** : l'état stocké est l'état **du monde**
   (omniscient) — une demande d'aparté secrète (visibilité {MJ, demandeur},
   I.7) et une main levée à visibilité restreinte mettent à jour l'état
   quand même. La visibilité est filtrée **à la consommation**
   (présentation, construction de prompt — phase 2/4) : la réplique (A.24)
   et la présentation par défaut (A.5) sont inchangées par cet amendement —
   pas de nouvelle API sur le cœur, pas de gabarit d'état. Les hôtes de la
   phase 2 reçoivent l'état par les événements eux-mêmes (isomorphisme
   A.14, A.23) : le `APPEND` porte `event.state` sans câblage
   supplémentaire.
6. **Correction de la démo** : la section 8 de la démo baissait la main de
   Benjamin, qui ne l'avait jamais levée — violation directe de l'I.7 que
   l'ancien transcript acceptait. L'annotation concerne désormais David, qui
   a levé la main en section 4 ; la sortie est inchangée (l'annotation est
   jetée par la coupure avant tout affichage).

## A.23 — Protocole d'échange moteur / participants (I.3, I.4, I.7, III.2, III.3, A.14, A.21)

Le moteur est l'unique écrivain du transcript (A.14) et échange avec les
participants dans les deux sens. L'échange suit un **protocole uniforme**
(projection filtrée) : les mêmes opérations pour tous les participants,
filtrées par la visibilité et par le présent. Le présent n'est pas une
opération moteur→participant : c'est un effet interne au transcript qui
décide ce que le moteur diffuse à qui.

**Principes.**

1. **Le présent = la frontière « entendu ».** Le présent est calé sur la
   diffusion aux participants humains : le moteur l'avance tick par tick au
   rythme où il diffuse aux humains (PacingPolicy, A.6). Le transcript = ce
   que les humains ont entendu (commité) + ce qui est anticipé (spéculatif).
2. **Le transcript est append-only à la queue.** Toute modification à un
   tick T (quelle que soit sa source — humain, LLM, moteur) tronque
   nécessairement tout ce qui suit T, pour le transcript et pour les
   participants LLM. Ça découle du fait que le transcript ne peut être
   modifié qu'à sa queue : modifier quelque chose à un tick T antérieur à la
   queue revient à troncaturer à T puis ré-ajouter. Si la modification est à
   la queue, c'est un simple append.
3. **Deux voies, une frontière.** Voie humaine (temps réel, le présent
   avance à la diffusion) / voie LLM (anticipation, les LLM reçoivent tout
   dès l'ajout, par blocs). Le présent sépare le « entendu » du « anticipé ».
4. **Asymétrie d'information et intégrité causale.** Les LLM ont un
   privilège sur la locution humaine en cours (ils la reçoivent entière dès
   l'ajout). L'intégrité causale — agir sur un tick sans dépendre des ticks
   suivants — est la responsabilité du LLM, pas du moteur : le moteur
   fournit l'information, le LLM agit « comme au moment T ».
5. **Troncature au changement d'orateur / à l'action.** Prendre la parole
   (humain ou LLM), lever la main (humain), etc. sont des modifications à un
   tick → ils tronquent tout ce qui suit. Prolonger la même locution est un
   simple append.
6. **La fin non-entendue d'une locution humaine est jetée** lors d'un
   changement d'orateur : conséquence UX nécessaire (couper la parole pour
   éviter un spoil).
7. **Silence** : paramètre du moteur (ex. 10 ticks), prolongé de la même
   durée en l'absence d'interruption.
8. **Arbitrage** : plusieurs LLM au même tick → le moteur arbitre
   (aléatoire, priorité MJ, dernier orateur, …), conformément à l'invariant
   I.6.

**Protocole (quatre directions).** Les noms de messages sont en anglais
(raffinement de phase 2 documenté : cohérence avec la voie LLM — le
catalogue I.7/I.8 y est suivi, à 4 valeurs près : `request_aside`,
`cancel_aside_request`, `aside_add`, `aside_remove` sont les noms de
filage des actions `aside_request`, `aside_request_cancel`,
`aside_add_participant`, `aside_remove_participant` de l'I.7/I.8) ; le
`ReactiveParticipantRelay` est le canal unique moteur ↔
participant humain. Les deux voies portent le **même catalogue
d'actions** participant → moteur (les actions interruptives de l'I.7 et
du pilotage d'un aparté de l'I.8 — `take_floor`, `raise_hand`,
`lower_hand`, `request_aside`, `cancel_aside_request`, `aside_start`,
`aside_end`, `aside_add`, `aside_remove`), porté par un unique type
partagé (`ParticipantActionKind`, raffinement de phase 2 documenté) :
la voie humaine y ajoute le canal texte (`locution`, `stop_speaking`) —
le catalogue y est porté par le message `action` (l'espèce est le champ
`kind` de l'action, pas un membre de l'enum de voie) — et la voie LLM
n'y ajoute rien : le texte LLM passe par la génération par segments
(III.1), pas par ce catalogue.

- **Moteur → LLM** : les opérations du cœur par blocs (miroir, dès
  l'ajout — commité et spéculatif, A.24), `truncate(marqueur)`,
  `ask(événement, ticks[a,b[))` (« veux-tu agir ? », synchrone),
  `generate()` (« que veux-tu dire ? »).
- **LLM → Moteur** : `action(tick, type)` ou « ne pas agir » (la réponse
  est immédiate — le `type` couvre le catalogue complet,
  `cancel_aside_request` inclus) ; toute coupure du transcript depuis la
  question invalide les actions en attente, le moteur les purge à la
  coupure (A.23), `locution(segment, final)` (la génération par segments,
  III.1).
- **Moteur → Humain** : les opérations du cœur commitées (miroir,
  tick par tick ou par lots ; **append-only, jamais de `truncate`**), et
  le signal `HAS_FLOOR` (« tu as la parole »).
- **Humain → Moteur** : trois espèces de messages (miroir de la voie
  moteur) : `locution(texte)` (le drapeau de fin est retiré : la fin de
  parole est un message explicite), `stop_speaking` (message sans
  donnée), et `action` portant le catalogue partagé (`take_floor`,
  `raise_hand`, `lower_hand`, `request_aside`,
  `cancel_aside_request`) et le pilotage d'un aparté par un MJ humain
  (un participant humain peut être le MJ) : `aside_start(participants)`,
  `aside_end(reveal_level)`, `aside_add(participant)`,
  `aside_remove(participant)` — mêmes payloads que l'action LLM (I.8),
  validés contre l'état du présent (I.7).

**Asymétries.**

1. **Prendre la parole** : le LLM le *propose* à un tick futur (zone
   d'anticipation, réponse synchrone) ; l'humain le fait *immédiatement*
   au présent — l'initiative est humaine, sans `ask` : le moteur valide
   contre son propre état au présent (I.7), sans être obligé de l'accepter.
2. **`truncate`** : reçu par les LLM, jamais par les humains (append-only).
3. **Le contenu** : le moteur ne « demande pas » de texte à l'humain (pas
   de `generate()` vers l'humain) — il signale `HAS_FLOOR` et l'humain
   émet quand il est prêt ; la fin de parole est un message explicite
   (`stop_speaking`), pas un attribut du dernier chunk.

**Actions obsolètes.** Une action LLM en attente dans le moteur (réponse
d'un `ask`, non encore matérialisée) est invalidée par toute coupure du
transcript : le moteur la purge à la coupure (jeté avec motif, A.23) — le
versionnage de réponse est retiré (phase 2 : `ask` est synchrone, comme
`generate` ; l'asynchronat réel — latence réseau — sera introduit en
phase 4a, uniformément pour `generate` et `ask`).

L'exemple détaillé est dans « Exemple d'échange moteur-participants.md ».

## A.24 — Le scindage du transcript : le cœur, la couche moteur et la réplique (I.1, I.2, I.8, A.14, A.17, A.21, A.22, A.23)

Le transcript est scindé en deux couches, et la réplique d'un participant
est une instance pure de la première :

- le **cœur** (`TranscriptCore`) : la structure — le répertoire des
  participants, les slots denses des événements (un slot par événement,
  **la position est l'index du transcript** ; la réplique porte un slot
  `SKIP` par événement non diffusé : durée 0, aucune donnée de
  l'événement non porté, l'état perçu du préfixe snapshoté à l'insertion,
  A.25), les documents — et les opérations de données : ajout en
  queue (`add_event`, `add_locution`, `add_silence`, `add_annotation`,
  `add_document`), extension du dernier événement (`extend_locution`,
  `extend_silence`), troncature (`delete_after`), réservation d'un slot
  SKIP (`skip_event`). Les opérations de locution reçoivent le
  **contenu canonique** — le texte normalisé et les bornes des ticks
  fermés (A.17, A.20) : la normalisation et le découpage en ticks sont la
  responsabilité de la couche qui reçoit le texte brut (le moteur), le
  cœur ne recalcule rien. **Rétracté (A.25)** : « les opérations d'ajout
  reçoivent l'état du jeu en paramètre (`state`) » — l'état est porté par
  le cœur lui-même, chaque événement le snapshot à son insertion (A.25). Le
  cœur ne porte **ni présent, ni validation** (il porte l'état de ses
  événements depuis l'A.25) : il est partagé par le transcript moteur et
  les répliques ;
- la **couche moteur** (`Transcript`) : le cœur + le convertisseur de
  nombres (I.3) + le présent partagé (`present`, `commit_to`, A.14) + la
  validation des actions contre l'état (A.22, A.25) + la monotonie du
  commit (A.19) + le refus de supprimer du contenu commité
  (`delete_after`) + le filtrage des événements par participant
  (`projects_to`) — elle normalise le texte brut et calcule les bornes des
  ticks (A.17, A.20) avant d'appeler le cœur. L'API publique du
  `Transcript` est inchangée à une exception : `extend_locution` renvoie
  désormais la partie canonique `(texte, coupures)` — le contenu exact que
  le moteur diffuse aux répliques (A.24). Les coupures de la partie sont
  strictement positives dans l'espace de tête de la partie (convention des
  bornes, A.20) : la borne de tête est la coupure finale de la base, pas une
  coupure de la partie.

La **réplique** d'un participant est une **instance du cœur** — la classe
`ParticipantView` de l'A.21 est supprimée (rétracté) :

1. **Dense** : un slot par événement du transcript — l'événement s'il est
   porté, un slot `SKIP` sinon (événement `EventType.SKIP` de durée 0 :
   aucune donnée de l'événement non porté, l'état perçu du préfixe
   snapshoté à l'insertion, A.25) ; la position est l'index du transcript,
   le marqueur de troncature du transcript (III.2) s'applique **tel quel**,
   sans conversion (un marqueur au-delà de la queue de la réplique la
   laisse inchangée : la réplique est entièrement avant la coupure).
2. **Autonome** : la réplique est une copie locale — ses événements sont
   des objets indépendants de ceux du transcript moteur (le moteur
   transmet les opérations, pas les objets) ; elle ne référence jamais le
   transcript moteur. L'opération porte le **contenu canonique** (texte
   normalisé, bornes des ticks fermés — A.17, A.20) : la réplique
   re-exécute l'opération sur son cœur tel quel, sans recalcul.
3. **Sans présent, sans visibilité** : la réplique ne porte ni présent
   (effet interne du transcript, A.23), ni identification de
   participant, ni `is_visible` — le **moteur filtre avant d'appeler les
   participants** : pour chaque événement, la réplique reçoit
   l'opération d'ajout si elle le porte (événement visible, ou `ASIDE_END`
   invisible à révélation non nulle — le marqueur de révélation est porté
   par toutes les répliques, I.8), sinon `skip_event` (slot SKIP) ;
   l'annotation est transmise si elle est visible du participant.
4. **Mise à jour par les opérations du cœur** : la voie humaine reçoit le
   contenu commité (append-only, jamais de troncature), la voie LLM le
   contenu commité et spéculatif (append + `delete_after`) (A.23). Après
   une coupure, la part commitée d'un événement tronqué est diffusée aux
   répliques qui ne le portaient pas — append en queue, texte tronqué
   comme base (A.14). Le **contexte d'un participant LLM est le rendu de
   sa réplique** — rétracte le « contexte construit par le moteur depuis
   le transcript » (A.14, A.17 §4).
5. **Totalement rendable** : la présentation lit la réplique entière
   (format A.5 inchangé) — plus de coupe au présent de la vue :
   `locution_text_up_to` et `silence_elapsed_ticks` sont supprimés
   (A.17 §4, A.21 rétractés).

La position absolue des événements de la réplique (`start_tick`, A.19)
suit la ligne de temps de la réplique elle-même — la somme des durées des
événements portés : un slot SKIP ne porte aucune durée ; le
positionnement absolu du monde est un point du transcript moteur.

## A.25 — L'état porté par le cœur (I.7, A.14, A.22, A.24)

L'état du jeu n'est plus porté par la couche moteur : le **cœur**
(`TranscriptCore`) en est le porteur — chaque instance calcule l'état des
événements qu'elle porte, et le paramètre `state` des opérations d'ajout
de l'A.24 est **rétracté** :

1. **Le cœur porte l'état de ses événements** : `TranscriptCore.state` —
   l'état après le dernier événement porté et ses annotations, maintenu en
   O(1) à chaque opération (effet propre des apartés, effet de
   l'annotation, **rollback en O(1)** à la troncature depuis le dernier
   **slot** gardé). **Rétracté** : « les slots vides ne portent pas
   d'état, A.24 » — le slot SKIP snapshot l'état perçu du préfixe à son
   insertion (même mécanisme que les événements portés) : un slot gardé à
   la queue porte l'état replié, et le rollback s'en déduit en O(1).
   L'algorithme est celui de l'A.22 (mémoïsation de la déduction
   de l'I.7) ; seul le porteur change. Chaque événement snapshot **l'état
   du cœur** à son insertion — la discipline de pile (A.17) garantit
   l'invariance du snapshot ensuite.
2. **L'état de la réplique est l'état perçu** : la réplique ne porte que
   le contenu diffusé par le moteur (A.23, A.24) — sa voie humaine
   (append-only, contenu commité) porte l'état au présent partagé (A.14),
   sa voie LLM (append + troncature) porte l'état commité **et
   spéculatif**, replié par la `delete_after` de la réplique quand le pari
   est raté (III.3). Les annotations non visibles ne sont pas portées par
   la réplique : leur effet n'entre pas dans son état.
3. **Le participant lit son propre état** : un participant qui se demande
   s'il peut agir (lever sa main, I.7) lit l'état de sa réplique — la
   réplique est autonome (A.24), la réponse ne dépend d'aucun appel au
   moteur. Le moteur reste l'unique écrivain et valide chaque action
   contre son propre état — l'état **du monde** (omniscient, A.22) : le
   transcript moteur porte tous ses événements, son état est entier.
4. **La validation ne change pas** : elle s'exerce sur l'état du moteur
   (A.22) ; la réplique ne valide pas — le moteur a validé avant de
   diffuser.
