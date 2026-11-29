# Expérience : où le tokenizer place les espaces

But : savoir si le tokenizer du modèle servi attache l'espace au début du
token qui suit (« ▁mot », « Ġmot ») ou à la fin du précédent, pour choisir où
couper le pré-remplissage et les morceaux tokenisés à part (conception 7.3).

`jonction.py` mesure l'effet, sur ce que répond le modèle, des coupures de
tokens du participant LLM : la jonction entre les consignes et la suite du
gabarit, et la tokenisation par morceaux en général (docstring du script).

## Lancer

Serveur lancé (`doc/serveurs.md`), depuis la racine du dépôt :

```
python exps/tokenisation/espaces.py [--url http://localhost:30000]
python exps/tokenisation/jonction.py --fiche data/modeles/muse-glimmer-30b.toml [--consignes …] [--profils …] [--reglages data/reglages/essai-c15.toml] [--seule D6]
```

## Ce qui est mesuré

Le découpage en tokens de quelques textes (avec ou sans espace finale, une
balise, un marqueur), par `/tokenize` et `/detokenize` du serveur.

## Résultat (13 novembre 2026, Gemma 4 26B A4B)

Le tokenizer attache l'espace au début du token (`'Je' | ' pense' | ' que'`) ;
« que » et « que » précédé d'une espace sont deux tokens différents, et un
texte qui finit par une espace se termine par un token espace isolé. Le
pré-remplissage finit donc à la fin d'un mot, sans espace, et le transcript
est tokenisé mot par mot, chaque mot avec les blancs qui le précèdent
(détail : `exps/qualite_jeu/README.md`, « Espaces »).

## Muse Glimmer 30B INT4 (24 novembre 2026)

**Espaces** (job 277) : comme Gemma, l'espace est au début du token
(`'Je' | ' pense' | ' que'`). Mais le retour à la ligne se soude à la
ponctuation qui le précède : `' ?\n'`, `']\n'`, `'.\n'`, `'.\n\n'` ; seul
en début de texte, il reste à part (`'\n' | '[Y' | 'oko'`). Le participant
rattache les blancs au mot qui suit (`\n[Silence`) : à chaque fin de ligne du
transcript, il envoie `' ?'`, `'\n'`, `'['` là où le serveur, et
l'entraînement, ont `' ?\n'`, `'['`. La jonction des consignes (`.` puis
`\n\n` au lieu de `.\n\n`) n'est qu'un cas de ce découpage.

**Effet sur les réponses** (`jonction.py`, jobs 278 à 280 ; situations de
`discipline.py`, question `<agir>` à la dernière frontière, prompt de parole du
MJ). A' : les mêmes tokens renvoyés, le bruit du serveur ; J : l'en-tête
tokenisé d'un bloc, ce qui ne change qu'un token (`.\n\n`) ; C : tout le
prompt tokenisé d'un bloc.

| Textes | Version | Actions : VT moyenne (max) | Actions : écart de log-prob. max, moyen | Parole : VT moyenne (max) | Tokens différents |
|---|---|---|---|---|---|
| `data/` (v2, `liste_etat`) | A' | 0,011 (0,028) | 0,06 | 0,015 (0,020) | 0 |
| | J | 0,023 (0,051) | 0,17 | 0,050 (0,098) | 1 |
| | C | 0,058 (0,189) | 0,30 | 0,160 (0,292) | 8 (actions), 17 (parole) |
| `coupures15`, `question` | A' | 0,005 (0,016) | 0,06 | 0,012 (0,018) | 0 |
| | J | 0,013 (0,035) | 0,12 | 0,041 (0,049) | 1 |
| | C | 0,051 (0,226) | 0,44 | 0,226 (0,347) | 11 (actions), 18 (parole) |

VT : variation totale entre les distributions (actions renormalisées sur les
actions proposées ; parole : les 20 meilleurs premiers tokens).

- **Le token `.\n\n` seul** : un effet petit mais réel, deux fois le bruit sur
  les actions, trois à quatre fois sur le premier token de parole.
- **Les fins de ligne du transcript** pèsent bien plus, alors que les
  transcripts de ces situations sont courts (8 à 18 tokens différents) ; ils
  s'allongent en partie.
- **Début de parole** (job 280, D6 à D6c) : la fin de tour au premier token,
  qui fait les débuts de parole vides (`exps/qualite_jeu/`, Muse Glimmer),
  vaut 0,05 à 0,09 avec les tokens du participant, 0,03 à 0,08 avec J, 0,02 au
  plus avec C ; le premier mot change aussi (`' Par'` 0,51 au lieu de `' D'`
  0,28).

## La règle sur une partie entière (`regle.py`)

`regle.py` joue une partie de `demos/demo_llm.py` (options après `--`), garde
un prompt sur N parmi ceux envoyés au serveur et compare chacun à la
tokenisation de son texte d'un bloc (règle de la conception 7.3). Lancer, par
le relais : `{"script": "tokenisation/regle.py", "args": ["--tous-les", "15",
"--", "--fiche", "data/modeles/muse-glimmer-30b.toml", "--mj-llm", "--duree",
"45"]}`.

| Travail | Modèle, réglage | Prompts conformes | Tokens qui diffèrent | Écarts |
|---|---|---|---|---|
| 281 | Muse Glimmer, avant le réglage `saut_de_ligne` | 0 sur 33 | 393 | tous des sauts de ligne : `']'` + `'\n'` au lieu de `']\n'` (188 fois), etc. |
| 282 | Muse Glimmer, `saut_de_ligne = "fin"` | 32 sur 32 | 0 | aucun |
| 284 | idem, après les corrections de la relecture | 32 sur 32 | 0 | aucun (et plus d'avertissement du diagnostic du gabarit) |
| 285 | Gemma 4 26B A4B (NVFP4), `saut_de_ligne = "debut"` | 35 sur 35 | 0 | aucun |
| 300 | idem, génération continue (parole et pensée, d6618fe) | 55 sur 55 | 0 | aucun |

## Ce que la règle suppose du tokeniseur (`octets.py`)

`octets.py --fiche <fiche>` vérifie, par le service comme le participant
l'utilise : les caractères de la contrainte que le tokeniseur coupe en octets,
l'aller-retour `detokenize(tokenize(texte))`, et le découpage des blancs avant
un saut de ligne. Muse Glimmer, travail 283 :

- **Caractères coupés** : seulement des caractères rares, `Ì`, `Ò`, `Ù`, `Û`
  (aussi seul), `ÿ` après une espace, et l'espace fine U+202F après une espace.
  Les courants (`é`, `œ`, `…`, `’`, `«`) sont des tokens entiers. Le texte
  d'une pensée ne finit donc presque jamais par un caractère inachevé ; s'il
  le fait, ce caractère va à la portion suivante (conception 7.3).
- **Aller-retour** : exact sur tous les textes essayés (ponctuation précédée
  d'une espace, apostrophes, guillemets, espaces insécables, sauts de ligne).
- **Blancs avant un saut de ligne** : `'Vous \n<agir>'` donne `'Vous'`,
  `' \n'`, `'<'`… ; une espace va avec le saut de ligne qui la suit, ce que le
  réglage `fin` reproduit.

Gemma 4 26B A4B, travail 287 : il coupe les **espaces insécables**, U+00A0 en 2
tokens et l'espace fine U+202F (typographie française devant « ? ! ; : ») en 3
ou 4, lettres comprises ; aller-retour exact ; une espace avant un saut de
ligne reste un token à part (`'Vous' | ' ' | '\n'`), ce que le réglage
`debut` reproduit.

## Non-régression de Gemma (travaux 288 à 299)

Les questions d'action et les prompts de parole de toutes les situations de
`discipline.py`, assemblés par le code d'avant la règle (74d50dd, dans une
copie de travail temporaire) et par le code actuel, comparés token par token,
dans les configurations `data/` et `coupures15` + `question` :

- **questions d'action** : identiques, 1560 sur 1560 dans chaque
  configuration ;
- **prompts de parole** : 54 sur 58 diffèrent d'un token, tous au même
  endroit : quand la citation du pré-remplissage commence au milieu d'une
  ligne (`[MJ Vera parle] … la parole.`), l'ancien code tokenisait à part
  l'espace qui suit « … », puis « la » sans espace ; le texte entier donne
  « ` la` ». Un écart à la règle que celle-ci corrige.

Les probabilités de `discipline.py` sont identiques au centième entre les
deux versions en `data/` ; en `coupures15` + `question`, elles diffèrent
jusqu'à 0,48 sur 8 couples sur 49 (D1, D6b, D7, D11b), alors que les
questions sont les mêmes tokens : c'est le bruit du serveur (NVFP4), amplifié
par le cumul sur la fenêtre.

## Continuer au milieu d'un caractère (`octets_suite.py`)

La génération continue reprend les tokens bruts déjà générés ; s'ils finissent
sur les premiers octets d'un caractère écrit en plusieurs tokens, la génération
suivante doit commencer par les octets qui le complètent. Gemma 4 26B A4B,
travail 302 : le prompt finit par « Tu es vraiment sûr de toi » puis 1 ou 2 des
3 tokens d'octets de l'espace fine (U+202F : E2 80 AF) ; 6 tokens générés à
température nulle.

| Octets en suspens | Avec la contrainte de la fiche (jeu seul) | Sans contrainte |
|---|---|---|
| E2 | ` ?` : le caractère reste inachevé (`\ufffd ?`) | 80 89 puis `?` : U+2009 (espace fine **non** insécable) |
| E2 80 | `?` : inachevé (`\ufffd\ufffd?`) | 89 puis `?` : U+2009 |

- **Contrainte** : la grammaire repart de zéro à chaque génération et attend un
  début de caractère ; elle interdit les octets qui complètent un caractère
  entamé. Garder les octets en suspens laisserait un caractère invalide.
- **Sans contrainte**, le modèle complète bien un caractère, mais pas forcément
  un caractère permis : ici U+2009, hors du jeu de la fiche, au lieu de U+202F.

Travaux 303 et 304 : le serveur génère bien U+202F sous contrainte (contrainte
réduite à « U+202F puis ? » : ses trois octets puis `?`) ; avec la contrainte
de la fiche seule, le modèle préfère ` ?` (espace ordinaire). **Option retenue**
(conception 7.4) : les octets en suspens sont retirés, et la génération
suivante commence par un caractère de leur famille — les caractères permis dont
la tokenisation commence par ces octets. Chez Gemma, la famille de E2 comme de
E2 80 est `[U+202F]` (les autres caractères en E2 80 sont des tokens entiers) ;
une génération d'un token demandée en écrit alors 4 : le caractère entier, puis
`?`.
