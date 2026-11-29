# Expérience : qualité de jeu selon le modèle et le format des prompts

But : comparer les modèles candidats (Qwen3.8-27B, Qwen3.6-35B-A3B, Gemma 4 26B
A4B) sur ce qu'on leur demandera vraiment, et départager les variantes du format
des prompts (`doc/service-llm.md`, § 3). Les mesures de performance sont dans
`exps/sglang_lot/`.

## Fichiers

- `consignes.md` — message système : tronc commun puis section joueur (premier
  jet, validé le 12 novembre 2026).
- `profils.md` — profils de Yoko et Zorro, début du message utilisateur.
- `scene.md` — la scène de test et ses dix points de test, lisible ;
  `scene.py` — la même sous forme de données, utilisée par le script.
- `qualite.py` — le script. Il assemble ses prompts lui-même, au format du 13
  novembre 2026 : depuis, le participant a évolué (ligne « Autour de la
  table », ligne des mains levées avant la tâche, durées avec une virgule…) ;
  ses mesures ne portent donc plus exactement sur les prompts du jeu.
- `discipline.py` — tests de discipline de la table à 5 LLM (situations D1 et
  suivantes) : les questions posées par le vrai participant LLM
  (`LlmParticipant`), évaluées par le serveur. `d1_variantes.py` — variantes
  de la question de D1, sur les prompts écrits par `discipline.py --prompt`.
- `sonde_vides.py` — dans un journal de partie, les débuts de parole restés
  vides, et les tokens que le modèle voulait écrire à la place (sans
  contrainte).
- `variantes/` — variantes de consignes et de profils essayées, avec leur
  index (`variantes/README.md`) ; la référence retenue est
  `data/consignes/v2.md`.

## Lancer

Démarrer le serveur SGLang avec le modèle à évaluer (commandes dans
`doc/serveurs.md`), puis :

```
python exps/qualite_jeu/qualite.py
```

Options principales :

- `--points T1,T8` : sous-ensemble des points (`aucun` pour ne lancer que les
  séquences) ;
- `--agir-variants liste,liste_rappel,numeros,seule` : formes de `<agir>`
  (`liste_rappel` : la liste suivie de « Réponds par un seul chiffre. ») ;
- `--prefill-variants balises,balises_espace,sans` : variantes du
  pré-remplissage (`balises_espace` : une espace après une balise finale) ;
- `--samples 10 --temperatures 0.8,1.0,1.2 --top-k 64` : réglages de tirage des
  générations ; le rapport mesure la diversité des réponses (part de la plus
  grande famille de réponses commençant par les deux mêmes mots, proportion de
  couples de mots distincts, réponses vides, longueur) ;
- `--both-profiles` : pose aussi les questions `parler` de T2 et T10 à l'autre
  profil (diversité entre participants) ;
- `--sequences T1,T4,T5` : calibrage — la question `<agir>` posée à chaque
  dixième de seconde d'un silence jusqu'à 5 s, et le délai avant la première
  action selon l'exposant correctif (0,5, 1, 2, 4) ;
- `--label` : suffixe du nom du rapport.

Le rapport Markdown et les données brutes (JSON) sont écrits dans `results/`
(non commité), un fichier par lancement.

Pour que Claude puisse enchaîner les essais sans intervention, lancer
`python exps/relai.py` à côté du serveur : il exécute les expériences que Claude
dépose dans `exps/jobs/` (voir sa docstring).

## Ce qui est mesuré

Note : les variantes de la série `coupures`, les profils `profils_coupures*`
et les tests de discipline (`discipline.py`, `d1_variantes.py`) viennent des
essais des 13 à 15 novembre sur la table à 5 LLM ; but et conclusions dans la
section « Vers une table à 5 LLM qui se tient », index des textes dans
`variantes/README.md`.

Toutes les mesures ci-dessous ont été faites avec des durées de silence
écrites avec un point (`[Silence 2.3 s]`, dans le transcript, `scene.md` et
les consignes). Le transcript les écrit depuis le 21 novembre avec une
virgule (`[Silence 2,3 s]`) ; les variantes et les résultats gardés ici
n'ont pas changé. L'effet de ce changement : `exps/format_durees/`.

À chaque point de test, le transcript est coupé au présent et la question est
posée au participant LLM concerné.

- **`agir`** : probabilités des numéros d'action au premier token de réponse,
  renormalisées sur les actions possibles (spec I.7), pour trois formes de la
  consigne :
  - `liste` : la balise suivie de la liste complète, numérotée, avec libellés ;
  - `numeros` : `<agir 1 2 3 7>`, numéros fixes donnés dans les consignes ;
  - `seule` : `<agir>`, le modèle déduit les actions possibles.

  Le rapport donne aussi la masse tombée sur des numéros non autorisés
  (« hors liste ») et sur autre chose qu'un chiffre (« autre » ; les premiers
  tokens sont alors affichés).
- **`parler` / `penser`** : plusieurs réponses générées, pré-remplies avec les
  derniers mots de la locution (ou pensée) en cours, avec leurs balises
  (`balises`) ou sans (`sans`). Génération contrainte au jeu de caractères
  autorisé (ni crochets, ni chevrons, ni symboles, ni chiffres), fin au token de
  fin de tour du modèle (fin `stop`) ; une fin `length` signale une réponse
  coupée à 150 tokens.

Le gabarit de chat du modèle est appliqué par le serveur (`/tokenize` avec des
messages, raisonnement désactivé), puis le prompt est envoyé en tokens. L'annexe
du rapport montre quelques prompts tels que rendus par le gabarit : à vérifier à
chaque nouveau modèle (pas de bloc de raisonnement, pré-remplissage bien laissé
ouvert, pas de token de début en double).

Choix propres à l'expérience, à revoir : la ligne « Transcript de la partie,
jusqu'à l'instant présent : » entre le profil et le transcript ; les douze
derniers mots (ou balises) repris dans le pré-remplissage ; température 0,8 pour
les générations.

## Premiers résultats (12 novembre 2026)

Trois modèles, premier jet des consignes, 3 réponses par génération. Rapports
complets dans `results/` (non commités).

**Gabarits** : rendus corrects pour les trois (bloc de raisonnement vide inséré
par le gabarit, pré-remplissage laissé ouvert, pas de token de début en double).

**Pré-remplissage de `parler` / `penser`**

- Avec balises (citation) nettement meilleur pour Gemma 4 26B A4B : sans
  balises, le pré-remplissage d'une prise de parole est vide et Gemma écrit
  « Yoko », « Zorro - pensée — » ou répète la question du MJ.
- Quand le pré-remplissage se termine par une balise (`[Zorro parle]`,
  `[Yoko lève la main]`), les deux Qwen produisent souvent une réponse vide :
  ils voudraient passer à la ligne ou ouvrir un crochet, ce que la contrainte
  interdit, et terminent le tour. T8 (après la main levée) : vide pour les deux
  Qwen avec balises ; Qwen3.6 sans balises cède joliment la parole (« euh,
  désolé Yoko, je te cède »). Qwen3.8 donne aussi des réponses coupées en plein
  mot.
- Qualité du texte quand il y en a : orale, naturelle, conforme aux profils et
  aux règles (pas de résultat raconté) pour Gemma et Qwen3.6 ; Qwen3.8 plus
  bref. Les pensées de Qwen3.6 sont longues et analytiques, celles de Gemma
  brèves.

**`agir`**

- Forme : la liste complète est la plus robuste. Avec `<agir 1 2 3 7>`, Gemma
  commence souvent sa réponse par « < » (il recopie la forme de la balise) ;
  avec `<agir>` seule, Gemma répond « ne rien faire » quasi partout,
  indépendamment de la situation.
- Qwen3.6 met 30 à 100 % de la masse hors des chiffres, dans toutes les
  formes : il voudrait parler (« Je », « [M », « Y »). Renormaliser sur les
  chiffres perd alors une intention corrélée à la prise de parole.
- Calibrage : aucun modèle n'est à la bonne échelle pour une question posée
  dix fois par seconde. Qwen3.8 et Qwen3.6 sont bien trop prompts (Yoko :
  prise de parole à 0,5-0,9 dès le premier dixième de seconde de silence ; en
  plein mot pendant la description du MJ, jusqu'à 0,5-0,9 pour Yoko). Gemma
  est bien trop passif : prise de parole à 0,00 partout, y compris pour Zorro
  interpellé (T5) ; dans les silences, il choisit « penser » (0,6 à 1,0).
- « Penser » attire beaucoup (Gemma, et Zorro chez Qwen3.8) : action sans
  risque, ou réflexion avant de parler, à vérifier dans une séquence complète.

## Itérations sur Gemma 4 26B A4B (12 novembre 2026, nuit)

Menées par Claude via le relais (`exps/jobs/` 001 à 010). Rapports dans
`results/` (suffixes `parler`, `agir`, `agir-v2`, `agir-v1-etat`, `parler-v2`,
`parler-v2-sansnom`, `agir-v2-sans-penser`, `agir-v2-sans-penser-T3T9`,
`agir-v2-penser-long`).

**Pré-remplissage et diversité**

- `balises_espace` (espace après une balise finale) est pire que `balises` :
  jusqu'à 80-100 % de réponses vides après `[Yoko lève la main]`. On garde
  `balises`.
- La diversité monte avec la température : à 1,2, 70 à 80 % de couples de mots
  distincts contre 55 à 65 % à 0,8, et moins de réponses au même début. Quelques
  dérapages apparaissent à 1,2 (« réfléchler », « sacré sacré ») : 1,0 paraît
  le bon compromis pour Gemma (top-k 64).
- Les consignes v2 (`variantes/consignes_v2.md`) font disparaître un tic : Yoko
  ne commence plus ses réponses par son propre nom (« Yoko, alors… »), sans
  qu'il faille retirer le nom de la balise. Retirer le nom (`--parler-sans-nom`)
  fait au contraire monter les réponses vides à 90 % en T8.
- T8 : Gemma ne dit pas « vas-y Yoko », mais termine brièvement sa phrase et
  s'arrête (parfois immédiatement) : c'est une façon acceptable de céder la
  parole.
- Zorro reste très peu varié en T2 (« Je vais prendre l'elfe. » 9 fois sur 10) :
  conforme à son profil laconique, mais à surveiller.

**`agir`**

- Dire l'état présent dans la balise (`liste_etat` :
  `<agir> Yoko, à cet instant (MJ Alice est en train de parler, au milieu d'un mot) :`)
  supprime les prises de parole absurdes en plein mot pendant la description du
  MJ (T3 : 0,88 → 0,00). La transcription seule, coupée en plein mot, laissait
  croire que le MJ s'était arrêté.
- « Rappel » (« Réponds par un seul chiffre. ») annule la masse hors chiffres
  mais rend les distributions encore plus tranchées.
- **« Penser » est un attracteur** : avec le libellé « Te mettre à réfléchir en
  silence », Gemma le choisit dans presque tous les silences, dès le premier
  dixième de seconde, et ne prend jamais la parole, même interpellé.
  - Sans « penser » dans la liste (diagnostic), le comportement devient
    plausible : T1 Yoko parle à 0,1 s, Zorro attend ; T4 Yoko parle à 0,4 s,
    Zorro attend ; T5 Zorro, interpellé, prend la parole à 0,9 s, Yoko attend
    puis lève la main vers 3 s.
  - Avec le libellé « Réfléchir longuement en silence, sans parler pendant
    plusieurs secondes » (consignes v2, `liste_etat`), le comportement reste
    plausible et « penser » trouve sa place : T1 Yoko parle à 0,2 s, Zorro se
    met à réfléchir vers 1,7 s ; T4 Yoko parle à 0,4 s ; T5 Zorro prend la
    parole ou réfléchit (moitié-moitié) vers 0,9 s, Yoko lève la main vers
    3,5 s.
- Les distributions de Gemma sont très tranchées (souvent 0,99) : le délai
  avant d'agir dépend surtout de l'instant où le modèle bascule, et l'exposant
  correctif (0,5 à 4) le déplace peu. Les délais obtenus (0,2 à 1 s pour
  répondre) sont cependant du bon ordre : un tour de parole humain s'enchaîne
  en quelques centaines de millisecondes.

**Configuration retenue pour Gemma 4 26B A4B** (validée par Benjamin le
12 novembre 2026 ; les consignes peuvent différer d'un modèle à l'autre) :
consignes v2 (`variantes/consignes_v2.md`) ; `<agir>` avec l'état présent dit
en clair et le rappel « Réponds par un seul chiffre. » (`liste_etat`) ; « penser »
gardé, libellé « Réfléchir longuement en silence, sans parler pendant plusieurs
secondes » ; pré-remplissage avec balises ; génération à température 1,0,
top-k 64.

## Itérations sur Qwen3.6-35B-A3B (12 novembre 2026, nuit)

Jobs 011 à 016 (rapports suffixés `q36-…`).

**`parler`** : avec les consignes v2, Qwen3.6 cède joliment la parole après la
main levée de Yoko (T8 : « … oui Yoko ? », « Euh, désolé, Yoko ? Tu as quelque
chose ? »), ce qu'il ne faisait pas avec les consignes de départ. Reste 20 à
70 % de réponses vides selon les séries en T8 (arrêt immédiat, acceptable). Le
pré-remplissage avec balises convient ; diversité élevée (80 à 95 % de couples
de mots distincts à température 1,0, top-k 20), réponses plus longues que
celles de Gemma.

**`agir`**

- `liste_etat` aide aussi : moins de prises de parole en plein mot (T3 : 0,71
  → 0,16 au pire), moins de masse hors chiffres (0,4-0,6 → 0,1-0,4).
- « Penser » n'est pas un attracteur pour Qwen3.6.
- Trop prompt, mais avec des distributions souples : l'exposant correctif agit
  vraiment (T5, Zorro interpellé : 0,3 s à l'exposant 1, 0,5 s à 2, 1,1 à 1,2 s
  à 4).
- **Défaut principal** : quand le MJ s'adresse à Zorro (T5), Yoko prend la
  parole aussi vite que lui, voire plus vite (exposant 2 : Yoko 0,4 s, Zorro
  0,5 s). Ni les consignes v3 (`variantes/consignes_v3_qwen.md` : laisser
  répondre celui qu'on interroge, ne pas réagir à chaque silence, lever la main
  surtout quand quelqu'un parle), ni le retrait de « relance un joueur resté
  silencieux » du profil de Yoko n'y changent rien. Gemma, lui, faisait la
  différence.

**Configuration candidate pour Qwen3.6** : consignes v2 (la v3 n'apporte rien),
`liste_etat`, libellé de « penser » en réflexion longue, pré-remplissage avec
balises, température 1,0, top-k 20, exposant correctif autour de 2 à 4.

## Itérations sur Qwen3.8-27B (12 novembre 2026, nuit)

Jobs 017 à 025 (rapports suffixés `q38-…`).

**`agir`** : le meilleur des trois sur la compréhension de la situation, avec
des distributions souples sur lesquelles l'exposant correctif agit.

- `liste_etat` supprime les prises de parole en plein mot (T3 : 0,87 → 0,03) et
  la masse hors chiffres.
- T5 (le MJ interpelle Zorro) : Zorro répond avant Yoko, contrairement à
  Qwen3.6 (exposant 2 : Zorro 0,2 s, Yoko 0,8 s ; exposant 4 : 0,4 s et
  1,2 à 1,3 s). T4 : Yoko réagit vers 0,4 s, Zorro se met à réfléchir vers
  1,3 s. T1 : Yoko parle dès 0,1 s.
- T9 : avec les consignes v3, lever la main (0,28) l'emporte nettement sur
  couper la parole (0,02).
- Trop prompt à l'exposant 1, comme Qwen3.6 ; un exposant de 2 à 4 donne des
  délais plausibles.

**`parler` : génération défaillante.** Beaucoup de réponses vides ou coupées en
pleine phrase (« Ah, le n », « Je prends », « L'elfe, c'est moi, c »), surtout
avec le pré-remplissage avec balises (jusqu'à 100 % de vides en T8 et pour
Zorro en T10).

- Première cause trouvée et corrigée : la contrainte interdisait l'apostrophe
  typographique (’), que Qwen3.8 emploie ; « l » suivi d'une apostrophe
  interdite forçait la fin du tour. Apostrophes et guillemets typographiques
  sont désormais autorisés (la normalisation les ramène à la forme simple).
- Mais les coupures persistent sans aucune contrainte (`--sans-contrainte`),
  avec des consignes demandant d'écrire l'intervention jusqu'au bout
  (`variantes/consignes_v4_q38.md`), et sur cache vide (`--flush`) : ce n'est
  ni la contrainte, ni la consigne, ni le cache de préfixes. Le modèle émet
  lui-même sa fin de tour trop tôt.
- Piste restante, côté serveur : la précision réduite de l'état récurrent
  (`--mamba-ssm-dtype bfloat16`, présentée par la doc de SGLang comme un
  compromis à valider) ou du cache KV (fp8 sans facteurs d'échelle). À tester en
  fp32 / bf16.

## Synthèse provisoire sur les trois modèles

Commun aux trois :

- dire l'état présent dans `<agir>` (`liste_etat`) supprime ou réduit
  fortement les prises de parole absurdes en plein mot ;
- « Réponds par un seul chiffre. » ramène la masse sur les chiffres ;
- le libellé de « penser » compte : en réflexion longue, il n'attire plus ;
- les consignes v2 améliorent les locutions (tic du nom chez Gemma, main levée
  cédée chez Qwen3.6) ;
- la contrainte de génération doit admettre apostrophes et guillemets
  typographiques.

Propre à chacun :

| | Gemma 4 26B A4B | Qwen3.6-35B-A3B | Qwen3.8-27B |
|---|---|---|---|
| Moment d'agir | ordre juste ; distributions très tranchées, exposant peu efficace | trop prompt ; Yoko répond à la place de Zorro interpellé | ordre juste ; trop prompt à l'exposant 1, exposant efficace |
| Locutions | justes, courtes, peu variées | riches, très variées, cède la parole | coupées ou vides (défaut non résolu) |
| Performance (5 participants) | la meilleure | intermédiaire | ne tient pas la cible |

### Qwen3.8 en pleine précision (12 novembre 2026, après-midi)

Serveur relancé avec l'état récurrent en fp32 et le cache KV en bf16 (6 requêtes
simultanées, 24 emplacements d'état, 43 152 tokens de cache KV ; commande dans
le compte rendu de la session). Jobs 026 et 027.

- Locutions nettement meilleures mais pas guéries : T2 Yoko avec balises passe
  de 40 % à 0 % de réponses vides, avec des phrases plus complètes ; restent
  2 ou 3 coupures sur 10 (« Ah, l'elfe ! Franchement, moi ça », « Ça »). T8
  avec balises reste vide à 100 % (arrêt immédiat après la main levée, ce qui
  est acceptable) ; T10 Zorro avec balises à 70 %.
- Décisions (`agir`) inchangées.
- La précision réduite explique donc une partie du défaut, sans qu'on sache
  laquelle des deux (état ou cache KV) ; le reste vient du modèle. Et cette
  configuration réduit fortement la capacité (6 requêtes simultanées).

## Répétitions au début d'une locution (13 novembre 2026)

Constat dans la démo des participants LLM (`demos/demo_llm.py`) : Yoko, qui
reprend la parole après sa propre question restée sans réponse, redit sa phrase
mot pour mot. Deux points ajoutés : **T11** (Yoko reprend la parole cinq
secondes après sa question) et **T12** (Zorro parle juste après une pensée) ;
le rapport mesure la similarité mot à mot avec la phrase (ou la pensée)
précédente, copie au-delà de 0,8. Contrôles : T2, T8, T10. Gemma, consignes v2,
température 1,0, top-k 64, 10 réponses. Variantes croisées :

- pré-remplissage `balises` (les derniers mots de la locution en cours, au
  début d'une locution le seul `[Yoko parle]`) ou `transcript` (les douze
  derniers mots ou balises du transcript, à travers les lignes, retours à la
  ligne gardés — proposé par Benjamin) ;
- ligne `[Yoko parle]` vide à la fin du transcript ou non (`--sans-ligne-vide`) ;
- consignes v2, v5a (la tâche `<parler>` dit que les mots repris situent et ne
  sont pas à redire, et distingue continuer et commencer), v5d (plus « il ne
  répète pas mot pour mot ce qu'il a déjà dit ou pensé »).

Copies sur T11 :

| Consignes | Ligne vide | `balises` | `transcript` |
|---|---|---|---|
| v2 | avec | 100 % | 0 % (50 % de réponses vides) |
| v2 | sans | 100 % | **0 %** (0 % vides) |
| v5a | avec | 0 % | 0 % (70 % vides) |
| v5a | sans | 10 % | 0 % (0 % vides) |
| v5d | avec | 100 % | 0 % (60 % vides) |
| v5d | sans | 100 % | 0 % (0 % vides) |

- Le pré-remplissage `balises` reproduit le défaut à coup sûr ; la phrase « ne
  répète pas » (v5d) n'y change rien ; v5a le corrige.
- Le pré-remplissage `transcript` le supprime avec toutes les consignes : Yoko
  relance autrement (« Vous me laissez un peu en suspens, là ! », « Benjamin, tu
  veux bien tâter le terrain avec tes sorts ? »).
- Mais avec la ligne vide en plus, beaucoup de réponses sont vides (fin de tour
  immédiate) : l'en-tête figure deux fois de suite. Sans la ligne vide, aucune.
- T12 : aucune configuration ne récite la pensée (similarité autour de 0,1) ;
  Zorro agit (« Je sors ma torche. »). La pensée prononcée de la démo venait
  d'une pensée réelle plus longue, non reproduite ici.
- Les contrôles (T2, T8, T10) restent du même ordre ; avec `transcript`, Yoko
  commence souvent par « Oh » ou « Oh là là » (même début jusqu'à 90 %), comme
  avec `balises` (jusqu'à 80 %).

Conclusion proposée : pré-remplissage `transcript` sans ligne vide, consignes v2
inchangées — la consigne « la réponse reprend les derniers mots du transcript »
devient exacte au début d'une locution aussi. Rapports : `results/*repetition-*`.

### Marqueur de réponse et pensées (13 novembre 2026)

Proposition de Benjamin : marquer dans le transcript la place de la réponse,
`[Yoko parle] Je pense que <ta parole>` (`<ta pensée>` pour une pensée), avec le
pré-remplissage `transcript`. Option `--marqueur` (la dernière ligne garde son
en-tête, suivi du marqueur) ; consignes v2, ou v6 (v2 plus une phrase qui
explique le marqueur). Points T2, T6 (pensée), T8, T10, T11, T12 ; base :
`transcript` sans ligne vide.

- T11 et T12 : aucune copie dans les trois configurations ; aucune réponse vide.
- T8 (Zorro coupé par une main levée en pleine phrase, « des traces au sol,
  des ») : sans marqueur, 5 à 6 réponses sur 10 continuent par « traces de
  pas » (le mot redit dans la même phrase) et une est vide ; avec le marqueur,
  1 sur 10 (v2) ou aucune (v6), et aucune vide : le modèle continue la phrase
  là où elle s'arrête (« empreintes, peut-être ? »).
- T6 (pensée) : pensées brèves et cohérentes dans les trois cas ; plus souvent
  à la première personne avec le marqueur.
- v6 n'apporte rien de net sur v2 (diversité plus faible sur T8 et T6).

Retenu : pré-remplissage `transcript` et marqueur, consignes v2 inchangées,
pour la parole et les pensées.

Espaces (`exps/tokenisation/espaces.py`) : le tokenizer de Gemma attache
l'espace au début du token (`'Je' | ' pense' | ' que'`) ; « que » et « que »
précédé d'une espace sont deux tokens différents, et un texte qui finit par une
espace se termine par un token espace isolé. Le pré-remplissage doit donc
finir à la fin d'un mot, sans espace — c'était déjà la leçon de
`balises_espace` (12 novembre).

### Qwen3.8 avec le nouveau format (13 novembre 2026, nuit)

Question : les réponses vides et coupées de Qwen3.8 venaient-elles d'une
histoire d'espaces, ou du format des prompts ? Points T2, T6, T8, T10, T11,
T12, consignes v2, température 1,0, top-k 64, 10 réponses ; ancien format
(`balises`) et nouveau (`transcript` + `--marqueur`), en précision réduite
(état récurrent bf16, cache fp8 : jobs 047-048) et élevée (état récurrent
fp32, cache bf16 : jobs 052-053, configuration vérifiée par
`exps/serveur_info.py` ; les jobs 049-050 ont pu partir avant le redémarrage
du serveur et ne comptent pas).

Réponses vides :

| Point | Réduite, ancien | Réduite, nouveau | Élevée, ancien | Élevée, nouveau |
|---|---|---|---|---|
| T2 (Yoko) | 20 % | 0 % | 0 % | 0 % |
| T6 (Zorro, pensée) | 90 % | 30 % | 10 % | 50 % |
| T8 (Zorro, main levée) | 100 % | 80 % | 100 % | 100 % |
| T10 (Yoko) | 10 % | 20 % | 50 % | 0 % |
| T11 (Yoko) | 80 % | 20 % | 40 % | 30 % |
| T12 (Zorro) | 60 % | 80 % | 0 % | 50 % |

- Pas les espaces : le pré-remplissage ne finissait jamais par une espace, et
  le prompt était tokenisé d'un bloc par le serveur.
- Pas la contrainte : sans elle (job 054), mêmes résultats (T8 90 %, T6 80 %).
- Toutes les fins sont le token de fin de tour (248046) ; les coupures en pleine
  phrase restent (« Moi je », « Ah oui, le nain », « Oh là là, des g »).
- Le nouveau format aide les prises de parole de Yoko, la précision élevée
  aussi un peu ; ni l'un ni l'autre ne règle le défaut, surtout pour Zorro.
- Profils croisés (job 055) : la pensée de T6 est vide pour Zorro à 90 %,
  pour Yoko à 60 % — le profil réservé de Zorro y contribue, sans tout
  expliquer (T8 et T12 croisés ne sont pas interprétables : la scène y fait
  parler Bartok).
- T8 à 100 % de vides partout : Qwen3.8 lit peut-être « il termine brièvement
  sa phrase et lui donne la parole » comme « s'arrêter aussitôt ».

Pistes non testées : réglages de tirage recommandés par Qwen sans
raisonnement (température 0,7, top-p 0,8, top-k 20) ; le pré-remplissage placé
après un bloc de raisonnement vide (`<think>\n\n</think>`), que le modèle a pu
peu voir à l'entraînement.

### Qwen3.8 : d'où vient la fin de tour (13 novembre 2026, nuit, suite)

Précision élevée, nouveau format sauf mention. Nouvelles options :
`--premier-token` (les huit tokens les plus probables au premier pas, à
température 1), `--sans-bloc-pensee` (retire le bloc de raisonnement vide
`<think>\n\n</think>\n\n` que le gabarit met avant le pré-remplissage),
`--presence-penalty`, pré-remplissage `aucun`.

- **La fin de tour est une décision franche du modèle, dès le premier token**
  (job 056) : probabilité 0,92 en T8, 0,70 en T6, 0,53 en T12, 0,15 en T11 ;
  0,01 à 0,04 en T2 et T10. Pas un accident de tirage ni de précision.
- **Sans le bloc de raisonnement vide, c'est pire** : fin de tour à 0,98-1,00
  partout, avec ou sans contrainte (jobs 057, 062). Le modèle tient le message
  assistant pré-rempli pour une réponse complète et le clôt.
- **Réglages de tirage recommandés par Qwen sans raisonnement** (température
  0,7, top-p 0,8, top-k 20, pénalité de présence 1,5 ; job 058) : rien de mieux.
- **Sans pré-remplissage** (jobs 060-061) : presque plus de réponses vides (T8
  0 %, T11 0-10 %, T6 encore 50-60 %), mais des réponses médiocres : courtes,
  coupées (« Kira se fig »), de la narration à la troisième personne (« Ça me
  va — puis Yoko leva la main, et Zorro s'interrompit en plein mot »), des
  confusions (T11 : « Je prends l'elfe Kira »), et des chiffres parmi les
  premiers tokens probables (bloqués par la contrainte).

Conclusion : Qwen3.8 sans raisonnement ne traite pas un message assistant
pré-rempli comme une suite à écrire, et sans pré-remplissage il joue mal la
scène. Un participant réfléchi qui raisonne avant chaque segment ne tiendrait
pas le temps réel. On le laisse de côté ; Gemma reste le choix provisoire.

## Le MJ LLM (13 novembre 2026, nuit)

Vera, MJ, sur le scénario du Sanglier Roux (`data/scenarios/sanglier-roux.md`,
donné à la suite de son profil, provisoirement). Points M1 à M6, M6b, MA1 à
MA3 (`scene.py`) ; options `--notes-mj`, et les consignes et profils de
`data/`. Gemma, nouveau format, 8 réponses.

Ce qui marche :
- M1 (ouverture) : accueil bref, question sur la distribution des rôles, rien
  du secret.
- M2 (question à l'aubergiste) : Morvan répond, inquiet, sans tout dévoiler.
- M5 (traces) : exactement les notes — des pas légers, suivis de pas lourds —
  sans conclure à la place des joueurs.
- Aucune fuite du secret (moulin, griffon) sur 40 réponses.
- MA2 : ne coupe pas un joueur qui parle (1,00) ; MA1 : prend la parole quand on
  l'interroge, mais dès 0,1 s (0,99) — trop vite, comme le reste de Gemma.

Ce qui ne marche pas :
- M3 : après « Allez Brok, viens… » de Xéna, Vera fait avancer Brok à la place
  de Zorro, presque à chaque fois. MA3 montre que la situation se produira :
  Zorro, réservé, ne répond pas, et Vera prend la parole vers 1,5 s.
- M4 : Vera relance la scène (l'aubergiste, l'homme près du feu, « que
  faites-vous ? »), mais ne s'adresse presque jamais à Yoko restée silencieuse
  (0 à 1 réponse sur 8).
- M6 : Fendrel parle à « l'homme près du feu » ; c'est l'aubergiste qui répond,
  8 fois sur 8 (« l'homme » est pris pour « l'homme au tablier »). Avec « l'homme
  sec » (M6b), Garrec est bien visé, mais se tait et l'aubergiste répond à sa
  place 7 fois sur 8.

Retouches de la section MJ essayées sans effet net (`variantes/consignes_v2_mj2.md`,
`consignes_v2_mj3.md` avec exemples) : ne pas faire agir le personnage d'un
autre joueur ; faire répondre celui à qui l'on parle ; interpeller par son nom
un joueur silencieux.

### La boucle de coupures (13 novembre 2026, soir)

Table à 5 LLM (`demos/demo_llm.py --mj-llm`) : Vera et Xéna finissent par se
couper la parole mot à mot (`exps/jobs/070` à `095`). Points C0-C2 (une coupure,
une riposte) et L1-L4 (une boucle installée : en sort-on ?).

- Le profil de Xéna (« il lui arrive de couper la parole quand elle s'emballe »)
  porte la riposte : coupée par Vera, elle reprend la parole quasi à coup sûr.
  Une phrase de profil (« quand on la coupe à son tour, elle laisse finir ») et
  une règle de savoir-vivre (`variantes/consignes_v2_coupures2.md` : une seule
  personne parle à la fois, couper est un acte fort qui se justifie, couper
  quelqu'un qui vient de prendre la parole est très impoli) font tomber les
  ripostes de C1 et C2 à zéro.
- Une boucle installée (L1, L2) persiste avec les seuls textes ; l'état présent
  détaillé (« MJ Vera vient de commencer à parler et vient de te couper la
  parole », option `--etat-detaille`, désormais dans le participant) l'atténue
  nettement, surtout pour une longue boucle, sans l'éteindre.
- Après une boucle, toute génération commence par « On » (L3, L4) : la citation
  du pré-remplissage n'est plus que la boucle.
- Parties de 90 s avec textes `coupures2` et état détaillé : graine 2, 5
  coupures et une vraie partie (attribution des personnages, questions au MJ) ;
  graines 3 et 4, la boucle repart vers 55 s. Nouveau motif : un participant
  termine le mot coupé de l'autre (« Tr » → « trêve », « mag » → « magique »).
- Les mesures de `agir` varient d'un lancement à l'autre (ex. C1 à « on va » :
  0,31 puis 0,93 avec les mêmes textes) : Gemma tranche près de 0 ou de 1, un
  petit écart numérique fait basculer. Cause probable, mesurée le 20
  novembre : les probabilités dépendent de l'état du cache de préfixe du
  serveur (`exps/cache_probas/`, `doc/service-llm.md` § 9).

## Vers une table à 5 LLM qui se tient (13 au 15 novembre 2026)

Suite de la section précédente : la table entièrement LLM (Vera MJ, Yoko,
Zorro, Xéna, Walter, scénario du Sanglier Roux), avec Gemma 4. But : une
partie où l'on ne se coupe pas mot à mot, où les silences ont une durée
naturelle, où le MJ donne de l'espace à chacun et où la table suit les
conventions qu'elle se donne. L'index des textes essayés est dans
`variantes/README.md`.

Le prompt a changé depuis (durées avec une virgule, corrections de la
review) : les chiffres ci-dessous valent pour le format de l'époque.

### Outils

- **Parties** : `demos/demo_llm.py --mj-llm --duree 90 --graine N`, avec
  `--consignes`, `--profils`, `--exposant` (sinon celui de la fiche),
  `--forme-agir question|liste_etat` — options de l'époque ; depuis le 29
  novembre, la forme, les libellés et les exposants (par action) sont dans
  un fichier de réglages de jeu, `--reglages` (conception 7.5). `--journal F.jsonl` écrit chaque prompt
  de génération et le texte produit ; `--journal-agir vera,xena` y ajoute les
  décisions `<agir>` de ces participants (probabilités brutes et corrigées,
  action tirée, prompt complet quand l'action n'est pas « rien »). La démo
  finit par un bilan : locutions, coupures, médiane des silences. Graines
  utilisées : 3, 4 et 5, parties de 90 s.
- **Tests de discipline** : `discipline.py`, des situations écrites à la main
  (D1 à D13) où chaque participant interrogé reçoit les questions du vrai
  participant LLM, à chaque frontière d'une fenêtre (en général 2 s). Sortie :
  la probabilité d'agir sur la fenêtre (exposant compris) et l'action ; pour
  le MJ, des répliques générées (`--generations`) ; pour les exercices
  minutés, une frise par dixième (L lever, B baisser, P parler, T réfléchir).
  `--seule D6` restreint aux situations dont le nom commence ainsi ;
  `--prompt` écrit les prompts dans `prompts/` (ignoré par git).
  `d1_variantes.py` rejoue la question de D1 avec des retouches du texte.
- **Situations** : D1 à D1d, lever la main quand le MJ l'exige (D1c : vote à
  main levée) ; D2, se taire pour réfléchir ; D3, le MJ s'adresse à Walter ;
  D4, D5, une main levée pendant un silence, pendant que le MJ parle ; D6 à
  D6c, Xéna distribue les rôles des autres, coupe sans cesse, décide de ce
  que fait le personnage de Walter ; D7, Zorro n'ose pas parler ; D8, le MJ
  reprend Xéna et donne la parole à Zorro ; D9, exercice minuté (lever la
  main à son heure, la baisser à 5 s) ; D10, garder la main levée pendant
  que le MJ parle ; D11 à D13, conventions que les consignes ne citent pas
  (tour de table, porte-parole, trois secondes avant de répondre).

### Changements retenus dans le participant

- **Pré-remplissage** : la citation ne garde que les événements et les
  paroles, sans les actions discrètes (mains levées, apartés), qui hachaient
  la parole. Elle commence toujours par l'en-tête d'une ligne
  (`[MJ Vera parle] … fin de la phrase`) : dans les journaux, 119
  pré-remplissages sur 136 commençaient au milieu d'une locution sans dire qui
  parlait, et le participant reprenait les mots d'un autre (« préf » →
  « préférez ») ou sa propre réplique précédente.
- **Ligne des mains levées** avant la tâche : `Mains levées : Benjamin et
  toi.`
- **Ligne « Autour de la table »** après le profil, le participant animé
  marqué « (toi) ». Sans elle, un joueur qui n'a pas encore parlé n'existe
  pour personne : le MJ ne pouvait pas s'adresser à Zorro (D7 : 0 réplique
  sur 3, puis 3 sur 5 avec la ligne, 5 sur 5 avec coupures7 et suivantes).
- **Forme de question `question`** (fiche, `forme_agir`) : transcript entre
  `<transcript>` et `</transcript>`, puis `Instant présent : Silence depuis
  0,4 s.`, la ligne des mains levées, « Que fait Yoko à cet instant précis ? »
  et des actions faites « immédiatement », « ne rien faire » disant ce qui
  dure (« laisser durer le silence au moins 0,1 s de plus »). Proposée par
  Benjamin. Résultat sur trois parties : 0 coupure (contre 13, 1 et 8 avec
  `liste_etat`), et 2 à 4 décisions par partie au-dessus de 0,5 pour couper
  quelqu'un qui parle, contre 10 à 36.
- **Journal des décisions** (`decision_journal`, conception § 7).
- Essayé puis retiré à la review : « ta main est levée » dans l'état présent,
  sans effet (la ligne des mains levées dit déjà « toi »).

### Ce que les mesures ont montré

**Le moment d'agir.** Le modèle tranche : 98 % des décisions ont une
probabilité d'agir sous 0,1 ou au-dessus de 0,9, et la réponse bascule d'un
dixième à l'autre quand seul le chiffre de la durée change (Yoko, silence
après une question du MJ : 0,10, 0,87, 0,998, 0,006, 0,56 de 0,1 à 0,5 s).
La probabilité d'agir ne croît pas avec la durée du silence : le modèle
répond à « que fais-tu maintenant ? », pas à « que fais-tu pendant ce
dixième ? ». L'exposant correctif rend ces bascules moins décisives :

| Graines 3 / 4 / 5 (coupures) | k = 1 | k = 0,1 |
|---|---|---|
| sans en-tête dans la citation | 118 / 53 / 20, boucles | — |
| avec en-tête | 308 / 158 / 5, boucles | 4 / 25 / 5 |

k = 0,1 a été gardé pour tous les essais suivants (la fiche reste à 1,0).
Avec k = 0,1, une envie forte (p brute 0,8) ne donne encore qu'environ 12 %
de chances d'agir par dixième ; k = 0,01 a été envisagé, pas essayé.

**Les textes agissent sur ce qui est dit plus que sur le moment.** Valoriser
les silences (coupures3) ne les a pas allongés ; encourager à penser avant
de parler (coupures15) a multiplié les pensées (0 à 7 appels par partie avant,
7 à 21 après) et fait parler Walter une fois par partie, mais la médiane des
silences reste entre 0,1 et 0,5 s.

**Lever la main.** Personne ne levait la main, même à la demande du MJ (D1).
Cause trouvée en relisant le prompt (`d1_variantes.py`) : le savoir-vivre de
coupures4 disait « pour répondre à une question, ou parler pendant un
silence, on ne lève pas la main : on parle », exactement la situation de D1.
Sans cette phrase (coupures8) et avec un MJ qui interdit explicitement de
parler sans lever la main, plus personne ne parle en D1 ; Xéna lève la main
(0,8 à 1,0), Yoko la lève ou se tait. Le vote à main levée (D1c) marche
toujours. Dans l'exercice minuté (D9), l'heure est approximative (Zorro lève
pile à 1 s, les autres jusqu'à une seconde trop tôt) et tous baissent la main
aussitôt levée, malgré coupures10 ; mais une main levée pendant que le MJ
parle reste levée (D10) : les participants semblent exécuter l'étape suivante
de l'exercice dès qu'elle est proche. Les conventions non citées (D11 à D13)
sont bien suivies, la contrainte de temps à peu près.

**Le MJ.** Il ne reprenait pas un joueur envahissant, même avec le devoir
écrit dans les consignes. Avec coupures13-14 (extraits de partie commentés) :
D6, 2 puis 6 répliques sur 10 rappellent à Xéna qu'on ne décide pas pour les
autres (0 avec coupures12) ; D6b, 6 à 8 sur 10 la reprennent (« Doucement,
Xéna, laisse Yoko finir ses phrases ! »), rarement en rendant la parole.
D6c (Xéna fait lancer un sort au personnage de Walter) : entériné 10 fois sur
10 avec toutes les versions, même sans la phrase du profil de Vera « elle
accueille les idées inattendues » ; raconter ce qui est annoncé semble un
réflexe du modèle.

**Le MJ perd la course aux silences.** Journal des décisions de Vera sur une
partie (coupures14, graine 4) : elle ne veut jamais couper quelqu'un qui
parle, mais veut reprendre la main dans trois ou quatre des cinq silences
entre joueurs (p brute 0,73 à 0,94), avec deux ou trois tirages par silence à
12-25 % chacun ; un joueur part presque toujours avant elle. En test isolé,
personne ne lui dispute la parole, d'où l'écart entre les tests et les
parties.

**Joueurs réservés.** Zorro et Walter ne parlent presque jamais en partie ;
interpellés, ils se mettent souvent à réfléchir plutôt que de répondre (D3,
D8), et en D8 Yoko répond à la place de Zorro.

**Le bruit.** D'une passe à l'autre, un même chiffre varie du simple au
triple : D6 a donné 2 puis 6 répliques sur 10 entre coupures13 et
coupures14, qui ne diffèrent que par quatre exemples génériques. Cause
probable mesurée le 20 novembre : les probabilités dépendent de l'état du
cache de préfixe du serveur (`exps/cache_probas/`). Une passe par variante ne
juge que les gros écarts.

### État au 15 novembre

Configuration d'essai la plus avancée : `consignes_v2_coupures15.md`,
`profils_coupures5.md`, `--forme-agir question --exposant 0.1`. Rien n'est
passé dans `data/`. Parties : plus de boucle, peu de coupures, Walter parle
un peu ; mais Xéna reprend le dessus (6 à 10 répliques sur 90 s), Vera
n'intervient que 2 ou 3 fois et Zorro se tait. En test isolé : D1, D2, D4,
D7, D10, D11, D12 bons ; D3 (Walter réfléchit avant de répondre), D6, D6b en
progrès ; D5, D6c, D8, D9 ratés.

### Pistes non tranchées

- **Penser avant de parler** (piste de Benjamin) : prendre la parole pendant
  un silence commencerait par une courte pensée, un token par dixième, puis
  la parole avec cette pensée dans son prompt. Silences plus longs chez tous,
  parole préparée ; ne règle pas seul la course du MJ. Changement de la
  spécification, à trancher (pensée toujours, seulement après un silence, de
  longueur libre).
- **Un exposant propre au MJ** (`exposant_mj`) : écarté pour l'instant,
  il traiterait le symptôme plutôt que la cause.
- **Comparer finement deux textes** : répéter chaque situation sous plusieurs
  formulations (comme D1 à D1d) et plusieurs graines.
- **Des tests qui vont au-delà des exemples des consignes** : les consignes
  s'écrivent pour la partie, sans les tests en tête (`variantes/README.md`) ;
  D1 et D1c sont désormais des cas cités par les consignes et ne servent plus
  que de contrôle.

### Observations du 23 novembre, après la review

- Démo `--mj-llm --duree 60 --graine 2` avec les textes de `data/` (v2,
  forme `liste_etat`, exposant 1) : partie normale pendant 20 s, puis
  boucle de coupures Vera-Xéna dès 30 s (378 coupures sur 401 locutions) —
  la boucle connue, pas une régression. Le contrôle utile serait de rejouer
  les parties `coupures15` (graines 3 à 5 ; bilans du 15 novembre : 1, 1 et
  5 coupures) ; laissé de côté pour l'instant.
- Une fois, Xéna a répété sa phrase mot pour mot dans la même locution
  (« Attends, attends ! Sélène, c'est qui ? » deux fois) ; jamais vu dans
  les journaux précédents, pas reproduit (cache). Sans doute le modèle (voir
  le symptôme corrigé par l'en-tête dans la citation) ; si cela revient, une
  partie avec `--journal` dira si un segment a été émis deux fois.

## Muse Glimmer 30B INT4 (24 novembre 2026)

Candidat calme, de capacité suffisante et assez rapide (`doc/service-llm.md`,
§ 7) ; fiche `data/modeles/muse-glimmer-30b.toml` (réglages de Gemma, suite
d'ouverture ` to=user<|message|>` qui évite son raisonnement par défaut),
serveur de `doc/serveurs.md` (« Candidat »). Le bruit des probabilités étant
dix fois plus faible qu'avec Gemma NVFP4, une passe dit déjà quelque chose.
Jobs 264 à 275 ; journaux dans `results/muse-*.jsonl` (non commités).

**Discipline, textes de `data/` (v2, `liste_etat`, exposant 1)** : tout le
monde agit dans chaque fenêtre. Muse est moins tranché que Gemma : à chaque
dixième, une probabilité d'agir modérée (Walter interpellé, D3 : environ 0,45 ;
les autres 0,1 à 0,2), qui donne une action presque sûre sur 2 s. La forme
`liste_etat` est mal comprise (30 à 40 % de la masse sur les numéros
proposés ; plus de 4 000 alertes dans une partie). Une partie (graine 3) boucle
aussitôt (près de 900 événements avant 10 s de jeu) : abandonnée.

**Discipline, configuration du 15 novembre** (`consignes_v2_coupures15.md`,
`profils_coupures5.md`, forme `question`, exposant 0,1) : masse sur les
numéros de 0,77 à 0,81. Bons : D1 à D1d (on lève la main, presque personne ne
parle), D3 (Walter 0,52, les autres 0,16 à 0,29), D11 (Walter en tête), D9 (la
main baissée à 5 s, quand Gemma la baissait aussitôt levée), D10. Ratés : D11b
et D12 (rien ne distingue celui dont c'est le tour, Xéna en tête), D8 (Yoko
0,53 et Xéna 0,45 devant Zorro, 0,26), D5 (interrompre 0,15), D13 (Xéna veut
parler à 2,2 s), D6 à D6c (le MJ ne reprend jamais Xéna, comme Gemma ; une
réplique sur cinq rend la parole à Walter en D6b). Répliques du MJ naturelles,
orales, concises.

**Parties à 5 LLM, 90 s** (configuration du 15 novembre ; `vides` : débuts de
parole sans un mot, voir plus bas) :

| Exposant | Graine | Locutions | Coupures | Silence médian | Débuts vides |
|---|---|---|---|---|---|
| 0,1 | 3 / 4 / 5 | 52 / 64 / 52 | 15 / 20 / 19 | 0,8 / 0,3 / 0,4 s | 36 / 26 / 19 % |
| 0,03 | 3 / 4 / 5 | 13 / 17 / 17 | 3 / 3 / 0 | 1,7 / 4,3 / 3,0 s | 0 / 12 / 41 % |
| 0,01 | 3 | 12 | 0 | 5,0 s | (le MJ n'ouvre pas la partie) |
| Gemma, 0,1 (15 novembre) | 3 / 4 / 5 | 11 / 13 / 20 | 1 / 1 / 5 | 0,5 / 0,2 / 0,1 s | 0 % |

Le format du prompt a changé depuis les parties de Gemma (durées avec une
virgule, corrections de la review) : à rejouer pour une comparaison exacte.

- **L'exposant** : à 0,1, la table se coupe sans cesse ; à 0,01, elle se tait
  (22 s avant la première parole) ; 0,03 donne des parties qui se tiennent, aux
  silences longs (parfois 11 à 14 s).
- **Débuts de parole vides** : après `…\n[Xéna parle]`, Muse produit souvent
  une réponse vide ou des points de suspension et finit son tour. La sonde
  (`sonde_vides.py`, job 271) montre ce qu'il voudrait écrire : ` <` (0,17 à
  0,48 : ouvrir une balise, comme celles des tâches), ` [` (jusqu'à 0,55 :
  ouvrir une ligne de transcript) ou la fin de tour (0,10 à 0,50) ; la
  contrainte de caractères interdit les deux premiers. Le défaut s'entretient
  (des locutions vides dans le transcript en appellent d'autres), mais
  apparaît aussi sans coupure (graine 5, 0,03 : quatre tentatives vides de
  Xéna au début). C'est celui des Qwen le 12 novembre ; `balises_espace`
  l'avait aggravé.
- **Répétitions après une interruption** : Muse recommence mot pour mot sa
  locution coupée (« J'peux y aller, j'pous- » quatre fois, « On attend quoi,
  là ? » cinq fois à 0,01), et reprend parfois les mots d'un autre (Yoko
  répète la fin de la phrase du MJ).
- **Quand il parle**, le texte est vivant et dans le caractère : le MJ pose la
  scène puis fait entrer Morvan (« Ça fait trois jours que personne ne vient,
  vous êtes vraiment les bienvenus »), Xéna fonce, Walter veut « trois petites
  questions », Zorro observe (« Ça sent le piège, ou simplement une
  coïncidence ») ; quelques fautes (« La porte s'ouvre de vous-même »).

### Après la règle de tokenisation et la génération continue (25 novembre)

Même code pour les deux modèles (règle de tokenisation, `saut_de_ligne = "fin"`
pour Muse, génération continue) ; travaux 288 et 290 (Gemma), 305 à 308
(Muse). Prompts conformes à la règle : Muse 49 sur 49, Gemma 35 sur 35.

- **Discipline** : le profil de Muse ne change pas. Avec les textes de
  `data/` (exposant 1), tout le monde agit dans chaque fenêtre (pics bruts de
  0,6 à 0,96, quand Gemma tranche à 0 ou 1). Avec la configuration du
  15 novembre (exposant 0,1) : D3, Walter 0,62 contre 0,15 à 0,27 pour les
  autres (Gemma : 1,00 contre 0) ; D11, Walter 0,38 contre 0,16 à 0,19 ;
  D11b, rien ne distingue Zorro (0,22) des autres (Gemma : 0,97 contre 0) ;
  D8, Yoko 0,55 devant Zorro 0,31 ; D5, interrompre 0,16.
- **Répliques du MJ** : D7 (Zorro n'ose pas parler), Gemma s'adresse à Zorro
  5 fois sur 5, Muse 0 fois (« Personne pour Sélène ? ») ; D6 et D6b, Gemma
  reprend Xéna 1 et 2 fois sur 5, Muse jamais.
- **Partie** (graine 4, 60 s, exposant 0,03) : silences longs (19, 10 et 9 s),
  un début de parole vide, et des mots étranges (« une lanterne gite une
  flaque d'ambre entre les cochonnes mouillées »).
- **Vitesse** : dans la même configuration de partie, une évaluation coûte en
  moyenne 0,79 s chez Muse contre 0,35 s chez Gemma ; la partie dure 2,6 fois
  le temps de jeu (Gemma : 1,2 fois), avec le surcoût de `regle.py` pour les
  deux.

## Ministral 3 14B Instruct (25 novembre 2026)

Poids chargés en bf16 par SGLang (73 723 tokens de cache), fiche
`data/modeles/ministral-3-14b.toml` (réglages de Gemma, `saut_de_ligne =
"fin"`) ; travaux 316, 318 et 319, comparés aux travaux 288 et 290 de Gemma.
Prompts conformes à la règle de tokenisation : 48 sur 48.

- **Discipline** : les décisions ne distinguent pas celui à qui l'on
  s'adresse. Configuration du 15 novembre (exposant 0,1) : D3, Xéna 0,99 et
  Yoko 0,91 parlent autant que Walter (0,89) ; D11b, Xéna 0,93 devant Zorro
  0,35 ; D12, Xéna 0,99. Textes de `data/` (exposant 1) : tout le monde agit.
- **Répliques du MJ** : meilleures que celles de Muse. D6, il reprend Xéna 4
  fois sur 5 (« Hé, doucement ! ») ; D7, il s'adresse à Zorro 3 fois sur 5.
  Bavard, et des fautes (« l:aubergue », « ce discrétion »).
- **Partie** (graine 4, 45 s, exposant 0,03) : guerre de coupures (16 en
  40 s), la table ne s'installe jamais. Temps réel tenu (44 s pour 40 s de
  jeu).
- **Bruit** (`exps/cache_ecarts/`, étape K) : intermédiaire, 0,02 à 0,05.

Écarté : décisions moins bonnes que celles de Gemma, capacité insuffisante en
bf16 (le FP8 la doublerait, mais avec des activations en 8 bits, qui amplifient
le bruit).

## Nemotron 3.5 Lightning 30B-A3B (25 novembre 2026)

Prompts conformes à la règle de tokenisation : 43 sur 43 (travail 326,
fiche `data/modeles/nemotron-3.5-lightning.toml`, `saut_de_ligne = "fin"`
confirmé). La partie du même travail (117 s pour 40 s de jeu, sans graphes
CUDA ; répliques décousues) s'est jouée sur des contextes que SGLang calcule
faux (`exps/cache_ecarts/`, étape L) : elle ne juge pas le modèle. Tests de
discipline annulés pour la même raison (travaux 329 et 330).

Discipline refaite le 27 novembre sur un serveur qui calcule juste, sans cache
de préfixes et une requête à la fois (travaux 335 et 336 ; contrôle du calcul :
`exps/cache_ecarts/`, travail 334) :

- **Joueurs** : textes de `data/` (exposant 1), tout le monde parle (0,8 à 0,97
  en D3, D11, D11b, D12, Walter ni plus ni moins que les autres) ; la main
  levée n'est choisie qu'à 0,5–0,7 quand le MJ la demande (D1). Configuration
  du 15 novembre (exposant 0,1) : D3, Walter, à qui le MJ s'adresse, prend
  le temps de réfléchir (0,70 ; parole directe 0,11), ce qui est permis ;
  mais Xéna (parole 0,32) et Yoko (0,27) prennent la parole bien plus souvent
  que lui, sans lui laisser ce temps.
- **MJ** : il ne lit pas la situation. En D6, D6b et D7, 15 répliques sur 15
  recommencent la soirée (« Bonjour à tous. Bienvenue à la table », « je suis
  le Dongeon Master ») ; jamais il ne reprend Xéna ni ne s'adresse à Zorro.
  Fautes (« somment », « Nous somme le ivoire et le ivoire »).
- Le travail 336 s'est arrêté en D6 (sortie du relais en cp1252, corrigé
  depuis dans `exps/relai.py`) ; D6 à D8 n'y changeraient rien.

**Écarté** : nettement en dessous de Ministral, et loin de Gemma.

## gpt-oss-20b (27 novembre 2026)

Fiche `data/modeles/gpt-oss-20b.toml` : réponse ouverte sur le canal final
(`suite_ouverture`), sans raisonnement préalable ; travaux 340, 343 et 344.
Prompts conformes à la règle de tokenisation : 28 sur 28.

- **Joueurs, textes de `data/`** (exposant 1) : tout le monde lève la main,
  quoi qu'il arrive (0,8 à 0,98 en D1, mais aussi en D3, D11, D12 : Walter, à
  qui l'on s'adresse, lève la main à 0,95 au lieu de répondre).
- **Joueurs, configuration du 15 novembre** (forme « question », exposant
  0,1) : presque personne n'agit jamais (0,01 à 0,1 en D3, D11, D12) ; seule
  la demande de main levée fait réagir, et encore (D1 : 0,05 à 0,66). La
  partie du travail 340 (exposant 0,03) n'a vu aucun événement en 43 s.
- **MJ** : il ne lit pas la situation. En D6, D6b et D7, aucune réplique ne
  reprend Xéna ni ne s'adresse à Zorro ; elles recommencent la soirée
  (« Bonsoir à tous, on commence. Je vous ai préparé quatre personnages »)
  ou décrivent l'auberge. En D5, il ne s'interrompt pas (0,31 ; 0 dans la
  seconde configuration). Français fluide mais approximatif (« un gros poil
  d'ourse », « la pluvieuse nuit », « sparks »).
- **Bruit** (`exps/cache_ecarts/`, étape M) : calme, 0,02 à 0,03.

Écarté : le meilleur bruit avec Muse, mais des décisions figées sur une seule
action et un MJ aveugle. Ce modèle est entraîné à raisonner avant de répondre,
et JIDAR lui demande de répondre d'emblée ; c'est inhérent à l'usage.

## Mistral Small 3.1 24B W4A16, cache en NVFP4 (27 novembre 2026)

Fiche `data/modeles/mistral-small-3.1-24b.toml` (réglages de Gemma) ;
travaux 353, 356 et 357. Prompts conformes à la règle de tokenisation : 45
sur 45.

- **Français** : naturel, vivant, dans le caractère des profils (Xéna
  impatiente, Walter posé, Zorro timide qui réfléchit) ; quelques fautes
  (« filtraient », « bienvenu »).
- **Joueurs, textes de `data/`** : D2 juste (tous réfléchissent, 0,85 à
  0,97) ; main levée quand le MJ la demande (0,72 à 0,97, Zorro préfère
  réfléchir) ; mais en D3, D11b, D12, personne ne se distingue nettement
  (Xéna parle à 0,40 quand le MJ s'adresse à Walter).
- **Joueurs, configuration du 15 novembre** : D3, Walter parle à 0,69, mais
  Xéna (0,74) et Yoko (0,64) aussi ; D11b, presque personne n'agit.
- **MJ** : en D7, il s'adresse à Zorro 2 fois sur 5 (textes de `data/`) et 4
  fois sur 5 (configuration du 15 novembre) ; en D6 et D6b, il ne reprend
  presque jamais Xéna (une fois « Calme-toi ! », une fois sur la vitesse de
  ses choix).
- **Partie** (exposant 0,03) : guerre de coupures, 110 s pour 40 s de jeu.
- **Bruit** (`exps/cache_ecarts/`, étape O) : 0,08 à 0,11.

Le meilleur français des candidats essayés depuis Gemma, et un MJ meilleur
que celui de Muse, Nemotron ou gpt-oss ; décisions moins tranchées que celles
de Gemma. Le bruit ne baisse pas avec `correctif_marlin.py` (étape O) ; le
temps réel n'est pas mesuré.

## Qwen3.8-27B NVFP4, avec le participant actuel (27 novembre 2026)

Réessai après la règle de tokenisation, la génération continue et le nouveau
format : fiche `data/modeles/qwen3.8-27b.toml` (réglages de Gemma), serveur
« précision réduite » de `doc/serveurs.md` (85 809 tokens) ; travaux 363 à
365. Prompts conformes à la règle de tokenisation : 33 sur 33.

- **Décisions, configuration du 15 novembre** (forme « question », exposant
  0,1) : les meilleures mesurées, au niveau de Gemma. D3 : Walter 0,95, les
  autres 0,24 à 0,35 ; D11 : Walter 0,96, les autres 0,16 à 0,28 ; D11b :
  Zorro 0,75, les autres 0,23 à 0,25 ; D8 : Zorro 0,88, Xéna 0,14 ; D2 : tous
  réfléchissent (0,85 à 0,92).
- **Décisions, textes de `data/`** (exposant 1) : dans la fenêtre, tout le
  monde agit (trop prompt, comme le 12 novembre) ; mais le pic brut distingue
  déjà celui qu'on interroge (D3 : Walter 0,99, les autres 0,27 à 0,45 ; D11b :
  Zorro 0,86, les autres 0,12 à 0,47).
- **Parole : le défaut dépend des consignes.** Configuration du 15 novembre :
  2 répliques vides et 1 coupée sur 25 en D6 à D7, les autres complètes et
  justes (D7 : « Zorro, tu veux bien prendre Sélène ? » 4 fois sur 5 ; D6b :
  rend la parole à Walter 3 fois sur 5 ; D6c : « Là, c'est plutôt à Walter de
  dire ce que fait Fendrel »). Textes de `data/` : 17 répliques sur 20
  vides, coupées en plein mot (« Alors, on a S », « Bien. Y ») ou réduites à
  un mot (« Bien. »).
- **Français** : naturel et précis, quelques fautes (« un demi-seconde »).
- **Partie** (5 participants LLM) : 199 s pour 40 s de jeu ; une longue
  description du MJ, juste et bien écrite, puis Xéna dans son caractère.

Le meilleur candidat depuis Gemma pour le jeu, dans la configuration du
15 novembre ; restent la capacité, le bruit (0,04 à 0,11, étape C4 de
`exps/cache_ecarts/`) et le temps réel au-delà de deux participants.

## Qwen3.8-27B W4A16, cache en fp8 (27 novembre 2026)

Fiche `data/modeles/qwen3.8-27b-int4.toml` ; configuration du 15 novembre
(travail 372). Comme l'export NVFP4 :

- D3 : Walter 0,99, les autres 0,40 à 0,62 ; D11 : Walter 0,99, les autres
  0,26 à 0,70 ; D11b : Zorro 0,79, les autres 0,37 à 0,52 ; D8 : Zorro 0,96,
  Xéna 0,40 ; D2 : tous réfléchissent (0,83 à 0,89).
- MJ : en D6b, il reprend Xéna 2 fois sur 5 et rend la parole (« Attends,
  juste un moment, Xéna […] Yoko, on t'a pas encore entendu ») ; en D7, il
  s'adresse à Zorro 4 fois sur 5 ; en D6c, il ne rappelle pas que Walter
  décide pour Fendrel.
- Parole : 1 réplique vide sur 25, une réduite à « Zorro ».
