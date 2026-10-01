# **Spécification — Système de jeu de rôle assisté par LLM**

**Statut :** brouillon v0.12 — document vivant, construit itérativement.

**Portée :** ce document décrit le fonctionnement du système (modèle de données, mécaniques, comportements attendus), pas son implémentation technique (langages, bibliothèques, architecture logicielle concrète). Les choix d'implémentation sont volontairement laissés ouverts et signalés comme tels.

## **0\. Objectif et principes fondateurs**

### **0.1 Objectif du projet**

Permettre à des humains et des agents LLM de jouer ensemble à un jeu de rôle sur table, en reproduisant autant que possible la sensation d'un dialogue vécu en temps réel — et non un échange de messages à la manière d'un forum. Cela implique en particulier : la possibilité de couper la parole (à un humain comme à un agent), la perception du temps qui passe (y compris pendant les silences), la possibilité de demander la parole sans la couper, et des connaissances ou accès différenciés entre participants (documents privés, informations asymétriques, apartés).

### **0.2 Participants**

Un participant est soit un agent LLM, soit un humain, jouant un personnage joueur (PJ) ou le maître de jeu (MJ). Le système ne distingue pas fondamentalement un agent d'un humain dans le modèle du transcript : les deux sont soumis aux mêmes mécaniques — c'est tout l'objet de la Partie I. Les différences de traitement relèvent de l'implémentation (Parties II et III).

Chaque partie possède un unique MJ (humain ou agent) et N joueurs (humains ou agents), N ≥ 1\.

### **0.3 Conventions de nommage**

Tout texte destiné à être lu par un participant — contenu d'une locution ou message d'interface système inséré dans le flux (annonce d'un silence, d'un aparté) — est rédigé en français. Les identifiants techniques (types d'événements, champs de structures de données, concepts internes non affichés tels quels) sont en anglais.

### **0.4 Les quatre activités du système**

Le système est destiné à servir quatre activités distinctes, qui s'articulent entre elles :

* **Écriture de scénario** — production, en amont de toute partie, du graphe de connaissance d'un MJ (trame, lieux, personnages, enjeux). Activité itérative, jamais strictement achevée.  
* **Maîtrise de scénario** — un MJ fait vivre un scénario existant à des joueurs, à travers les mécaniques de la Partie I. Cela suppose en général un scénario déjà écrit (et amendable en cours de partie).  
* **Simulation de joueur** — un agent LLM tient le rôle d'un joueur plutôt qu'un humain. Au niveau du transcript, cela ne change rien; l'usage propre de cette activité est de servir de testeur (voir ci-dessous).  
* **Validation de scénario** — boucle itérative des trois activités précédentes : un scénario écrit est maîtrisé pour des joueurs simulés, la partie est analysée, le scénario est amendé en conséquence. Ce cycle se réitère jusqu'à l'obtention d'un scénario jugé robuste, avant d'être proposé à de véritables joueurs. Le détail du mécanisme d'analyse et de révision post-partie reste à spécifier (Annexe C).

---

# **Partie I — Interface participant / système**

Cette partie décrit intégralement ce qu'un participant, quelle que soit sa nature, peut percevoir et faire. Rien ici ne dépend de si le participant est un humain ou un agent LLM — cette question est traitée dans les Parties II et III, qui ne font qu'implémenter ce contrat.

### **I.1 Transcript, événements, rendu**

Le transcript est la source de vérité de tout ce qui s'est passé dans la partie. Il est stocké sous forme d'une liste ordonnée d'événements structurés et horodatés — pas comme une simple chaîne de texte. Ce choix est motivé par des besoins qui nécessitent de raisonner sur des données structurées : distinguer les points de coupure valides, calculer des durées de silence dynamiques, gérer des visibilités différenciées par événement, permettre l'ajout ou le retrait, à tout moment, de l'accès d'un participant à un document.

Chaque événement porte un champ `visibility` : l'ensemble des participants pouvant le percevoir. Par défaut, un événement est visible par tous ; il peut être restreint à un sous-ensemble (apartés, demandes d'aparté).

Une fonction de rendu `render(events, participant) -> texte` transforme la sous-liste des événements visibles par un participant donné en un texte formaté (ex. `[MJ Alice prend la parole]`, `[Silence 4.1 s]`). Le résultat de cette fonction, pour un participant et un instant donnés, est ce qu'on appelle sa **vue**. Deux participants n'ont généralement pas la même vue.

### **I.2 Événement principal et annotation**

On distingue deux catégories d'événements :

Les **événements principaux** existent de plein droit dans la liste ordonnée du transcript : locution, silence, déclenchement/fin d'un aparté, ajout/retrait d'un participant d'un aparté. Cette liste est établie au cas par cas, selon ce que le système a besoin de représenter comme structure temporelle de la partie.

Les **annotations** sont des contenus rattachés à un événement principal, qui ne modifient ni ne rompent cet événement pour les participants n'y ayant pas accès : lever/baisser la main, demander ou annuler un aparté.

Une annotation porte :

* un type (`hand_raise`, `hand_lower`, `aside_request`, `aside_request_cancel`, `thought`, …),  
* une `visibility` propre (toujours un sous-ensemble de celle de l'événement principal auquel elle est rattachée),  
* une position dans l'événement principal (offset dans le texte pour une locution, offset en tick pour un silence),  
* un contenu propre le cas échéant.

Une annotation ne porte jamais elle-même d'autres annotations.

**Exemple.** Charlie dit : « J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains. » Au milieu de cette phrase, Benjamin demande secrètement un aparté au MJ Alice.

Vue de Benjamin et d'Alice : `[Charlie] J'accepte qu'on me bande les yeux [Benjamin demande secrètement un aparté à MJ Alice] mais pas qu'on me lie les mains.`

Vue des autres participants : `[Charlie] J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains.`

Il n'y a ici qu'un seul événement principal (la locution complète de Charlie), portant une annotation `aside_request` positionnée à l'endroit voulu — aucune duplication, aucune fausse impression de reprise de parole.

**Annotations parallèles invisibles entre elles.** Deux participants peuvent produire, au même moment, des annotations mutuellement invisibles (deux demandes d’aparté par exemple). Chacune vit dans sa propre sous-liste, propre à son auteur : la question de leur ordre relatif ne se pose donc pas, puisqu'elles ne seront jamais lues l'une à côté de l'autre. Plus généralement, l'ordre total du transcript n'a de signification narrative que projeté à travers la visibilité d'un participant donné.

### **I.3 Diffusion de la conversation**

Le partage de la conversation aux participants s'appelle la **diffusion**.

Une conversation est composée d'évènements non instantanés comme les locutions et les silences, et d'évènements instantanés comme « lever la main ».

Le **tick** est l'unité de diffusion de la conversation. Chaque évènement instantané a une durée d'exactement un tick. Les évènements non instantanés ont des durées en tick variables, la décomposition en ticks dépend du type d'événement :

* la parole est coupée par les mots, les syllabes et la ponctuation, par exemple « J'aime les chatons » se divise en 7 ticks « J|'aime| l|es| ch|at|ons » (A.1),  
* le silence se divise en ticks de durées égales (paramètre du système), par exemple un silence de 0.5 s correspondra à 5 ticks de 0.1 s.

Ces règles sont décrites en détail dans les sections suivantes respectives.

En théorie, la diffusion consiste à révéler la conversation aux participants un tick après l'autre, en leur laissant la possibilité d'agir à chaque tick. En pratique et pour des raisons de performance, le système peut partager plusieurs ticks à la fois aux participants, charge alors aux participants d'agir de manière intègre en décidant de leurs actions, à chaque tick, sans tenir compte des ticks suivants.

### **I.4 Locution**

Une locution est l'ensemble du texte prononcé par un participant lors d'une prise de parole, depuis le moment où il commence à parler jusqu'au moment où il s'arrête (naturellement, ou parce qu'il est interrompu). Un seul participant — le locuteur — a la parole à un instant donné.

Avant toute diffusion, une locution subit deux traitements : une normalisation, puis un découpage en tick.

La **normalisation** d'une locution consiste à :

* supprimer les doubles espaces,  
* écrire les nombres et les symboles en toutes lettres.
* l'espace insécable (U+00A0) est préservé : il n'est ni converti ni plié, il soude les caractères qu'il entoure (le participant qui veut « Bonjour ! » d'un seul tenant écrit « Bonjour\u00a0! ») ; il est retiré aux bordures comme tout espace de bordure.

Une locution est **découpée en ticks**. Les points de coupure sont les points satisfaisant au moins un des trois critères suivants :

1. après une ponctuation non suivie directement d'une autre ponctuation (point, virgule, point-virgule, deux-points, point d'exclamation/interrogation, tiret, guillemets, points de suspension, parenthèses, ou toute combinaison telle que ???, ?\!) ;  
2. à n'importe quel espace sécable (U+0020) précédé et suivi d'un caractère non espace — « espace » incluant l'insécable (U+00A0), qui n'en est jamais un lui-même (il soude les caractères qu'il entoure) ;  
3. avant un son voyelle.

Cet ensemble de points de coupure, qui correspond par définition aux ticks de la locution, est appelé **famille complète** de points de coupure d'une locution.

On distingue une deuxième famille, appelée **famille restreinte** de points de coupure d'une locution, qui contient les points de coupure satisfaisant les critères 1 et/ou 2\. C'est donc une sous-famille de la famille complète.

Comme toute action non instantanée, une locution peut être interrompue par une action d'un participant. Certaines actions peuvent interrompre la locution à n'importe quel point de coupe (donc sur la famille complète), tandis que d'autres ne peuvent couper une locution que sur les points de la famille restreinte. Ces actions sont appelées **actions discrètes** dans le sens où elles évitent d'interrompre au milieu d'un mot et ne gênent ainsi pas la lecture de la conversation.

À un point de coupure donné, la liste des actions envisageables pour un participant résulte du croisement entre : le type de point (famille restreinte ou non), l'état du participant (I.7), son état de main (I.7), son état de demande d'aparté. C'est cette liste, construite dynamiquement, qui détermine ce qui peut se produire à cet instant précis.

Le tableau suivant décrit l'effet perçu des issues possibles pendant une locution. La manière dont le nouveau contenu est concrètement produit (appel LLM, saisie humaine en cours) relève des Parties II et III.

| Déclencheur | Action | Effet perçu |
| ----- | ----- | ----- |
| Un autre participant | Coupe la parole | La locution en cours est tronquée au dernier point de coupure valide atteint. Le nouveau locuteur devient l'auteur d'une nouvelle locution ; la diffusion reprend avec ce nouveau contenu. |
| N'importe quel participant | Lève / baisse la main | La locution en cours est interrompue pour insérer une balise `[X lève/baisse la main]`, sans changement de locuteur ; la suite de la locution intègre cette annotation. |
| L'auteur de la locution | S'arrête (naturellement, ou en déclenchant lui-même un silence) | La diffusion s'arrête au dernier point de coupure valide atteint. Un silence commence (I.5). L'auteur est ensuite interrogé comme tout autre participant pendant ce silence. |

Ce tableau n'est pas exhaustif : il n'inclut pas les actions liées aux apartés (I.8) ni à l'accès aux documents (I.9).

### **I.5 Silence**

La durée d'un silence n'est jamais décidée à l'avance. Un silence est un événement ouvert dès qu'une locution s'arrête : `{"type": "silence", "start_t": ..., "end_t": null}`. À chaque tick, tant que le silence dure, le rendu recalcule la durée écoulée et l'insère dans le texte perçu par chaque participant, sous la forme `[Silence X.X s]`, avec une valeur croissante.

Sur les vues des participants, le silence se referme (`end_t` fixé) dès qu'un participant prend la parole ou effectue une action ; la durée devient alors définitive dans la vue. Si l'action ne consiste pas à prendre la parole (par exemple baisser la main), on insère la balise correspondante après le silence et on ouvre un nouveau silence à la suite.

Celui qui vient de terminer sa locution n'a aucun statut particulier pendant le silence qui suit : il est interrogé exactement comme tout autre participant.

### **I.6 Invariant d'arbitrage**

À tout instant, parmi les actions concurrentes tentées par plusieurs participants, il y a exactement un résultat retenu. Un participant n'est jamais exposé à un contenu déjà remis en cause par ce résultat — que ce soit lors d'une coupure, d'une action discrète, ou de tout autre conflit d'action simultané.

Cet invariant s'applique uniformément quelle que soit la nature des participants en présence. La manière dont il est concrètement calculé (scores, algorithme de départage, anticipation) est une question d'implémentation, détaillée en Partie III.

### **I.7 Catalogue d'actions et états d'un participant**

Actions disponibles :

* **Prendre la parole** — un participant qui n'est pas le locuteur coupe une locution ou un silence en cours et devient le nouveau locuteur.  
* **Reprendre la parole** — le locuteur coupe un silence en cours pour reprendre la parole.  
* **Commencer un silence** — réservée au locuteur en cours. Il interrompt sa propre locution à tout point de coupure valide de la famille complète — potentiellement en plein milieu d'un mot. Permet de marquer une hésitation ou de ménager une ouverture pour un autre participant (ex. « pourriez-vous \[silence 1.2 s\] oublier tout ça »).  
* **Lever la main** (`raise_hand`) — signale l'intention de parler sans couper. Disponible uniquement si la main est baissée, sur les coupures de la famille restreinte uniquement.  
* **Baisser la main** (`lower_hand`) — symétrique, disponible uniquement si la main est levée. L'état de la main est déduit de la succession de ces événements : jamais lever une main déjà levée, ni baisser une main déjà baissée.  
* **Ne pas interrompre** — action par défaut, qui se manifeste soit comme « ne rien faire », soit comme « continuer à parler » pour l'auteur d'une locution en cours.  
* **Demander un aparté** (`aside_request`) — joueur uniquement, annulable (`aside_request_cancel`). Visible uniquement du MJ et du demandeur. Famille restreinte uniquement.

Les actions propres au pilotage d'un aparté (déclencher, ajouter/retirer un participant, terminer) sont détaillées en I.8.

Certaines de ces actions ne sont pas exerçables par tout participant quelle que soit son implémentation ; ces restrictions relèvent des Parties II et III et ne sont pas rappelées ligne par ligne ci-dessous.

La consultation et la prise de note du graphe de connaissance ne figurent volontairement pas dans ce catalogue : ce ne sont pas des actions sur l'axe locution, elles n'entrent jamais en conflit d'arbitrage avec les actions ci-dessus (Partie III).

**Main levée : une convention, pas un droit formel.** Rien dans le modèle n'empêche un participant de couper malgré une main levée en attente — aucune priorité de parole n'est créée. Son efficacité repose entièrement sur des consignes comportementales données à l'implémentation (Annexe B, Partie II).

**État d'un participant.** Il se décompose en deux axes indépendants :

* axe locution : silence / un autre participant parle / je parle (mutuellement exclusifs) ;  
* axe aparté : hors aparté / dans un aparté en cours / absent d'un aparté en cours.

Un participant absent d'un aparté en cours est **gelé** : il n'est interrogé sur aucune action, quel que soit l'état de l'axe locution du flux principal pendant ce temps (I.8). L'état de la main et l'état de demande d'aparté sont indépendants de ces deux axes : ils ne conditionnent pas l'ouverture de l'action correspondante, seulement laquelle des deux variantes (lever/baisser, demander/annuler) est proposée.

Tableau des actions par état :

| Action | Silence (hors aparté) | Un autre parle (hors aparté) | Je parle (hors aparté) | Silence (aparté) | Un autre parle (aparté) | Je parle (aparté) |
| ----- | ----- | ----- | ----- | ----- | ----- | ----- |
| Parler / reparler (nouvelle locution / coupe) | Oui | Oui (coupe)² | — | Oui | Oui (coupe)² | — |
| Commencer un silence | Non | Non | Oui² | Non | Non | Oui² |
| Lever / baisser la main¹ | Oui | Oui³ | Oui³ | Oui | Oui³ | Oui³ |
| Ne pas interrompre | Oui | Oui | Oui | Oui | Oui | Oui |
| Demander un aparté / Annuler la demande | Oui si joueur | Oui si joueur³ | Oui si joueur³ | Oui si joueur | Oui si joueur³ | Oui si joueur³ |
| Déclencher un aparté | Oui si MJ | Oui si MJ³ | Oui si MJ³ | Non | Non | Non |
| Ajouter/retirer un participant de l'aparté | Non | Non | Non | Oui si MJ | Oui si MJ | Oui si MJ |
| Terminer l'aparté | Non | Non | Non | Oui si MJ | Oui si MJ | Oui si MJ |

¹ Seule l'action correspondant à l'état courant de la main est proposée. ² Restreinte aux points de coupure de la famille complète. ³ Restreinte aux points de coupure de la famille restreinte.

Ces restrictions (², ³) ne s'appliquent qu'aux ticks d'une locution ; elles ne s'appliquent pas pendant un silence. Un participant absent d'un aparté en cours n'a aucune action possible : il n'est pas interrogé.

**Arbitrage des conflits.** Lorsque plusieurs participants tentent, au même moment, des actions concurrentes, l'invariant I.6 s'applique ; sa réalisation concrète est détaillée en Partie III (III.2).

### **I.8 Apartés**

Un aparté permet au MJ d'isoler temporairement un sous-ensemble de participants dans un échange privé. Seul le MJ peut le déclencher (`aside_start`), modifier sa composition (`aside_add_participant` / `aside_remove_participant`) et le terminer (`aside_end`). Le MJ ne peut pas se retirer lui-même de l'aparté qu'il pilote. Un joueur peut demander secrètement un aparté (`aside_request`, annulable), visible uniquement du MJ et du demandeur (I.2) ; le MJ décide d'y donner suite. Le MJ peut aussi déclencher un aparté dont il est l'unique participant.

Pendant l'aparté, le mécanisme de tick s'applique normalement, mais restreint aux seuls participants de l'aparté. Les participants absents sont gelés : ils ne perçoivent rien en temps réel de ce qui s'y passe, et aucune action ne leur est proposée. Il ne s'agit pas d'un flux perçu en parallèle par les absents, mais d'une pause complète de leur point de vue — leur vue ne montre ni silence ni aucune progression pendant toute la durée de l'aparté.

**Révélation aux absents.** Le choix du niveau de révélation est fait par le MJ à la fin de l'aparté (pas à son déclenchement, puisque le contenu réel n'est pas connu à l'avance), porté par un champ sur l'événement `aside_end` (`reveal_level: none | event_only | event_and_participants`) :

* **Ne pas révéler** — aucune trace dans le rendu des absents.  
* **Révéler sans les participants** — un marqueur générique `[Un aparté a eu lieu]`, sans détail, notamment sans indication de sa durée.  
* **Révéler avec les participants** — le marqueur précise la liste complète des participants ayant pris part à l'aparté à un moment ou un autre (y compris ceux ayant rejoint ou quitté en cours de route), pas seulement les présents au moment de `aside_end`.

Puisque le choix de révélation n'est connu qu'à la fin, les absents ne perçoivent rien en temps réel pendant que l'aparté se déroule : le marqueur, le cas échéant, est inséré rétroactivement dans leur rendu au moment de `aside_end`, à la place de l'aparté tout entier — jamais sous forme d'un silence dont la durée refléterait celle de l'aparté. Si, durant l'aparté, un des participants change son état de main (levée / baissée), alors une balise est ajoutée pour ceux n'ayant pas pu témoigner du changement d'état. Cela vaut aussi après l'ajout d'un participant à l'aparté.

À la fin de l'aparté, la parole revient à celui qui avait la parole avant le début de l'aparté. Cela permet notamment de faire un aparté non révélé en plein milieu de la locution d'un absent de l'aparté.

**Perception des participants de l'aparté eux-mêmes.** Un participant ayant pris part à l'aparté conserve, dans son propre fil, le contenu détaillé de l'échange vécu : ce contenu fait partie intégrante de son historique, au même titre que n'importe quelle autre locution — pas un objet consultable après coup sur le modèle des documents (I.9). Le marqueur inséré chez les participants de l'aparté n'est donc pas nécessairement identique à celui inséré chez les absents.

**Contraintes de composition.** Les apartés ne s'imbriquent pas : le MJ ne peut pas déclencher un aparté dans un aparté en cours. Il doit d'abord terminer l'aparté courant, ce qui rouvre nécessairement au moins un tick de flux principal, pendant lequel n'importe quel participant — y compris le MJ, à égalité pour l'arbitrage (I.6) — peut agir. S'il veut faire évoluer la composition d'un échange en cours sans repasser par le flux principal, le MJ peut modifier la composition de l'aparté existant plutôt que de le fermer et d'en ouvrir un nouveau — il s'agit alors du même aparté (même historique), pas de deux épisodes distincts. Un joueur dans un aparté peut demander un aparté ; le MJ peut l'interpréter comme une demande d'aparté sans les autres joueurs présents.

Tout participant peut demander (joueur) ou déclencher (MJ) un aparté alors qu'il est lui-même en train de parler — cas qui devrait se présenter souvent en pratique. Cela interrompt la locution en cours.

### **I.9 Documents : partage**

Un document en jeu correspond à un artefact existant dans la fiction — une lettre, une recette, un écrit sur une porte, un article de journal. C'est un objet de contenu autonome, distinct des graphes de souvenirs et de connaissance (dont la structure interne est une question d'implémentation, Partie III).

**Contenu :** texte uniquement en V1 (pas d'images, cartes ou plans).

**Création :** uniquement par le MJ, potentiellement déclenchée par une action d'un joueur (ex. « j'écris une lettre » → le MJ en fixe le contenu → un document est créé).

**Octroi** (`document_grant`) : événement du transcript listant le document concerné et ses destinataires.

**Révocation** (`document_revoke`) : événement symétrique, retirant l'accès d'un ou plusieurs participants à un document à compter de cet instant. Cette révocation ne modifie ni ne supprime rien de ce qui existe déjà dans le transcript : l'événement `document_grant` initial reste visible dans l'historique, de même que toute allusion passée au document. Seul l'accès effectif au contenu est concerné — un participant peut toujours avoir des souvenirs ou des notes qui décrivent un document auquel il avait accès.

**Stockage :** chaque document est un objet séparé (identifiant, contenu, métadonnées), référencé depuis les événements `document_grant` / `document_revoke` — il n'est pas dupliqué dans le transcript.

**Ensemble accessible :** chaque participant dispose, à tout instant, d'un ensemble de documents actuellement accessibles, qui évolue au fil des événements d'octroi et de révocation. La manière dont cet ensemble est concrètement porté au contexte d'un participant est une question d'implémentation (Partie III pour les LLM, Partie II — point ouvert — pour les humains).

**Note (octroi confidentiel).** Si le MJ souhaite octroyer un document à un ou plusieurs participants sans que les autres n'en aient connaissance, il peut le faire dans le cadre d'un aparté (I.8).

---

# **Partie II — Spécificités humaines**

Cette partie ne redéfinit rien du contrat de la Partie I : elle décrit uniquement comment un participant humain l'honore.

### **II.1 Saisie et diffusion réelle**

Un joueur humain « prend la parole » en commençant à taper (ou en validant un envoi), sur le même principe qu'un agent LLM du point de vue du transcript. Le texte tapé est diffusé aux autres participants avec un léger différé (de l'ordre d'un ou deux mots), permettant à l'humain de corriger une coquille avant que le texte ne devienne visible des autres — un différé volontairement léger, pour qu'une coupe par un autre participant ne soit pas frustrante.

Une fois ce différé passé, le texte est révélé progressivement à la granularité de la syllabe (en pratique, à la granularité de la famille complète de points de coupure), à un rythme temps réel qui reproduit le temps qu'il faudrait pour prononcer chaque syllabe. Cette diffusion ne commence, pour une portion de texte donnée, qu'une fois le traitement décrit en Partie III (III.2) achevé pour cette portion, et ne dépasse jamais le point d'interruption qu'il aurait déterminé — un participant humain n'est donc jamais exposé à du texte qui serait de toute façon tronqué par une interruption déjà connue du système. Passé ce point, l'humain peut être coupé selon les mêmes règles de points de coupure valides qu'un agent LLM.

### **II.2 Convention de la main levée**

Le modèle (I.7) ne crée aucun droit formel de priorité de parole associé à la main levée. Un participant humain est informé de cette convention (céder la parole face à une main levée en attente, ou lever soi-même la main plutôt que de couper directement un participant en train de parler), mais reste entièrement libre de l'ignorer — aucune application ni contrainte n'est imposée côté interface.

### **II.3 Signal pendant un aparté**

Si un participant humain est absent d'un aparté en cours, il doit malgré tout recevoir un signal d'interface (par exemple un indicateur visuel d'attente), pour éviter toute confusion avec un dysfonctionnement du système. Ce signal relève uniquement de l'interface humaine ; il ne constitue pas une perception au sens du modèle de transcript, qui, pour rappel, ne révèle rien en temps réel pendant un aparté, pas même sous la forme d'un silence (I.8).

### **II.4 Point ouvert — accès aux documents**

La manière dont un participant humain consulte l'ensemble des documents qui lui sont actuellement accessibles (I.9) n'est pas spécifiée à ce stade. À trancher : interface dédiée, notification à l'octroi, consultation à la demande, etc.

### **II.5 Point ouvert — réconciliation du différé de frappe et de la granularité syllabique**

Le différé de frappe décrit en II.1 est de l'ordre du mot, alors que la diffusion réelle et sa simulation sous-jacente raisonnent à la granularité de la syllabe (III.2). L'articulation précise entre ces deux granularités reste à préciser.

---

# **Partie III — Spécificités LLM**

Cette partie décrit comment un participant LLM honore le contrat de la Partie I, ainsi que tout ce qui n'a, par construction, aucun effet sur le transcript ou sur ce que perçoivent les autres participants (pensées et graphes de mémoire et de connaissance en particulier).

### **III.1 Génération par segments**

Si le locuteur est un participant LLM, sa locution n'est pas générée en une seule fois mais par segments successifs de taille N tokens (N est un paramètre, III.9) :

* un premier segment est généré par un unique appel LLM ;  
* si la diffusion atteint la fin du segment généré sans interruption, un nouveau segment est généré dans la continuité (potentiellement par anticipation, III.3) ;  
* si une interruption survient avant la fin du segment courant, tout texte non encore diffusé est écarté ;  
* si la diffusion atteint la fin du texte généré (signifiée par un token `<STOP>`), la locution s'interrompt par un silence.

### **III.2 Simulation des interruptions**

La diffusion d'un segment se décompose en deux processus distincts : une **diffusion simulée**, qui résout par calcul, avant toute révélation effective, ce qui se serait passé côté participants LLM sur le lot considéré ; et la **diffusion réelle** décrite en II.1, qui révèle ce résultat aux humains au rythme du temps réel, sous réserve de leurs propres interruptions.

Pour limiter la latence perçue tout en évitant un appel LLM à chaque syllabe pour chaque participant, la simulation ne porte ni sur un segment entier, ni sur un unique tick, mais sur des lots de M ticks (M est le même paramètre que celui utilisé pour les fenêtres de silence, III.9).

**Score d'interruption.** À chaque point de coupure valide d'un lot, chaque participant LLM est interrogé sur son intention, sous l'hypothèse qu'aucune interruption n'a eu lieu sur les ticks précédents du lot. On détermine d'abord la liste des actions effectivement envisageables à cet endroit (croisement type de point / état du participant / état de main / état de demande d'aparté, I.7) — « ne rien faire » en fait toujours partie. La question est formulée avec ces actions numérotées de 1 à n. Le score retenu pour chaque action correspond directement aux probabilités des tokens de réponse correspondants, lues dans la distribution de sortie du modèle, plutôt qu'à un score continu demandé explicitement. Pour un lot de M ticks et K participants LLM, cela représente M×K requêtes, effectuées en parallèle si possible.

**Résolution du lot.** Le lot est intégralement résolu côté LLM avant toute diffusion réelle aux humains, indépendamment de toute action humaine :

* au tick 1, on tire au hasard, selon la distribution de chaque participant LLM, si celui-ci agit ou ne fait rien ;  
* si tous les participants LLM ne font rien, on passe au tick suivant et on répète, jusqu'au dernier tick du lot ;  
* si au moins un participant LLM agit à un tick donné, la résolution s'arrête à ce tick ; si plusieurs participants LLM sont concernés simultanément, celui qui agit effectivement est désigné par tirage uniforme parmi eux.

Le résultat de cette résolution est donc soit « aucune interruption LLM sur ce lot », soit un triplet (tick, participant, action) formant une frontière connue à l'avance. La diffusion réelle (II.1) du lot peut alors commencer : elle se poursuit jusqu'au premier des trois événements suivants — une interruption humaine effective, la frontière LLM ainsi déterminée, ou la fin du lot. Un humain qui interrompt au tick exact de la frontière LLM est prioritaire sur celle-ci : non par une règle de départage ad hoc, mais par construction, la frontière LLM n'étant qu'une borne parmi d'autres et l'interruption humaine, si elle survient au même tick ou avant, étant simplement le premier événement atteint. Cette priorité de fait est un choix délibéré : elle évite qu'un participant humain fasse l'expérience désagréable d'une interruption tentée puis ignorée, expérience à laquelle un participant LLM, par construction, n'est jamais sujet — rien n'empêche pour autant un participant LLM très déterminé de couper l'humain au tick suivant.

Les tirages sont indépendants d'un tick à l'autre et d'un participant à l'autre : la probabilité cumulée d'interruption sur un lot croît donc avec la longueur M de celui-ci, même pour un participant faiblement enclin à agir à chaque tick pris isolément — comportement voulu, qui reproduit un participant en tension tout au long d'un lot plutôt qu'un participant qui ne se prononce qu'une fois. Le modèle qui produit ces distributions doit disposer, dans son contexte, du rythme auquel ces tirages ont lieu, afin de produire des probabilités calibrées à cette granularité. Un paramètre correctif (par exemple un exposant appliqué aux probabilités avant tirage) peut être introduit pour ajuster empiriquement l'effet de la fréquence des ticks sur le taux d'interruption global, sans changer le mécanisme (III.9, Annexe C).

Ce mécanisme est structurellement identique pendant un silence (I.5) : on simule une fenêtre de M ticks vides plutôt qu'un segment de texte généré, sans la restriction par famille de points de coupure puisqu'il n'y a pas de texte.

### **III.3 Anticipation**

Le pari optimiste décrit ci-dessous ne porte que sur l'incertitude humaine : l'incertitude côté LLM est déjà entièrement résolue lot par lot au moment de la résolution décrite en III.2, avant même que la diffusion réelle ne commence. Deux niveaux d'anticipation réduisent la latence perçue par les humains, sous forme d'un double pari optimiste :

* **Inter-lots** — si la résolution d'un lot ne révèle aucune interruption LLM, on simule le lot suivant pendant la diffusion réelle, sous l'hypothèse qu'aucun humain n'interrompra non plus. Si l'hypothèse est démentie, le travail anticipé est jeté sans conséquence sur la cohérence du transcript — le coût d'un pari raté est purement computationnel.  
* **Inter-segments** — une fois un segment entier intégralement résolu sans interruption LLM, le segment suivant peut être généré et résolu par avance pendant la diffusion réelle du segment courant, sous la même hypothèse optimiste côté humain. Un seul segment d'avance est utile ; anticiper davantage n'apporte aucun gain, le segment suivant ne pouvant de toute façon commencer à servir qu'après diffusion complète du précédent.

**Latence sèche incompressible.** Dès qu'une interruption se produit effectivement, tout le travail anticipé en aval est perdu et doit être régénéré. Cette latence sèche dépend directement de N : plus N est grand, plus elle est importante à chaque interruption, même si un N grand réduit par ailleurs la fréquence des appels de génération en régime sans interruption — un compromis à arbitrer empiriquement (III.9). Le tout premier lot du tout premier segment d'une prise de parole (après une coupure ou une reprise de silence) est le seul autre moment où une latence sèche est structurellement incompressible : aucune anticipation n'a alors encore pu être engagée.

### **III.4 Pensée**

Une pensée est une parole silencieuse qu'un participant LLM s'adresse à lui-même, disponible pendant un silence (`start_thinking`). Elle n'est jamais perçue par aucun autre participant. Commencer à penser fige, dans la vue de son auteur, le compteur `[Silence X.X s]`. Le participant peut, à tout moment, décider d'arrêter de penser (`stop_thinking`) : cela ouvre, dans sa vue, un nouveau silence commun dont le compteur reprend à la valeur actuelle du silence partagé — le temps passé à penser s'ajoute réellement à la durée perçue, il n'est pas escamoté.

**Exemple :**

Alice (MJ) vient de prendre la parole et de commencer un silence. Vue de Benjamin :

`[MJ Alice] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 0.1 s]`

À 2,3 s, Benjamin commence à réfléchir, puis arrête sa pensée. Vue de Benjamin :

`[MJ Alice] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 2.3 s]`  
`[Benjamin - pensée] Suis-je sûr qu'il est vide ? [Silence 0.1 s]`

Après 1,0 s de silence supplémentaire, Benjamin prend la parole. Vue de Benjamin :  
`[MJ Alice] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 2.3 s]`  
`[Benjamin - pensée] Suis-je sûr qu'il est vide ? [Silence 1.0 s]`  
`[Benjamin] Je m'arrête pour écouter, qu'est-ce que j'entends ?`

Alice, elle, n'a eu aucune pensée pendant ce même silence ; sa vue montre :

`[MJ Alice] Tu arrives enfin dans l'antre vide du dragon. Que fais-tu ? [Silence 3.9 s]`  
`[Benjamin] Je m'arrête pour écouter, qu'est-ce que j'entends ?`

La durée qu'Alice perçoit est la somme de tout ce qui s'est passé, pensée comprise.

La pensée est diffusée dans la vue de son auteur au rythme d'exactement un token par tick de silence commun (100 ms par défaut) : quand le silence avance d'un tick pour les autres participants, la pensée diffuse un token supplémentaire pour le penseur. La granularité syllabique n'est pas nécessaire ici, puisque personne d'autre ne perçoit la pensée en train de se former : on se contente de vérifier, à la granularité de la famille restreinte de points de coupure, si une action doit interrompre la pensée en cours ou si le participant décide de l'arrêter.

Dans l'exemple, Benjamin génère une pensée de 6 tokens avant de l'arrêter : 6 × 0,1 s \= 0,6 s. La durée perçue par Alice (3,9 s) est bien la somme des deux silences perçus par Benjamin (2,3 \+ 1,0 s) et du temps de diffusion de sa pensée (0,6 s) — le temps passé à penser s'ajoute réellement au compteur partagé, sans être escamoté.

**Interruption par un tiers.** Deux cas :

* Si un autre participant déclenche un événement principal (prend la parole, déclenche/termine un aparté) : la pensée en cours est purement et simplement terminée, comme le silence commun l'aurait été pour un participant qui ne pensait pas.  
* Si un autre participant effectue une action discrète (lever/baisser la main, demander/annuler un aparté) : celle-ci s'insère dans le flux de pensée du penseur, au point de coupure courant de la famille restreinte ; la suite de la pensée est alors régénérée avec cette annotation présente dans le contexte — exactement le même principe que pour une locution interrompue par une action discrète (I.4) — et le participant reste en mode « pensée », libre de la poursuivre ou de l'arrêter.

### **III.5 Mémoire et connaissance : structure**

Au-delà du transcript, qui reste la source de vérité factuelle et exhaustive, chaque participant LLM construit et consulte ses propres représentations de ce qu'il sait — de la même manière qu'un joueur humain ne rejoue pas la partie depuis un enregistrement complet, mais depuis ce qu'il en a retenu et noté. Ces représentations n'ont, par construction, aucun effet sur le transcript ni sur ce qu'un tiers perçoit : elles n'appartiennent donc pas au contrat d'interface (Partie I), mais entièrement à cette implémentation.

Ces représentations se distinguent selon deux axes indépendants : un axe de nature (mémoire, involontaire, vs connaissance, délibérée) et un axe de rôle (joueur vs MJ) — soit quatre espaces, mais structurellement deux types seulement :

|  | Souvenirs | Connaissance |
| ----- | ----- | ----- |
| **Joueur** | souvenirs du joueur (pas du PJ qu'il incarne) | notes prises en cours de partie |
| **MJ** | souvenirs du MJ | scénario et notes fusionnés |

À ces deux types s'ajoute un troisième système, orthogonal : les documents en jeu (I.9), gérés séparément (fichiers plats octroyés/révoqués), référençables depuis un graphe de connaissance mais jamais depuis un graphe de souvenirs.

Chaque espace est représenté sous forme de graphe : un ensemble de nœuds reliés par des liens, à la manière d'un wiki — un choix uniforme qui permet un mécanisme unique de sélection par pertinence (III.6), paramétré par type de graphe plutôt que réinventé pour chacun.

Un nœud porte au minimum :

* un identifiant technique, stable et opaque — invariant si le nœud est renommé ou reformulé, notamment lors de la consolidation ;  
* un contenu textuel qui porte l'intégralité du sens du nœud (y compris, le cas échéant, la nature de ses liens) ;  
* des liens sortants non typés vers d'autres nœuds du même graphe, portés par une mention inline dans le texte du nœud — si la nature d'un lien a besoin d'être exprimée, elle l'est dans le texte des nœuds concernés, pas dans une métadonnée du lien ;  
* une liste ordonnée de post-scriptums (PS), éventuellement vide (voir plus bas).

**Un nœud du graphe de souvenirs porte en outre** une liste d'expressions clés, au plus R (III.9), chacune isolant un unique concept (ex. « cheveux roux », pas « jolie femme aux cheveux roux ») plutôt que de le noyer dans une formulation composite — elles servent exclusivement au mécanisme de rappel par expressions clés (III.6) et ne sont jamais montrées telles quelles à un participant. **Un nœud du graphe de connaissance ne porte pas d'expressions clés** : sa découvrabilité en cours de session repose uniquement sur la navigation par liens (III.6), cohérent avec le fait que ce graphe est plus restreint en volume que celui des souvenirs (III.5.c).

Un lien sortant est porté par une mention inline dans le texte du nœud, sous la forme `[texte affiché](#identifiant)` — une syntaxe proche du lien Markdown, qui délimite sans ambiguïté la portée exacte de la mention, y compris en cas de mentions adjacentes ou imbriquées. Le texte affiché peut varier librement d'une rédaction à l'autre ; seul l'identifiant compte pour la résolution du lien.

Un nœud est borné en taille (paramètre Q, en tokens, III.9). Si un nœud dépasse ce plafond, sa scission en plusieurs nœuds est traitée par la consolidation légère (III.6) au rebuild suivant — jamais en cours de session, pour les mêmes raisons de cache qui interdisent toute réécriture d'un nœud déjà présent dans un contexte actif.

**Post-scriptum (PS).** Un PS est un contenu attaché à un nœud existant, sans jamais en réécrire le corps. Il permet de faire évoluer ce qu'un nœud représente sans rouvrir son contenu déjà rédigé — utile en particulier pour un nœud déjà injecté dans un contexte en cours, ou pour un nœud long terme dont la réécriture est par ailleurs réservée à la consolidation (III.5.a).

Un PS n'est pas un nœud : il ne porte pas d'identifiant et ne peut donc jamais être la cible d'un lien inline, ni d'un autre PS. Il porte en revanche :

* un contenu textuel ;  
* pour un PS attaché à un nœud de souvenirs, ses propres expressions clés, qui s'ajoutent à celles du nœud porteur pour le rappel par expressions clés (III.6) — un PS n'est jamais indexé pour lui-même, il enrichit l'indexation du nœud auquel il est attaché ; un PS attaché à un nœud de connaissance n'a pas d'expressions clés, par cohérence avec l'absence d'expressions clés du nœud lui-même ;  
* d'éventuels liens sortants inline vers des nœuds du même graphe, exactement comme un nœud (mais jamais vers un PS) ;  
* sa position dans la liste ordonnée des PS du nœud porteur, ce qui lui permet de faire référence à un PS antérieur du même nœud (ex. « Contrairement à ce qui a été écrit au-dessus, \[...\] »).

Quand un nœud est sélectionné (III.6), l'ensemble de ses PS, dans leur ordre, est sélectionné avec lui — un nœud et ses PS forment un seul bloc de contenu du point de vue de la sélection.

Un PS peut être créé aussi bien sur un nœud court terme que long terme (III.5.a), par les mêmes processus de fond que ceux qui créent des nœuds (III.5.b, III.7) — voir ces sections pour le déclenchement.

Les PS accumulés sur un nœud ne sont jamais perdus, mais peuvent être digérés — c'est-à-dire assimilés au corps du nœud, la liste de PS redevenant vide ou partielle en conséquence — par l'un des deux niveaux de consolidation (III.5.a, III.6) :

* la **consolidation légère**, déclenchée à chaque rebuild de sélection, peut réécrire un nœud court terme pour y intégrer ses PS (en le scindant le cas échéant s'il devient trop volumineux, III.9), et peut fusionner entre eux les PS d'un nœud long terme sans toucher au corps de ce dernier ;  
* la **consolidation lourde**, entre deux sessions (III.5.a), reste seule habilitée à intégrer des PS au corps d'un nœud long terme.

Ces graphes sont strictement privés à leur participant : aucun autre participant, y compris le MJ pour la connaissance ou les souvenirs d'un joueur, n'y a accès pendant la partie. Seul un outillage hors-jeu (débogage, analyse) peut consulter n'importe quel graphe, au même titre qu'il a accès à l'intégralité du transcript — ce n'est pas une exception au cloisonnement en jeu. L'accès d'un participant à ses propres graphes n'est jamais une action du catalogue I.7 : voir III.6 pour la manière dont chaque graphe est effectivement porté à son contexte.

#### **III.5.a Graphe de souvenirs**

Le graphe de souvenirs vise à simuler le comportement d'une mémoire humaine, non à tenir un journal fidèle. Deux conséquences :

**Imperfection dès l'écriture.** Un nœud de souvenir n'est jamais une copie fidèle d'un événement du transcript, y compris à sa création : il est généré par un LLM instruit de reproduire les biais d'une mémoire humaine en formation (attention sélective, interprétation immédiate, oubli ou déformation de détails) — y compris pour les souvenirs à court terme, qui sont déjà une reconstruction partielle. Seul le transcript garde une trace fidèle. Un souvenir peut ainsi légitimement évoquer un document ou une note qui a depuis changé : le graphe de souvenirs n'est pas qu'une représentation de l'état courant des choses, c'est aussi un historique de ce qui a été vécu.

**Cloisonnement strict.** Un nœud de souvenir ne porte jamais de lien sortant vers un autre graphe (connaissance ou document), même pour le même participant. Un participant peut se souvenir d'avoir écrit une note ou lu un document, mais ce souvenir n'est pas structurellement relié à la note ou au document en question : il devra, comme un humain, aller la chercher dans sa connaissance. Choix délibéré de fidélité comportementale, pas une limitation technique.

Deux niveaux de mémoire, portés par un statut sur chaque nœud :

* **court terme** — créés à la volée pendant la session en cours, l'équivalent d'une mémoire de la journée ;  
* **long terme** — issus de la consolidation, qui n'a lieu qu'entre deux sessions, jamais pendant, l'équivalent du sommeil.

Un nœud court terme peut lier un nœud long terme existant. Aucun nœud long terme ne peut être modifié en dehors de la consolidation. Pendant la partie, la sélection par pertinence (III.6) interroge indifféremment le court terme de la session en cours et le long terme accumulé.

Métadonnées d'historique (en plus du contenu et des liens) : date de création, trace des rappels (chaque sélection/injection en contexte), date de dernière modification. Elles sont ignorées par le mécanisme de sélection (III.6) — elles ne doivent influencer ni ce qui est jugé pertinent, ni la présentation du contenu au LLM — et servent uniquement à la consolidation, pour décider quoi renforcer, estomper ou fusionner.

**Consolidation.** On distingue désormais deux niveaux de consolidation, de portée différente :

* La **consolidation lourde**, décrite ci-après, a seule lieu entre deux sessions (jamais pendant), et reste le seul moment où un nœud long terme peut voir son corps réécrit — notamment pour y intégrer le contenu de ses post-scriptums (III.5).  
* La **consolidation légère** (III.6), déclenchée à chaque rebuild de sélection pendant une session, a une portée plus restreinte : elle peut réécrire un nœud court terme pour y intégrer ses PS (en le scindant si besoin, III.9), et peut fusionner entre eux les PS d'un nœud long terme sans toucher au corps de ce dernier. Elle ne procède à aucune des opérations propres à la consolidation lourde (renforcement/estompage de nœuds, fusion de nœuds distincts, émergence de nœuds d'abstraction).

Entre deux sessions (jamais pendant), le graphe de souvenirs est retravaillé par un LLM instruit de reproduire un comportement de mémoire humaine plausible — non un résumé optimal ni une compression sans perte. Ce processus intègre les nœuds court terme de la session écoulée dans le long terme, peut renforcer ou estomper des nœuds existants, fusionner des nœuds proches, digérer les post-scriptums accumulés sur un nœud, qu'il soit court ou long terme, et faire émerger des nœuds d'abstraction absents de toute expérience directe (ex. après avoir rencontré séparément une licorne et un chat cornu, tous deux magiques, un nœud « animal à une corne, capable de magie » peut émerger, lié aux deux nœuds d'origine). Les nœuds court terme de la session écoulée sont ensuite vidés du graphe actif — le transcript, lui, garde une trace exhaustive de la session ; il n'y a donc pas de perte d'information au niveau du système, seulement au niveau de ce que le participant « se rappelle » activement.

#### **III.5.b Processus de création des souvenirs**

La création de souvenirs est confiée à un processus de fond dédié, distinct du participant-acteur qui vit la scène. Choix délibéré : la mémoire est involontaire par construction, elle ne doit donc pas dépendre du jugement de l'acteur sur ce qui « mérite d'être retenu » — un tel jugement relève du domaine délibéré de la connaissance (III.5.c).

Déclencheurs : à chaque changement de locuteur ; au début et à la fin d'une pensée ; au bout d'un plafond P de tokens non encore soumis au processus (III.9), pour éviter qu'une locution ou une pensée très longue ne laisse un volume trop important à digérer d'un coup — plafond appliqué par participant, chacun avec son propre curseur, sans couper la locution ou la pensée en cours : le dépassement déclenche l'appel au prochain point de coupure atteint.

**Question posée.** Le processus reçoit la conversation récente (même vue que l'acteur) et le contexte actuel du participant (sélection initiale et zone conversation, III.6), et répond à une question fermée : y a-t-il quelque chose à retenir ? Si oui, il peut créer un ou plusieurs nœuds court terme, ou ajouter un post-scriptum à un nœud existant, court ou long terme (III.5). La création d'un nœud produit, dans le même appel, son contenu, ses liens sortants éventuels et ses expressions clés (III.5) — ces dernières ne font l'objet d'aucun traitement ultérieur séparé.

**Portée limitée**, par contraste avec la consolidation : ce processus peut relier ou faire interagir des nœuds existants, mais son action doit rester légère (créer un nœud, ajouter un post-scriptum), sans réévaluation profonde du graphe ni réécriture d'un nœud existant. Le travail plus lourd (fusion, estompage, émergence d'abstractions, intégration des post-scriptums au corps d'un nœud) reste réservé aux deux niveaux de consolidation (III.5.a, III.6).

#### **III.5.c Graphe de connaissance**

Le graphe de connaissance rassemble ce qu'un participant sait et a choisi de noter, de manière délibérée et contrôlée — par opposition au graphe de souvenirs, involontaire et imparfait par construction.

Pour un joueur, il correspond aux notes prises en cours de partie sur ce qu'il vit en tant que joueur, pas en tant que PJ — strictement privé, y compris vis-à-vis du MJ. Pour le MJ, il fusionne ce qui relèverait, pour un humain, à la fois du scénario préparé en amont et des notes prises en cours de partie (ex. « éviter les araignées, Benjamin est arachnophobe ») ; aucune distinction structurelle n'est faite entre un nœud écrit avant la partie et un nœud ajouté ou amendé en cours de session.

Un nœud de connaissance peut porter un lien vers un document en jeu (I.9) auquel le participant a accès. Plus généralement, la bibliothèque personnelle de documents d'un participant peut elle-même être représentée comme un sous-graphe du graphe de connaissance : un nœud-racine dont le contenu sert d'index (brève description de chaque document accessible), avec des liens sortants pointant vers les documents eux-mêmes en tant que feuilles. Cela permet au mécanisme de sélection (III.6) de naviguer ce sous-graphe exactement comme le reste de la connaissance, la racine servant d'aiguillage sémantique avant d'atteindre le contenu complet d'une feuille. Cette représentation en sous-graphe est un choix d'implémentation propre aux participants LLM ; elle n'a aucune incidence sur le modèle de partage des documents décrit en I.9.

**Post-scriptums.** Comme pour le graphe de souvenirs (III.5), un nœud de connaissance peut porter des post-scriptums. Ils permettent, par exemple, au MJ de faire évoluer une note existante — « éviter les araignées, Benjamin est arachnophobe » complétée plus tard par un PS « sauf en cas de danger plus grand, cf `<#id>` » — sans rouvrir le nœud d'origine. La création d'un PS de connaissance suit les mêmes déclencheurs que le rappel en cours de session (III.6).

Contrairement au graphe de souvenirs, le graphe de connaissance ne connaît pas de distinction court terme / long terme ; la digestion des PS accumulés (assimilation au corps du nœud, scission si trop volumineux) relève donc uniquement de la consolidation légère au rebuild (III.6) — il n'y a pas ici de consolidation lourde inter-session équivalente à III.5.a : les connaissances étant nettement moins volumineuses que les souvenirs, la consolidation légère suffit.

### **III.6 Sélection par pertinence**

Le système repose sur deux mécanismes de sélection par pertinence, de nature différente et appliqués à des moments différents : le **rappel en cours de session**, continu et localisé, et le **scoring de rebuild**, ponctuel et global. Les deux graphes (souvenirs, connaissance — ce dernier incluant les documents, atteints comme ses feuilles) en bénéficient également.

**Structure du contexte d'un participant.** Le contexte soumis à un appel LLM pour un participant donné se décompose en quatre parties, dans cet ordre :

1. les instructions de base (rôle, consignes comportementales, Annexe B) ;  
2. la **sélection initiale** : un ensemble figé de nœuds (souvenirs et connaissance, documents compris), déterminé au dernier rebuild ;  
3. la **zone conversation** : le déroulé, dans l'ordre chronologique, de tout ce qui s'est produit depuis ce rebuild — locutions et silences (I.1), nœuds nouvellement créés ou modifiés par un post-scriptum (III.5), nœuds existants rappelés en cours de session, révocations de documents (I.9) ;  
4. l'instruction spécifique du tick courant (génération de locution, de pensée, ou demande d'action).

Seule la partie 4 est réécrite à chaque tick ; les parties 1 à 3 ne sont jamais modifiées une fois écrites, seulement complétées par la fin — la partie 3 s'allonge au fil de la session, jusqu'au prochain rebuild. Cette contrainte découle directement de la nature du KV cache d'un LLM : toute modification en amont de la fin du contexte invalide le cache de tout ce qui suit, ce qui serait prohibitif appliqué à chaque tick.

**Rappel en cours de session.** Quand un nœud existant du graphe, non encore présent dans le contexte, devient pertinent au regard de la conversation en cours, il est ajouté à la suite de la zone conversation. Le mécanisme dépend du graphe concerné :

* pour le **graphe de souvenirs**, deux mécanismes, indépendants, alimentent ce rappel : la **navigation par liens** (un nœud déjà présent dans le contexte porte des liens inline vers d'autres nœuds, III.5, qui deviennent des candidats directs) et le **rappel par expressions clés** (score HNSW, voir plus bas) ;  
* pour le **graphe de connaissance** (documents compris), seule la **navigation par liens** s'applique — il n'y a pas de rappel par expressions clés pour ce graphe.

Ce rappel est porté par un unique appel LLM par déclenchement (mêmes déclencheurs qu'en III.8), qui produit les candidats du ou des mécanismes applicables au graphe concerné. Aucun nœud n'est jamais retiré de la zone conversation en cours de session : la sélection ne fait que croître entre deux rebuilds. Ce processus tourne hors chemin critique.

**Rappel par expressions clés (score HNSW).** Ce mécanisme ne s'applique qu'au graphe de souvenirs. Chaque nœud de ce graphe porte des expressions clés, indexées par embeddings via une structure de recherche de plus proches voisins approchée de type HNSW, de complexité sous-linéaire en nombre de nœuds : une requête n'est donc jamais comparée à l'ensemble du graphe, seulement à une poignée de candidats retrouvés par la structure d'index. Le **score additif** d'un nœud candidat pour une requête donnée est la somme des scores de similarité entre chacune des expressions clés de la requête et les expressions clés de ce nœud qui leur sont les plus proches — y compris celles apportées par ses post-scriptums (III.5). Il n'y a pas de formule logique explicite (ET/OU) à construire : un nœud qui répond à plusieurs expressions clés de la requête à la fois obtient un score cumulé plus élevé qu'un nœud qui n'en satisfait qu'une seule. La qualité de ce mécanisme dépend directement de la qualité de formulation des expressions clés : un mot polysémique mal isolé (ex. « argent » pour le métal, confondu avec « argent » au sens de monnaie) peut produire un faux positif ; une stratégie de reformulation en cas de faux positif récurrent reste un point ouvert (Annexe C). Ce mécanisme ne sert qu'au rappel en cours de session pour les souvenirs ; il n'intervient ni pour la connaissance, ni dans le scoring de rebuild, qui repose sur un mécanisme distinct décrit ci-dessous.

**Rebuild.** Quand la taille du contexte dépasse un seuil S\_max (paramètre, III.9), le système procède à un rebuild :

1. un appel LLM dédié reçoit l'intégralité du contexte du participant tel qu'il existe au moment du déclenchement (sélection initiale \+ zone conversation), avec une instruction ajoutée demandant d'attribuer un score de pertinence pour la suite à chacun des nœuds actuellement présents dans ce contexte ;  
2. les nœuds les mieux scorés sont retenus pour former la nouvelle sélection initiale, jusqu'à une taille cible S\_cible (paramètre, exprimé en tokens ou en proportion de S\_max, III.9) ;  
3. la **consolidation légère** est appliquée à l'ensemble des nœuds présents dans le contexte au déclenchement du rebuild qui portent des post-scriptums — qu'ils soient ou non retenus dans la nouvelle sélection initiale : un nœud court terme portant des post-scriptums peut être réécrit pour les y intégrer (avec scission en plusieurs nœuds si le résultat dépasse la taille maximale Q, III.5, III.9) ; les post-scriptums d'un nœud long terme peuvent être fusionnés entre eux, sans modification du corps de ce dernier (III.5.a) ;  
4. la zone conversation est vidée. *(Point ouvert : faut-il ré-agréger une portion de conversation récente après le rebuild, et sous quelle forme — voir Annexe C.)*

**Cas particulier des documents révoqués.** Un `document_revoke` (I.9) survenu en cours de session ne retire rien rétroactivement du contexte déjà constitué : le document reste tel quel dans la zone conversation jusqu'au rebuild suivant, pour les mêmes raisons de cache que celles gouvernant le reste de la sélection. À compter de la révocation, le document concerné n'est simplement plus éligible ni au rappel en cours de session, ni à la nouvelle sélection initiale du prochain rebuild — il en disparaît alors naturellement, sans traitement spécifique.

**Ce qui disparaît de la version précédente du modèle.** La sélection courante n'est plus un état édité en continu par remplacement de nœuds faibles comparés à des candidats au fil de l'eau ; ce mécanisme de remplacement continu disparaît au profit du couple rappel-en-ajout (pendant la session, par liens et/ou par expressions clés selon le graphe) / reconstruction complète par scoring dédié (au rebuild).

### **III.7 Prise de note dans la connaissance**

Ce qui entre dans le graphe de connaissance résulte d'un choix délibéré (III.5.c) — mais ce caractère volontaire concerne la nature de ce qui est retenu (un souvenir s'impose, une note se choisit), pas nécessairement le fait qu'il faille une action bloquante et explicite pour la produire. Mécaniquement, la prise de note repose sur un processus de fond très proche de celui de III.5.b, avec les mêmes déclencheurs que le rappel en cours de session (III.6). Comme pour un nœud de souvenir, la création d'un nœud de connaissance, ou l'ajout d'un post-scriptum à un nœud existant (III.5), produit, dans le même appel, son contenu, ses liens sortants éventuels et ses expressions clés le cas échéant.

**Aucune action de catalogue, aucun coût sur l'axe locution.** Consulter ou noter quelque chose dans sa connaissance — y compris naviguer jusqu'à un document via le nœud-racine — n'est pas une action du catalogue I.7 : cela peut se produire en parallèle de n'importe quel état du participant, exactement comme un joueur humain peut griffonner une note sans que cela l'empêche d'écouter. Cela ne fige rien, n'interrompt rien, et n'entre jamais en conflit d'arbitrage (I.6) avec une autre action.

**Conscience de la prise de note.** Le participant LLM possède l'information dans son contexte de son état de prise de note (par exemple l'identifiant du nœud qu'il est en train de modifier, la position du curseur).

**Coût maîtrisé par consigne plutôt que par seuil dur.** Pour éviter une accumulation excessive de notes ou de post-scriptums, on ne fixe pas de plafond mécanique : le processus reçoit une consigne l'invitant à rester anecdotique (la plupart des sollicitations doivent aboutir à « rien à noter ») et à éviter de dupliquer ce qui est déjà couvert par un nœud existant ou un PS existant sur ce nœud, visible via le contexte courant. Ce choix relève de la même famille de décisions que les autres consignes comportementales du système (Annexe B) : préférer un jugement LLM guidé par une consigne bien formulée plutôt qu'un critère dur, quand le critère pertinent est de toute façon un jugement de valeur difficile à figer mécaniquement.

### **III.8 Les processus de fond**

Cette version distingue deux familles de processus de fond, selon leur rythme de déclenchement.

**Processus continus**, qui partagent un même rythme de déclenchement :

* changement de locuteur ;  
* changement de mode d'expression parole ↔ pensée, dans les deux sens ;  
* plafond P de tokens non traités, par participant (III.9).

| Processus | Rôle |
| ----- | ----- |
| Création de souvenirs (III.5.b) | Décide s'il y a quelque chose à retenir dans le graphe de souvenirs ; crée un nœud court terme, ou ajoute un post-scriptum à un nœud existant (court ou long terme, III.5). |
| Rappel en cours de session — souvenirs (III.6) | Ajoute à la zone conversation les nœuds de souvenirs devenus pertinents, par navigation de liens ou par expressions clés. |
| Prise de note (III.7) | Décide s'il y a quelque chose à noter délibérément dans le graphe de connaissance ; crée un nœud, ou ajoute un post-scriptum. |
| Rappel en cours de session — connaissance (III.6) | Ajoute à la zone conversation les nœuds de connaissance (documents compris) devenus pertinents, par navigation de liens uniquement. |

**Processus ponctuel**, déclenché par un événement distinct — le franchissement du seuil S\_max (III.9), pas les déclencheurs ci-dessus :

| Processus | Rôle |
| ----- | ----- |
| Scoring et reconstruction de sélection (III.6) | Score chaque nœud présent dans le contexte pour décider de la nouvelle sélection initiale. |
| Consolidation légère (III.6) | Digère les post-scriptums des nœuds présents dans le contexte au déclenchement : réécriture d'un nœud court terme pour y intégrer ses PS (avec scission si besoin), fusion des PS entre eux pour un nœud long terme. |

Chacun de ces processus est un appel LLM ponctuel, hors chemin critique, chargé d'une tâche précise sans interaction itérative avec l'environnement — par opposition à un participant, qui perçoit et agit réellement dans la partie. Les deux processus déclenchés au rebuild peuvent être fusionnés en un seul appel ou rester distincts — question d'implémentation laissée ouverte.

### **III.9 Paramètres à calibrer empiriquement**

Sept paramètres indépendants, de nature différente (contenu de génération, temps, volume à digérer, taille de nœud, richesse d'indexation, taille de contexte), ce qui exclut de les fusionner en un seul :

* **N** — taille du segment de génération, en tokens (III.1).  
* **M** — taille du lot / de la fenêtre de simulation, en ticks (III.2).  
* **P** — plafond de tokens non digérés déclenchant les processus continus (III.5.b, III.6, III.7), par participant.  
* **Q** — taille maximale d'un nœud de souvenir ou de connaissance, en tokens (III.5).  
* **R** — nombre maximal d'expressions clés par nœud de souvenirs (III.5), valeur indicative : dix. Ne s'applique pas aux nœuds de connaissance, qui n'ont pas d'expressions clés.  
* **S\_max** — seuil de taille du contexte d'un participant (en tokens) déclenchant un rebuild (III.6).  
* **S\_cible** — taille cible de la nouvelle sélection initiale après un rebuild (III.6), exprimée soit en tokens, soit en proportion de S\_max.

N et M gouvernent le compromis entre latence perçue par les humains et débit de génération — M gouverne en outre, via le paramètre correctif évoqué en III.2, le taux d'interruption LLM perçu à longueur de lot égale. P gouverne un compromis voisin mais distinct, propre aux processus continus de la mémoire et de la connaissance : un P trop grand laisse s'accumuler un volume trop important à digérer d'un coup ; un P trop petit sollicite ces processus trop fréquemment pour peu de matière nouvelle à chaque fois. Q gouverne le compromis entre richesse descriptive d'un nœud et coût en tokens dans le contexte : un Q trop petit empêche de décrire correctement le concept porté par le nœud et de le lier suffisamment à d'autres nœuds ; un Q trop grand pèse sur le remplissage du contexte de chaque participant. Q intervient notamment dans la consolidation légère (III.6) : c'est le seuil qui détermine si un nœud, une fois ses post-scriptums digérés dans son corps, doit être scindé en plusieurs nœuds. R gouverne la richesse du rappel par expressions clés pour les souvenirs : un R trop petit prive un nœud de traits pourtant pertinents pour de futurs rappels ; un R trop grand dilue l'indexation et alourdit chaque création de nœud. S\_max et S\_cible gouvernent un compromis propre au rebuild : un S\_max trop grand laisse grossir le contexte au point de dégrader la latence de génération et retarde la digestion des post-scriptums accumulés ; un S\_max trop petit déclenche des rebuilds trop fréquents, chacun coûtant un appel de scoring sur un contexte entier. S\_cible gouverne un compromis symétrique : trop proche de S\_max, il ne laisse que peu de marge de croissance avant le rebuild suivant ; trop petit, il perd une part importante de ce qui avait été jugé pertinent.

Pour la suite de cette spécification, on suppose que des valeurs de N, M, P, Q, R, S\_max et S\_cible satisfaisant ces contraintes ont été trouvées empiriquement.

---

## **Annexe A — Lexique**

* **Action discrète** — action dont le déclenchement est restreint aux points de coupure de la famille restreinte. Désigne uniquement une contrainte de lieu, indépendante de la distinction événement principal / annotation (I.2).  
* **Annotation** — contenu rattaché à un événement principal, qui ne modifie ni ne rompt cet événement pour les participants n'y ayant pas accès (I.2).  
* **Aparté** — conversation isolant temporairement un sous-ensemble des participants (I.8).  
* **Consolidation (lourde)** — processus entre deux sessions de jeu, retravaillant le graphe de souvenirs d'un participant LLM (III.5.a).  
* **Consolidation légère** — processus déclenché à chaque rebuild de sélection, digérant les post-scriptums accumulés sur les nœuds présents dans le contexte : réécriture d'un nœud court terme pour y intégrer ses PS (avec scission si la taille dépasse Q), fusion des PS entre eux pour un nœud long terme sans modification de son corps (III.6).  
* **Diffusion** — révélation d'une locution ou d'un silence aux participants, tick par tick.  
* **Document en jeu** — artefact textuel existant dans la fiction, partagé via octroi/révocation (I.9).  
* **Événement (principal)** — donnée structurée existant de plein droit dans la liste ordonnée du transcript (I.2).  
* **Expression clé** — courte formulation isolant un unique concept, portée par un nœud de souvenirs (et ses PS) pour son indexation par pertinence (III.5, III.6).  
* **Graphe de connaissance** — représentation propre à chaque participant LLM de ce qu'il a choisi de noter délibérément (III.5.c).  
* **Graphe de souvenirs** — représentation propre à chaque participant LLM de sa mémoire, involontaire et imparfaite par construction (III.5.a).  
* **HNSW** — structure d'index vectoriel en couches permettant une recherche de plus proches voisins de complexité sous-linéaire, utilisée par le rappel par expressions clés (III.6).  
* **Lien** — référence non typée d'un nœud vers un autre, au sein d'un même graphe, portée par une mention inline dans le texte du nœud (III.5).  
* **Locuteur** — participant ayant la parole à un moment donné. Il y a exactement un locuteur à tout instant.  
* **Locution** — parole d'un locuteur (I.4).  
* **Mémoire court terme / long terme** — deux statuts d'un nœud de souvenir, respectivement créé pendant la session en cours ou issu d'une consolidation antérieure (III.5.a).  
* **Nœud** — unité de contenu d'un graphe de souvenirs ou de connaissance, portant un contenu textuel, des liens vers d'autres nœuds du même graphe, et une liste ordonnée de post-scriptums ; un nœud de souvenirs porte en outre des expressions clés.  
* **Participant** — humain ou agent LLM participant à la partie, en tant que joueur ou MJ.  
* **Pensée** — parole silencieuse qu'un participant LLM s'adresse à lui-même, disponible pendant un silence (III.4). Jamais perçue par aucun autre participant.  
* **Point de coupure** — lieu dans une locution ou un silence permettant des interruptions ; famille complète ou famille restreinte selon les actions qu'il autorise.  
* **Post-scriptum (PS)** — contenu attaché à un nœud existant, sans identifiant propre, permettant de le faire évoluer sans réécrire son corps ; les PS d'un même nœud sont ordonnés (III.5).  
* **Processus de fond** — appel LLM ponctuel, hors chemin critique, chargé d'une tâche précise sans interaction itérative avec l'environnement — par opposition à un participant.  
* **Rappel en cours de session** — ajout continu, à la suite de la zone conversation, de nœuds existants devenus pertinents, par navigation de liens et/ou par expressions clés selon le graphe concerné (III.6).  
* **Rebuild** — reconstruction périodique de la sélection initiale d'un participant LLM, déclenchée par le franchissement du seuil S\_max ; s'accompagne du scoring de rebuild et de la consolidation légère, et du vidage de la zone conversation (III.6).  
* **Rendu / vue** — texte produit par `render(events, participant)` pour un participant et un instant donnés (I.1).  
* **Score additif** — méthode de calcul de la pertinence d'un nœud candidat, par somme des scores de similarité entre les expressions clés d'une requête et celles du nœud (III.6).  
* **Scoring de rebuild** — appel LLM dédié, déclenché au rebuild, attribuant un score de pertinence à chaque nœud présent dans le contexte pour décider de la nouvelle sélection initiale (III.6).  
* **Sélection initiale** — ensemble figé de nœuds déterminé au dernier rebuild, formant la deuxième partie du contexte d'un participant LLM (III.6).  
* **Segment** — portion de texte générée en un appel LLM lors de la production d'une locution (III.1).  
* **Silence** — événement principal ouvert dès qu'une locution s'arrête, de durée non déterminée à l'avance (I.5).  
* **Tick** — granularité de progression de la diffusion d'une locution ou d'un silence (I.3).  
* **Transcript** — liste ordonnée d'événements, source de vérité de tout ce qui s'est passé dans la partie (I.1).  
* **Zone conversation** — troisième partie du contexte d'un participant LLM, contenant tout ce qui s'est produit depuis le dernier rebuild ; append-only, jamais réécrite en amont de sa fin (III.6).

## **Annexe B — Consignes comportementales**

Plusieurs mécanismes de ce système reposent délibérément sur un jugement LLM guidé par une consigne plutôt que sur un critère dur, quand le critère pertinent est de toute façon un jugement de valeur difficile à figer mécaniquement. Cette annexe les regroupe.

* **Politesse de la main levée (II.2)** — un agent LLM est instruit de céder la parole face à une main levée en attente, ou de lever lui-même la main plutôt que de couper directement un participant en train de parler.  
* **Durée des apartés (I.8)** — l'agent MJ est instruit d'éviter les apartés de durée excessive, afin de limiter la frustration des participants en attente.  
* **Prise de note anecdotique (III.7)** — le processus de prise de note est instruit de rester rare (la plupart des sollicitations doivent aboutir à « rien à noter ») et de ne pas dupliquer ce qui est déjà couvert par un nœud existant.  
* **Gestion du hasard** — en l'absence de tout système de statistiques écrites, le MJ agent est encouragé à imaginer les conséquences probables et/ou intéressantes de l'action d'un personnage, à leur associer un poids de probabilité, et à en tirer une au hasard. La manière dont l'issue est narrée devrait porter une indication de surprise ou d'absence de surprise : un échec inattendu et un échec plausible ne devraient pas être narrés de la même façon, pour que le joueur puisse distinguer un revers dû à la malchance d'un revers dû à une évaluation correcte de la situation — et inversement pour une réussite. Ce mécanisme permet aussi de jouer sur l'écart entre la perception du PJ et la réalité (le laisser dans son erreur, ou la lui faire réaliser au moment du résultat).  
* **État du monde comme simulation suivie dans le temps** — le MJ agent devrait faire évoluer l'état du monde fictif à la manière d'une simulation, en conservant une trace des états successifs et de leurs évolutions, et non se contenter de le décrire ponctuellement à chaque scène.

Statut de ces deux dernières consignes : exploratoires, non matures — notées pour mémoire, sans niveau d'exigence mécanique. Voir Annexe C pour les points ouverts associés.

**Note méta.** La qualité du système dépend directement du soin apporté à la rédaction de ces consignes, qui mériteront probablement leurs propres itérations et tests empiriques, au même titre que les paramètres N/M/P/Q/R/S\_max/S\_cible (III.9).

## **Annexe C — Points ouverts**

* Seuils précis de scoring pour le rebuild : à partir de quel score un nœud est jugé assez pertinent pour être retenu dans la nouvelle sélection initiale, et comment calibrer le jugement de l'appel LLM dédié (pondération entre fréquence de rappel, récence, importance narrative perçue) (III.6).  
* Stratégie de reformulation des expressions clés pour limiter les faux positifs lexicaux (III.6).  
* Comment la consolidation légère et la consolidation lourde décident où fractionner un nœud devenu trop long lors de la digestion de ses post-scriptums (III.5, III.6).  
* Faut-il ré-agréger une portion de conversation récente immédiatement après un rebuild (avant que la zone conversation ne recommence à s'alimenter naturellement), et sous quelle forme — avec ou sans les incrustations de nœuds telles qu'elles étaient au moment où elles ont eu lieu (III.6).  
* Valeurs de N, M, P, Q, R, S\_max et S\_cible (III.9), et du paramètre correctif d'exposant sur les probabilités d'interruption LLM (III.2) — à déterminer empiriquement ; pour ce dernier, reste également à trancher s'il doit être global ou propre à chaque participant (un trait de personnalité impulsif/réservé pouvant justifier une valeur par participant).  
* Accès aux documents pour un participant humain (II.4).  
* Réconciliation du différé de frappe et de la granularité syllabique (II.5).  
* Format technique détaillé des schémas d'événements — types exacts, sérialisation, structure précise des annotations (I.2).  
* Rédaction et calibrage des consignes comportementales (Annexe B).  
* Séparation temporaire du groupe en sous-flux indépendants (ex. groupe de PJ qui se sépare en exploration) — besoin identifié, non couvert par le modèle actuel : l'aparté ne couvre que l'isolement piloté par le MJ, pas une divergence libre et prolongée. Non prioritaire : à inclure seulement si le coût de conception et d'implémentation reste faible, sinon à abandonner.  
* Détails de l'algorithme de consolidation lourde (III.5.a) — principe acté, mise en œuvre à spécifier.  
* Mécanisme d'analyse et de révision post-partie (validation de scénario, §0.4) — principe acté (cycle écriture → maîtrise test → analyse → révision), détails à spécifier.  
* Évolution de l'état du monde dans le temps — à trancher si le graphe de connaissance du MJ (III.5.c) suffit tel quel, ou si ce besoin appelle une extension du modèle de nœud (notion d'historique d'état, distincte des métadonnées de souvenir en III.5.a).

## **Annexe D — Pistes explorées et écartées**

Modèle alternatif « un flux par joueur \+ monde persistant » (façon MUD textuel) — exploré et écarté : jugé être un projet différent, entraînant la perte de la mécanique de dialogue en temps réel synchrone qui est l'objectif central de ce projet (§0.1).

