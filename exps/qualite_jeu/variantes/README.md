# Variantes de consignes et de profils

Textes essayés dans les expériences de `exps/qualite_jeu/` et avec la démo
(`demos/demo_llm.py --consignes … --profils …`). Rien ici n'est retenu tant
que ce n'est pas passé dans `data/` : la référence reste
`data/consignes/v2.md` et `data/profils.md`, et la fiche du modèle garde
`forme_agir = "liste_etat"` et `exposant = 1.0`. L'en-tête de chaque fichier
(avant la première ligne `---`, jamais envoyé au modèle) dit d'où il part et
ce qui change ; le récit des essais et leurs résultats sont dans
`../README.md`, section « Vers une table à 5 LLM qui se tient ».

Chaque version de la série `coupures` reprend la précédente et n'en change
qu'un point, sauf mention.

## Consignes

### Premiers essais (12 et 13 novembre 2026)

| Fichier | Part de | Ce qui change | Issue |
|---|---|---|---|
| `consignes_v2.md` | `../consignes.md` | moment d'agir, « penser » réservé aux vraies réflexions, main levée pendant qu'on parle | retenue : devenue `data/consignes/v2.md` |
| `consignes_v3_qwen.md` | v2 | pour Qwen : laisser répondre celui qu'on interroge, ne pas réagir à chaque silence | Qwen écarté |
| `consignes_v4_q38.md` | v3 | pour Qwen3.8 : finir ses phrases | Qwen3.8 écarté |
| `consignes_v5a.md`, `consignes_v5d.md` | v2 | contre les répétitions (T11-T12) : `<parler>` réécrit ; « ne pas répéter » | sans effet net ; c'est le marqueur et le pré-remplissage qui ont réglé les répétitions |
| `consignes_v6.md` | v2 | description du marqueur `<ta parole>` | sans effet net |
| `consignes_v2_mj2.md`, `consignes_v2_mj3.md` | v2 avec section MJ | MJ : ne pas faire agir le personnage d'un autre, faire répondre celui à qui l'on parle, interpeller un joueur muet (mj3 : avec exemples) | sans effet net (M3, M4, M6) |

### Série `coupures` (13 au 15 novembre 2026)

Toutes visent la table à 5 LLM (Vera MJ, Yoko, Zorro, Xéna, Walter, scénario
du Sanglier Roux). À partir de `coupures5`, elles supposent la forme de
question `question` (`--forme-agir question`) ; les essais ont été faits
avec l'exposant 0,1 (`--exposant 0.1`) à partir de `coupures3`. Depuis le
29 novembre, ces options sont des réglages de jeu : la configuration
`coupures15` est `data/reglages/essai-c15.toml` (exposants par action à 0,1,
l'équivalent de l'ancien exposant global pour des actions peu probables).
Les noms courts `coupuresN` désignent `consignes_v2_coupuresN.md`.

| Fichier | Ce qui change | Pourquoi, et ce qu'on a vu |
|---|---|---|
| `consignes_v2_coupures.md` | savoir-vivre : laisser une phrase à qui vient de prendre la parole ; MJ : laisser finir puis donner la parole | boucle de coupures Vera-Xéna |
| `consignes_v2_coupures2.md` | savoir-vivre réécrit : une seule personne parle à la fois, couper est un acte fort qui se justifie, très impoli de couper qui vient de prendre la parole | ripostes C1-C2 à zéro ; la boucle repart quand même en partie |
| `coupures3` | silences valorisés (« c'est pendant un silence que chacun réfléchit ») | aucun effet sur la durée des silences |
| `coupures4` | main levée rare, pour une grande envie de parler ; une main levée a la priorité ; ligne « Main levée : … » décrite | plus aucune main levée en partie |
| `coupures5` | description de la forme `question` (transcript entre `<transcript>`, « Que fait … à cet instant précis ? », actions « immédiatement ») | avec la forme `question` : plus de coupures sur trois parties |
| `coupures6` | section MJ : devoir de donner de l'espace (reprendre qui parle trop, créer de l'espace pour qui n'ose pas) | le MJ ne reprend toujours pas un joueur envahissant (D6) |
| `coupures7` | paragraphe en tête du savoir-vivre : base commune, adaptable par la table | D1 (lever la main sur demande) toujours raté |
| `coupures8` | retire « pour répondre à une question […] on ne lève pas la main : on parle », qui contredisait le MJ | D1 passe quand le MJ interdit explicitement de parler sans lever la main |
| `coupures9` | « Lever la main : […] c'est une convention, que les participants peuvent remettre en question » | pas de différence nette avec coupures8 |
| `coupures10` | « Une main levée le reste : on la baisse quand on a obtenu la parole, quand on y renonce, ou quand on le souhaite tout simplement » | l'exercice minuté (D9) reste raté ; une main levée pendant que le MJ parle reste levée (D10) |
| `coupures11` | restructuration : « Ce que tu cherches à faire » ; « la réponse la plus probable est donc très souvent « ne rien faire » » ; « contrat de jeu » partagé par tous ; sections joueur et MJ réduites à une phrase ; ce qui ne concerne que le MJ passe dans son profil | à utiliser avec `profils_coupures5.md` |
| `coupures12` | contrat : le MJ tient le rythme ; le joueur décide des intentions de son personnage, le MJ de ce qui arrive vraiment (porte qui résiste, parole mal formulée) | |
| `coupures13` | un extrait de partie commenté (« → Bien… », « → À éviter… ») dans chaque section de rôle ; noms inventés ; exemples génériques remplacés pour éviter les tests | les exemples génériques n'auraient pas dû changer : voir coupures14 |
| `coupures14` | coupures13 avec les exemples génériques rétablis (« L'aubergiste vous répond », « j'ouvre la porte », lever la main avant de parler, vote à main levée) | consignes écrites pour la partie, pas pour les tests |
| `coupures15` | « Penser » réécrit (penser avant de parler est naturel, prépare la parole) ; un silence est l'occasion de penser | dernière version : plus de pensées, effet faible sur les silences |

## Profils

| Fichier | Part de | Ce qui change |
|---|---|---|
| `profils_sans_relance.md` | — | identique à `../profils.md` (Yoko et Zorro, premier jet du 12 novembre) ; antérieur à la série `coupures` |
| `profils_coupures.md` | `data/profils.md` | Xéna, coupée à son tour, laisse finir avant de répliquer |
| `profils_coupures2.md` | précédent | Xéna sans « parle fort et vite » (rien de ce qui se perçoit dans le transcript) |
| `profils_coupures3.md` | précédent | plus de main levée par habitude : Yoko « attend qu'on ait fini pour parler », Walter « attend son tour » |
| `profils_coupures4.md` | précédent | Xéna « audacieuse » sans « impatiente », « s'emballe parfois » au lieu de « facilement » |
| `profils_coupures5.md` | précédent | Vera reçoit ce qui ne concerne que le MJ (notes dévoilées au fil du jeu, descriptions orales, faire arriver quelque chose quand la scène s'enlise) ; va avec coupures11 et suivantes |

## Autres fichiers

- `consignes_ben01.md`, `profils_ben01.md`, `gemma-4-26b-a4b_ben01.toml` :
  essais de Benjamin à partir de coupures15 (non décrits ici).

## Règles suivies pour écrire ces textes

- Les consignes s'écrivent pour la vraie partie, sans les tests en tête : on
  garde les meilleurs exemples même s'ils ressemblent à une situation de test.
  Ce sont les tests qui doivent aller au-delà des exemples cités (voir les
  situations D11 à D13 de `discipline.py`).
- Aucun nom de participant ou de personnage des parties de test dans les
  consignes (la pensée d'exemple est celle de « Benjamin », les extraits
  commentés utilisent des noms inventés).
- Un texte de `data/` ne change qu'après validation par Benjamin : les essais
  restent ici.
