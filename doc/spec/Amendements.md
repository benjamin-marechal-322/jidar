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
(`cut_points`) : des **points primaires** (ponctuation, espaces précédant
un mot — valides pour les deux familles) et des **points secondaires**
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
   événements et annotations visibles par son propriétaire. Un événement
   invisible ne produit aucun effet dans la vue ; pour un participant absent
   d'un aparté, seul le marqueur de révélation (niveau `event_only` ou
   `event_and_participants`) est projeté à la fin de l'aparté.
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
  des annotations à leur offset, avec une espace simple entre chaque segment
  ;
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
   - suppression des espaces multiples et de bordure ;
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

Une **annotation se rattache à une locution** (position : offset dans le
texte) **ou à un silence** (position : offset en ticks depuis le début du
silence) — les deux cas prévus par I.2. `Transcript.add_annotation` échoue
sur tout autre type d'événement : les événements instantanés (un tick) n'ont
pas de position intérieure à laquelle rattacher une annotation.

C'est la portée consommée par la présentation par défaut : les annotations
d'une locution s'insèrent dans son texte à leur offset (I.4, tableau des
issues) ; les annotations d'un silence s'affichent comme des marqueurs à la
suite du marqueur `[Silence X.X s]`, conformément à I.5 (« on insère la
balise correspondante après le silence »). Comme pour la locution, la vue ne
projette que les annotations visibles par son propriétaire ; c'est la
présentation qui applique le présent (une annotation n'est affichée que
lorsque le présent l'atteint).

Le champ `content` de l'annotation (« un contenu propre le cas échéant »,
I.2) est **conservé** — il fait partie du contrat de données — mais n'est pas
consommé par la présentation par défaut en phase 1. Les données structurées
d'une annotation (ex. `document_id` et `participants` pour un octroi de
document) se portent dans son champ `payload`.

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

## A.9 — Report de l'arbitrage du backend LLM (Partie III, doc d'inférence)

Le document « Fonctionnement et optimisation de l'inférence LLM (synthèse
Claude AI) » part de l'hypothèse **vLLM** (continuous batching, prefix
caching, intégration LMCache). L'alternative **ninfer + Qwen 3.8** n'est pas
écartée. L'arbitrage est **reporté à la phase 4** (participants LLM) : rien
dans les phases 1 à 3 ne dépend du choix, les interfaces de génération
(`SpeculativeParticipantInterface`, politique de pacing, convertisseur de
nombres) sont conçues pour être branchées sur l'un ou l'autre backend.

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
  `Transcript.extend_locution(event_index, raw_text)`. Le texte brut cumulé
  est **re-normalisé** et ses points de coupure **recalculés en une passe**
  sur le texte complet : un numéro ou un mot coupé entre deux extensions est
  reconstruit (une normalisation incrémentale sur les seuls nouveaux
  caractères serait fausse — ex. un numéro découpé entre deux chunks).
- Une locution est **gelée** dès que le présent la dépasse strictement
  (A.14/A.15) : tant que
  le présent est dans l'événement ou avant lui, il est extensible —
  l'événement en cours et la spéculation au-delà du présent forment la zone
  de production. Le gel découle de la position du présent, pas de la
  séquence ; pas d'état « ouverte/fermée » à gérer.
- **Zone de couture** : les coupures d'un mot terminé (suivi d'un espace ou
  d'une ponctuation) sont invariantes par extension ; seul le dernier mot
  inachevé (et un numéro en cours d'écriture) peut changer de coupures —
  les attaques de sons voyelles sont recalculées sur le mot fusionné
  (« bon » + « jour »), et les règles de fin de mot (e muet, nasale) sont
  réévaluées. Conséquence : le moteur ne diffuse jamais un mot inachevé —
  il garde le présent en retrait de la dernière frontière stable ; c'est le
  différé minimum d'un mot, qui se généralise au différé d'un-deux mots
  choisi pour les joueurs humains.
- La `ParticipantView` détient une référence sur l'événement : elle grandit
  automatiquement avec l'extension, et son présent avance par
  `ParticipantView.extend_locution` — l'extension du transcript ne déplace
  pas le présent de la vue.

## A.13 — Silences : durée accumulée par extensions, gel structurel (I.1, I.5, III.6)

Le silence est soumis au même principe que la locution (A.12) : il n'est pas
construit en une fois. Son contenu est sa durée, qui s'accumule au fil du
présent :

- `Transcript.add_silence` crée le silence (durée 0 — A.15) ; le moteur
  l'étend par `Transcript.extend_silence(event_index, ticks)` à mesure que
  le présent traverse le silence (incrément strictement positif). Le silence
  est **gelé** quand le présent le dépasse strictement (A.14/A.15) — même
  règle de gel que la locution.
- `close_silence` est **supprimé** : plus de clôture explicite ni de durée
  imposée d'un coup — la durée est la somme des extensions, figée quand le
  présent dépasse strictement le silence (le « fixée à la clôture » de
  l'A.11 devient un gel au présent).
- Un silence sans durée **ne peut précéder aucun événement** : les
  événements anticipés qui le suivraient sont le produit d'une simulation
  qui a dû fixer sa durée pour les positionner (leurs ticks absolus en
  dépendent) — un silence sans durée au milieu de la spéculation serait
  aussi incohérent qu'une locution sans texte. Le silence sans durée est
  donc toujours le dernier événement du transcript (la frontière de
  production) ; la séquence ne peut être prolongée qu'après
  `extend_silence`. Le contrôle « un silence commité a une durée », qui
  vivait au commit (`Transcript.commit_to`), est **supprimé** : l'invariant
  est garanti à l'ajout, un silence sans durée ne peut jamais entrer dans
  le passé (A.15).
- `Transcript.event_tick_count` sur un silence renvoie la durée **accumulée
  à ce jour** (0 si aucune extension) : durée en cours pour le silence
  courant, durée finale pour un silence gelé.
- Le **présent** de la vue suit toujours le marqueur : le silence courant
  (dernier événement projeté de la vue) affiche les ticks du présent
  (`ParticipantView.silence_elapsed_ticks`), pas la durée accumulée —
  l'extension du transcript ne déplace pas le présent (principe de l'A.12
  conservé) ; un silence gelé affiche sa durée finale. Le moteur pilote
  `extend_silence` et `advance_silence` en synchrone.

## A.14 — Le présent comme frontière du transcript : passé, présent, futur anticipé (I.4, III.1, III.2, III.3)

Le transcript n'est pas seulement le registre du passé : c'est l'objet de
données central du moteur, qui porte **passé, présent et futur anticipé**
dans une seule séquence. La frontière est le **présent partagé** — le
marqueur de III.2, qui vit dans le transcript (`Transcript.present`, initial
`(-1, 0)`), avancé par `Transcript.commit_to(marker)` (monotone : le présent
ne recule pas).

Si le présent est à `(événement i, tick t)` :

- le **passé** = les événements avant `i`, entiers, + l'événement `i`
  jusqu'au tick `t` : immuable, alimente prompts et vues — c'est ce préfixe
  commité que l'append-only de III.6 protège ;
- le **futur anticipé** = l'événement `i` à partir du tick `t`, + les
  événements après `i` : la queue non diffusée de l'événement en cours et
  les événements anticipés (III.1, III.3), certains ou non.

L'événement `i` est le seul à chevaucher la frontière ; qu'il soit une
locution ou un silence, c'est un événement d'une certaine durée en ticks,
dont la part future est modifiable. Les opérations de la frontière :

- **append** (`add_event`, `add_locution`, `add_silence`) : ajoute en queue —
  l'événement est commité ou spéculatif selon la position du présent ;
- **extend** (`extend_locution`, `extend_silence`) : grandit un événement que
  le présent n'a pas encore dépassé strictement (l'événement en cours et la
  spéculation) — « événement non dépassé par le présent » remplace « dernier
  événement » (A.12/A.13) ; à la frontière exacte (présent == fin de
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
transcript ; `SpeculativeParticipantInterface` (`append_event`,
`extend_locution`, `delete_after`) opère de façon isomorphe côté
participant. Les **vues** ne reçoivent que du contenu commité : le présent
partagé borne le présent de chaque participant ; leur API est inchangée.

**Couture** : après un `delete_after` sur une locution, la base brute
devient le texte tronqué normalisé ; un numéro coupé par la troncature n'est
pas reconstitué (même famille de limite que l'A.12 ; la frontière est
choisie par le moteur).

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
- **`ParticipantView.silence_elapsed_ticks`** : la durée « finale » s'applique
  quand le silence n'est plus le **dernier événement projeté de la vue** —
  la spéculation non projetée du transcript ne fait pas basculer la vue ;
  le présent de la vue suit le marqueur de la vue.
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
