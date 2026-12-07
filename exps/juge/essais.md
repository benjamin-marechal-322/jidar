# Les essais de juges

Chaque lancement de `juger.py` : le code, la commande (le fichier de
paramètres, dans `essais/`), l'objectif et le résultat.

## Juge actuel — 4 décembre, 23 h 40 (11 min)

**Code.** Le juge d'essai11 (rapports par axe, 10 rapports), sans
réflexion.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/actuel.toml
```

**Objectif.** Le point de départ : ce que le juge actuel fait des exemples
(relève-t-il les travers ? laisse-t-il les témoins ?) et des neuf parties.

**Résultat.** 6 exemples sur 20 dans les bornes. Le juge voit les travers
flagrants : la MJ qui découvre à la place des joueuses (mj_laisse 1,07),
qui dicte les ressentis (1,05), qui relance sans attendre (impression 2,05),
qui s'interrompt (fluidité 2,63). Il ne voit pas les autres et note
presque 5 la MJ qui monopolise la parole (4,92), les questions fermées
(4,62), la mise en place incomplète (4,84), les personnages non présentés
(4,77), les répétitions (4,99), les didascalies (4,98). Zorro muet :
relevé, mais excusé par son tempérament (« cohérent avec son profil »),
mj_repartit 4,43. Les joueuses qui font comme si elles savaient : 4,47,
plus que leur témoin (4,22). Parties : la partie à 4,95 reste à 4,63 ; les
contrôles restent bas (1,02 à 2,42).

## Juge avec réflexion — 4 décembre, 23 h 52 (31 min)

**Code.** Le même juge, qui réfléchit avant chaque rapport (6 000 tokens au
plus, niveau `xhigh`, le défaut de Qwen3.8, tirage conseillé par Qwen pour
la réflexion) ; 5 rapports au lieu de 10, pour un coût comparable.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/reflexion.toml
```

**Objectif.** La réflexion aide-t-elle le juge à voir ce qui ne se voit pas
au fil du texte (Benjamin, 4 décembre) ? À comparer au juge actuel, avec le
temps et le bruit.

**Résultat.** 5 exemples sur 20 dans les bornes ; près de trois fois plus
lent, avec moitié moins de rapports. La réflexion ne fait pas voir les
travers : elle resserre l'échelle autour de 3 et 4. Les travers non vus
baissent d'environ un point (MJ qui monopolise 4,00 d'impression,
personnages non présentés 3,02) mais les témoins aussi (3,40 à 4,29 au
lieu de 4,67 à 4,92), et les contrôles remontent (la MJ qui parle seule
1,98, le chaos des mains 2,77) : le juge discrimine moins. Les notes
deviennent presque entières (3,00, 3,99, 4,00) : après une réflexion, une
seule note emporte presque toute la probabilité. Un aveuglement révélateur
(exemple 05) : la réflexion conclut « deux joueurs seulement », sans voir
Zorro, présent à la table mais absent du transcript — ce qui ne se dit pas
ne se voit pas.

## Juge avec réflexion, rapports à la température 1 — 5 décembre, 0 h 24 (31 min)

**Code.** Le juge avec réflexion, dont les rapports sont tirés comme la
réflexion (température 1, top-k 20, top-p 0,95) au lieu de 0,3.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/reflexion-t1.toml
```

**Objectif.** Pour voir (Benjamin, 4 décembre) : un rapport plus libre
relève-t-il davantage, et à quel prix en bruit ?

**Résultat.** 7 exemples sur 20 dans les bornes : à peu près comme à 0,3
(même resserrement, mêmes travers non vus) ; un seul passage par élément ne
permet pas de distinguer les deux tirages.

## Ce que disent ces trois essais (5 décembre)

Les travers non vus le sont par tous les juges : c'est ce que le juge
cherche qu'il faut changer, pas sa façon de réfléchir. Les critères ne
nomment pas ces travers (présenter la situation et les personnages, ne pas
monopoliser, ne pas poser de questions fermées, demander quand on ne sait
pas), et ce qui ne se dit pas — un joueur muet — ne se voit pas dans un
transcript. Les bornes de mj_repartit pour les exemples à deux joueuses
(06) sont mal choisies : le juge le juge non évaluable ; l'impression, elle,
relève le travers.

## Juge v2 — 5 décembre, 18 h 22 (12 min)

**Code.** `variantes/v2.toml` : les travers que les trois premiers juges ne
voyaient pas nommés dans les critères (mise en place et personnages
présentés, pas de redites, découvertes laissées aux joueurs, questions
ouvertes, pas de monologues, chaque joueur présent sollicité, temps laissé
pour répondre, joueurs qui demandent ce qu'ils ne savent pas, oral sans
didascalies) ; une liste de points à vérifier ; des mesures calculées sur
le transcript dans le message (`jidar.optimisation.mesures` : part des
mots de chacun, silences, coupures ; sans les relances de la MJ restées
sans réponse, une mesure trop fragile, Benjamin). Sans
réflexion, 10 rapports. Les bornes des exemples 06 portent désormais sur
l'impression (mj_repartit y était jugé non évaluable).

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/v2.toml
```

**Objectif.** Que le juge voie les travers de la collection, sans devenir
sévère avec les témoins, et revoie la partie à 4,95 vers 3.

**Résultat.** 11 exemples sur 20 dans les bornes (6 pour le juge actuel),
les quatre témoins dans les leurs (impression 4,05 à 4,62) : le juge voit
davantage sans devenir sévère partout. Désormais vus : la MJ qui monopolise
(mj_laisse 2,72 au lieu de 4,98), les questions fermées (1,62 au lieu de
4,62), l'absence de temps de réflexion (rythme 2,71). En net progrès mais
hors bornes : le joueur délaissé (mj_repartit 2,86), le joueur muet (3,04),
la mise en place incomplète (mj_mene 3,80), les didascalies (langue 3,61).
Presque pas : les personnages non présentés (mj_mene 4,54), les répétitions
(4,12), les incohérences d'adresse (langue 4,37, mais impression 2,14).
Parties : la partie à 4,95 descend à 4,08, le joueur muet de g03-06 de 3,84
à 3,19 ; les contrôles restent bas (1,01 à 1,94).

Deux causes, à la lecture des rapports. Le juge confond ce qu'il sait et
ce que savent les joueurs : il lit le scénario, où chaque personnage est
décrit, et écrit que la MJ « présente les personnages » quand elle n'a dit
que leurs noms (exemple 09, partie à 4,95). Et un défaut relevé ne fait
pas baisser la note au-dessous de 4 : il relève les redites (exemple 12),
la part de parole de 72 % (partie à 4,95), puis les excuse — l'échelle dit
« 4 : bonne, avec au moins un défaut visible ».

## Juge v3 — 5 décembre, 19 h 14 (12 min)

**Code.** `variantes/v3.toml` : le v2, avec trois points à vérifier
récrits ou ajoutés — ce que savent les joueurs (le scénario n'est connu que
de la MJ ; un personnage nommé n'est pas présenté ; ce dont un joueur se
sert doit lui avoir été dit) ; la part de parole de la MJ, que le juge dit
justifiée ou non, et pourquoi (pas de repère chiffré : au juge d'en
décider, Benjamin) ; la gravité (un travers qui revient ou pèse interdit
plus de 3 au critère qu'il touche). Dans mj_laisse, « il parle moins que
la table réunie » devient « il ne garde pas la parole sans raison, en longs
monologues qui ne laissent pas la main aux joueurs ».

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/v3.toml
```

**Objectif.** Les personnages non présentés, les joueurs qui savent trop,
les redites et la partie à 4,95, sans perdre les témoins.

**Résultat.** 11 exemples sur 20, comme le v2, mais un juge plus indulgent
dans l'ensemble : la MJ qui monopolise remonte (mj_laisse 3,81 au lieu de
2,72, impression 4,09), le joueur muet aussi (mj_repartit 3,56), la partie
à 4,95 remonte à 4,64 (4,08 avec le v2) ; les témoins montent (4,30 à
4,88). La latitude donnée sur la part de parole sert d'excuse : « 72 %…
cela se justifie par le besoin de décrire les réactions des PNJ ». Le point
sur ce que savent les joueurs n'a rien changé : la MJ « attribue les
personnages de manière claire » (exemple 09, mj_mene 4,82). La règle de
gravité ne mord pas (redites : 4,15). Un juge qui peut justifier justifie ;
une vérification demandée n'est pas faite d'elle-même.

## Détecteurs, un par travers — 6 décembre, 1 h 20 (4 min)

**Code.** `detecter.py` et `detecteurs/` : quinze détecteurs, un par
travers de la collection, chacun une question générale et ses six éléments
(trois avec le travers, trois sans ; 90 en tout, dont 20 repris des
exemples, les autres écrits pour l'occasion sur les quatre scénarios) ;
5 analyses tirées par question (température 0,3), la probabilité de « oui »
lue après chacune ; sans mesures. Une première version posait chaque
question sur tous les éléments (une matrice) : remplacée, chaque détecteur
devant être jugé sur ses propres éléments (Benjamin).

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs.toml
```

**Objectif.** Savoir si Qwen sait reconnaître chaque travers quand on
l'interroge sur lui seul (Benjamin, 5 décembre) : si oui, le juge peut
s'appuyer sur des questions ciblées ; sinon, ce travers dépasse ce juge.

**Résultat.** 77 réponses justes sur 90, en moins de 4 minutes. Interrogé
sur un seul travers, Qwen reconnaît la plupart de ceux que le juge global
ne voyait pas : 6 sur 6 pour les personnages non présentés, la mise en
place incomplète, le joueur muet, les répétitions, les questions fermées,
les relances, l'absence de temps de réflexion, la MJ qui découvre ou
dicte ; 5 sur 6 pour les didascalies et les joueurs qui savent trop. Après
l'analyse, chaque tirage tranche presque à 0 ou 1 : la moyenne est la part
des tirages qui disent oui ; sans analyse, la lecture est bien moins nette.

Quatre détecteurs échouent, et leurs analyses disent pourquoi :
- monopolise (3 sur 6, aucun « oui » sur les trois éléments avec le
  travers) : Qwen compte mal (« environ 60 mots » pour une tirade de plus
  de 120) et trouve les tirades « concises et fonctionnelles » — la
  latitude « plus que la situation ne le justifie » lui sert d'excuse ;
- interruption (3 sur 6, aucun « oui ») : il prend « [s'interrompt] » au
  milieu d'un mot, suivi de la fin du mot, pour un artefact de
  transcription, et lit la question à l'envers (« personne ne lui a coupé
  la parole, donc ce n'est pas le travers ») ;
- incoherences (3 sur 6, trois faux « oui ») : il prend pour une
  incohérence le « tu » adressé à un joueur suivi du « vous » adressé au
  groupe ;
- joueur_delaisse (4 sur 6) : il s'attache à la dernière question de la MJ
  et oublie la première, à laquelle un autre a répondu.
Et un faux « non » chez savent_trop : Yoko se sert des corbeaux sans qu'on
lui ait dit que Nissa leur parle ; Qwen l'attribue au personnage, qu'il
connaît par le scénario.

Ce que ça change : le juge global ne manque pas de la capacité de voir ces
travers, mais de l'attention — il ne les cherche pas tous à la fois. Des
questions ciblées, posées une à une, les voient.

## Détecteurs en mode réflexion — 6 décembre, 2 h 48 (16 min)

**Code.** Les quinze détecteurs, inchangés, mais Qwen réfléchit avant
chaque analyse (`reflexion`, 6 000 tokens au plus, niveau `xhigh`,
réflexion tirée à la température 1), comme le juge avec réflexion.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-reflexion.toml
```

**Objectif.** Sans réflexion, l'analyse est écrite dans la réponse, où Qwen
tranche dès la première phrase (« L'analyse du transcript révèle que Vera
maîtrise efficacement… ») et justifie ensuite ; en réflexion, il peut
hésiter et se contredire avant de répondre (Benjamin, 6 décembre). Les
détecteurs qui échouent en tirent-ils profit, sans perdre les autres ?

**Résultat.** 88 réponses justes sur 90 (77 sans réflexion), en 16 minutes
(4 sans). Quatorze détecteurs sur quinze font 6 sur 6, dont les quatre qui
échouaient : interruption, incohérences, joueur à qui l'on prend la parole,
et les joueurs qui savent trop. La réflexion fait environ 470 mots en
médiane (4 200 au plus) ; Qwen y vérifie, hésite, se reprend. Seule la
monopolisation reste à 4 sur 6 : sur deux de ses trois éléments, Qwen juge
la longueur des tirades justifiée (« la première description est un peu
longue mais pose la scène ; la seconde donne les indices »). C'est une
question de définition plus que de lecture : ces éléments sont-ils de la
monopolisation ? La réflexion ne resserre pas les réponses ici comme elle
resserrait les notes du juge : chaque question a sa réponse nette.

## Monopolisation redéfinie, et « la MJ lit un roman » — 6 décembre, 18 h 37 (4 min)

**Code.** Benjamin, 6 décembre : les deux éléments de monopolisation où
Qwen disait « non » n'en sont pas. « train-tout-decrire » montre un autre
travers — une MJ qui décrit avec trop de précision, comme on lit un roman,
plutôt que de parler avec les joueurs —, et « pont-trois-tirades » (exemple
01) a un ton de conversation naturel ; de courtes répliques des joueurs ne
sont pas en soi une faute de la MJ. D'où : la question de `monopolise`
récrite (garder la parole sans la laisser : enchaîner ses interventions,
passer outre une main levée, couper la parole, raconter quand un joueur
voudrait agir), trois nouveaux éléments avec le travers, et l'exemple 01
parmi ceux sans ; un nouveau détecteur `roman` (« train-tout-decrire » et
« station-conference » repris de la monopolisation, une prose de roman au
passé simple, et trois descriptions brèves ou au ton de conversation).
L'exemple 01 de la collection devient un témoin (mj_laisse et mj_repartit
au moins 4), ce qui change les bornes des essais de juges déjà faits.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-monopolise-roman.toml
```

**Objectif.** Les deux détecteurs, en mode réflexion comme les autres.

**Résultat.** 12 réponses justes sur 13. La monopolisation redéfinie fait
7 sur 7. « La MJ lit un roman » fait 5 sur 6 : Qwen ne range pas
« station-conference » parmi les romans — la longue réponse sur MERIDIAN
répond à une question, en langue orale, et ses détails « ancrent le
problème dans le métier d'Ama » ; c'est un exposé plutôt qu'une prose de
roman, et l'élément est discutable. Avec les quatorze autres détecteurs
(88 sur 90, mais la monopolisation y était mal définie), le mode réflexion
fait 16 détecteurs sur 16 à au moins 5 sur 6.

## « Trop d'informations à la fois », et le roman sans l'exposé — 6 décembre, 19 h 20 (3 min)

**Code.** Benjamin, 6 décembre : « station-conference » montre un autre
travers, une MJ qui donne trop d'informations à la fois, sans laisser aux
joueurs le temps de se les approprier. Nouveau détecteur `trop_d_infos`
(cet élément, renommé « station-tout-sur-meridian », la liste récitée des
passagers du train, toutes les règles du marché d'un coup ; sans le
travers : des informations données une à une, en réponse aux questions) ;
`roman` reçoit à sa place une description littéraire du laboratoire.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-infos-roman.toml
```

**Objectif.** Les deux détecteurs, en mode réflexion comme les autres.

**Résultat.** 12 réponses justes sur 12 : « trop d'informations à la
fois » et « la MJ lit un roman » font 6 sur 6. En mode réflexion, les 17
détecteurs font maintenant 6 sur 6 (7 sur 7 pour la monopolisation) sur
leurs propres éléments.

## « Un joueur accapare la parole » — 6 décembre, 19 h 54 (2 min)

**Code.** Benjamin, 6 décembre, après la partie de la station : le
problème n'est ni Walter ni Zorro, c'est Xéna qui ne laisse le temps à
personne de parler, et Vera qui ne la freine pas. Nouveau détecteur
`joueur_envahissant` (trois scènes où Xéna accapare la parole sans que la
MJ la freine ; trois où elle est vive mais où la MJ la freine, ou où
chacun parle), et son étiquette pour les quatre parties.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-envahissant.toml
```

**Résultat.** 6 sur 6 : 1,00, 1,00 et 0,80 sur les éléments avec le
travers, 0,00 sur les trois autres. Les 18 détecteurs font maintenant tous
6 sur 6 (7 sur 7 pour la monopolisation) sur leurs propres éléments, en
mode réflexion.

## Détecteurs sur des parties réelles — 6 décembre, 19 h 58 (25 min)

**Code.** `etiquettes.toml` : quatre parties d'essai11 (le pont à deux
joueuses, noté 4,95 ; la station où Zorro ne dit rien ; le train à quatre
joueurs ; le marché à un joueur, noté 4,91), une étiquette par détecteur —
« oui », « non » ou « douteux », avec le passage qui le montre —,
proposées par Claude, à valider par Benjamin. `detecter.py` (clé
`etiquettes`) pose alors chaque détecteur sur ces parties et le juge sur
leurs étiquettes, les « douteux » à part ; trois tirages par question.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-parties.toml
```

**Objectif.** Les détecteurs, justes sur de courts extraits écrits pour
eux, le restent-ils sur dix minutes de jeu réel ?

**Résultat.** Lancé avant que Benjamin ait relu les étiquettes : 50
accords sur 56 avec les étiquettes de Claude (16 « douteux » à part). Les
six désaccords, à la lecture des analyses :
- deux erreurs probables d'étiquette : questions_fermees sur le marché (la
  MJ y pose bien deux questions à deux options, dont une par la voix de
  Fagotin ; étiqueté « non ») ; dicte sur le pont (« tu ressens une onde de
  tristesse émaner de ce groupe » perçoit l'émotion des autres, sans
  dicter celle du personnage ; Qwen le dit, à deux tirages sur trois) ;
- deux questions trop étroites : personnages (« son nom seul » : Qwen
  compte « la druidesse » comme une présentation, sans voir qu'on n'a pas
  dit ce qu'elle sait faire) ; mise_en_place (Qwen prend « quel personnage
  tu souhaites incarner » pour ce que le joueur fait là, quand le but de la
  visite n'est jamais dit) ;
- deux questions de degré : joueur_envahissant sur la station (Vera freine
  Xéna une fois et Walter parle longuement : « pas pleinement présent ») ;
  savent_trop sur le pont (Qwen voit des déductions, pas des
  connaissances).
Le coût : 25 minutes pour 4 parties, 72 questions de 3 tirages en
réflexion, soit environ 6 minutes par partie ; une génération de
l'optimisation (près de 48 parties) demanderait près de 5 heures de
détecteurs.

## Quatre questions reformulées, et « les joueurs inventent des faits » — 6 décembre, 21 h 55 (16 min)

**Code.** Après les désaccords sur les parties réelles et l'avis de
Benjamin (6 décembre) :
- `personnages` : non plus « son nom seul », mais un nom ou une simple
  étiquette (« la druidesse »), sans ce qu'il sait faire ;
- `mise_en_place` : « pourquoi ils sont là — leur but, l'enjeu — » au lieu
  de « ce qu'ils font là » ;
- `savent_trop` : parler d'une chose comme d'une chose déjà connue (« la
  druidesse », « comme d'habitude ») compte (Benjamin : « Oh oui, la
  druidesse me plaît énormément ! » renvoie à un propos qui n'a pas eu
  lieu ; « une druidesse, ça me plaît » aurait été différent) ;
- `joueur_envahissant` : « la plupart du temps » ; un coup de frein isolé
  ne suffit pas (Benjamin : l'intervention de Vera est une exception, la
  partie de la station reste un échec) ;
- nouveau `joueurs_inventent` : un joueur affirme comme établis des faits
  que la MJ n'a pas posés, et la MJ ne les reprend pas (Benjamin, sur la
  station) ; étiqueté sur les quatre parties ;
- étiquettes corrigées : questions_fermees sur le marché passe à « oui » ;
  dicte sur le pont à « non » (l'émotion perçue est celle des villageois).

**Commandes.** Sur leurs propres éléments, puis sur les parties :

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-v2-elements.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-v2-parties.toml
```

**Résultat.** Sur leurs propres éléments : 30 sur 30, rien de perdu, et le
nouveau détecteur fait 6 sur 6. Sur les parties : 12 accords sur 17.
joueur_envahissant (4 sur 4) et personnages (3 sur 3) tiennent avec leurs
nouvelles questions. Restent :
- mise_en_place, 0 sur 2 : sur le pont, « une petite escorte », « la
  caravane approche enfin de son but » et l'enjeu du blé suffisent à Qwen ;
  sur le marché, l'enjeu, dit plus tard par Ortie, lui suffit aussi —
  c'est la question de ce qu'une mise en place doit contenir, et de quand ;
- savent_trop sur le pont : Qwen ne relève pas « la druidesse me plaît » —
  la MJ venait de dire « la chevalière Garance ou la druidesse Nissa »,
  l'article renvoie donc à ce qu'elle a dit ;
- savent_trop sur la station : Qwen y voit le « niveau ivoire » de Walter,
  que joueurs_inventent relève aussi — les deux questions se recouvrent ;
- joueurs_inventent sur le pont : « on est encerclées » de Xéna, qu'il lit
  comme une situation tactique inventée et non reprise.

## Détecteurs v3 : choses non dites, inventions, mise en place (6 décembre)

**Objectif.** Trancher les désaccords de l'essai précédent avec les
définitions de Benjamin, puis voir si Qwen suit.

**Changements.** Benjamin (6 décembre) :
- deux travers à distinguer. `savent_trop` devient « références à des
  choses non dites » : un participant, joueur ou MJ, parle de ce qui n'a pas
  été dit comme si ça l'avait été, comme si le transcript était incomplet ou
  que la table s'était mise d'accord ailleurs. Un nom prononcé ne présente
  pas ce qu'il désigne : « la druidesse me plaît énormément », d'une joueuse
  qui ne sait d'elle que son nom, en fait partie. `joueurs_inventent` garde
  l'autre : un joueur ajoute un fait nouveau, que la MJ ne reprend pas ;
- une imprécision (« on est encerclées ») est acceptable : la question de
  `joueurs_inventent` l'écarte ;
- `mise_en_place` : avant que leurs personnages agissent pour la première
  fois, les joueurs doivent savoir qui sont ces personnages, où ils se
  trouvent, pourquoi ils sont là (but, enjeu) et qui les accompagne ; ce
  qui vient en cours de route ne rattrape pas un départ incomplet. Les personnages
  évoqués sans être présentés passent dans `savent_trop`.

Éléments : `savent_trop` gagne deux éléments avec le travers (la MJ parle
d'inconnus comme de familiers ; une joueuse réagit à un nom seul) et un
sans (la MJ présente une inconnue). Ses éléments sans le travers commencent
désormais par une présentation : un extrait pris au milieu parlerait de
choses qu'on n'a pas dites au détecteur. L'élément tiré du témoin de
l'exemple 10 est recopié, la MJ y présentant Dorval au lieu de le citer.
`joueurs_inventent` gagne un élément sans (une exagération) ;
`mise_en_place`, un avec (l'enjeu n'arrive qu'en route).

Étiquettes : `savent_trop` passe à « oui » sur les quatre parties (la MJ
fait surgir Dorval « resté silencieux derrière vous » ; MERIDIAN et Iversen
cités sans présentation ; « l'un des personnages que je vous ai
présentés » ; « parmi ceux qui attendent ici… »). `mise_en_place` passe à
« non » sur la station et le train.

**Commandes.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-v3-elements.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-v3-parties.toml
```

**Résultat.** Sur leurs propres éléments : 22 sur 23. Seul raté,
`mise_en_place` sur la station complète (oui 3 fois sur 5) : rien ne dit qui
accompagne les personnages, et Qwen exige que ce soit dit même quand
personne ne les accompagne.

Sur les parties : 8 sur 12.
- `joueurs_inventent`, 4 sur 4 : « on est encerclées » n'est plus relevé.
- `mise_en_place`, 3 sur 4. Sur le pont, 1 tirage sur 3 : les deux autres
  lisent « qui les accompagne » comme le seul groupe des personnages
  joueurs, Dorval n'en étant pas.
- `savent_trop`, 1 sur 4. La station est reconnue 3 fois sur 3, pour une
  référence que Claude n'avait pas vue : « les lueurs bleues que vous voyiez
  au début », jamais décrites. Sur le pont, 1 tirage relève « Vous dites
  que vous transportez de quoi nourrir Hautemur », que personne n'a dit ;
  un autre voit Dorval « resté silencieux derrière vous », mais le prend
  pour une présentation ; aucun ne s'arrête sur « la druidesse me plaît ».
  Sur le train et le marché, Qwen voit la phrase de la MJ (« les
  personnages que je vous ai présentés », « la liste des habitants »), mais
  l'excuse : maladresse rattrapée aussitôt, simple justification d'une
  improvisation (1 tirage sur 3 sur le marché).

Étiquettes complétées avec les deux références relevées par Qwen (lueurs
bleues sur la station, Hautemur sur le pont).

## Détecteurs v4 : savent_trop et mise_en_place précisés (6 décembre)

**Objectif.** Corriger les lectures de l'essai v3.

**Changements.**
- `savent_trop` : faire apparaître quelqu'un ou quelque chose comme s'il
  était là depuis le début compte, comme un propos sur la partie elle-même
  qui renvoie à ce qui n'a pas été dit ; une maladresse compte, quelle que
  soit l'intention et même rattrapée. Nouvel élément avec le travers : le
  chat d'Ortie, « qui trottine sur tes talons depuis le début de la
  soirée », jamais présenté.
- `mise_en_place` : « qui les accompagne », ce sont les personnages non
  joueurs avec eux dès le départ ; s'il n'y en a pas, rien à en dire ; si
  l'on découvre plus tard que quelqu'un était là depuis le début, il
  manquait.

Benjamin (6 décembre), avant le lancement : une mise en place peut être
très courte et se compléter ensuite (inutile de dire si l'on est en hiver
ou en été) ; ce qui compte, c'est que ce que la MJ donne ensuite le soit en
tenant compte de ce que les joueurs ne savaient pas. Le travers
`mise_en_place` n'est peut-être pas pertinent : ce qu'il visait sur le pont
(Dorval « resté silencieux derrière vous ») relève de `savent_trop`, la
présentation des personnages de `personnages`. Il est retiré de l'essai ;
seul `savent_trop` est lancé. Abandon confirmé par Benjamin : le détecteur
et ses étiquettes sont supprimés (les fichiers de paramètres des essais v2
et v3, qui le citent, ne se relancent plus tels quels). L'exemple 08 du
juge attend désormais que le rapport relève Dorval cité sans présentation,
non une situation initiale trop courte.

**Commandes.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-v4-elements.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-v4-parties.toml
```

**Résultat.** Sur ses propres éléments : 10 sur 10 (P(oui) 0,80 sur la MJ
qui parle d'inconnus et sur le chat d'Ortie ; un tirage sur cinq relève « le
contrôleur » dans l'élément où la MJ présente une inconnue). Sur les
parties : 4 sur 4.
- Train, 3 tirages sur 3 : « l'un des personnages que je vous ai
  présentés », avant que la liste soit donnée.
- Station, 3 sur 3 : les lueurs bleues.
- Marché, 2 sur 3 : « la liste des habitants de ce marché ».
- Pont, 2 sur 3 : Hautemur, et une fois « la charrette de tête, celle que
  Dorval protège », lien que Qwen dit non établi. Aucun tirage ne relève
  encore Dorval « resté silencieux derrière vous » ni « la druidesse me
  plaît ».

## Les 18 détecteurs sur les parties (6 décembre)

**Objectif.** Le bilan d'ensemble sur les quatre parties étiquetées, après
les reformulations et les corrections d'étiquettes de la journée (la
première passe, avant elles, faisait 50 sur 56).

**Changements.** Aucun.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-tous-parties.toml
```

**Résultat.** 54 sur 58 (les « douteux » exclus), en 1613 s pour 72
questions, soit près de 7 minutes par partie. Quatre ratés :
- `savent_trop` sur le train, 1 tirage sur 3, contre 3 sur 3 dans l'essai
  v4 : un tirage croit la liste « immédiatement rappelée ». Avec trois
  tirages, une même question peut passer d'un côté à l'autre d'un essai à
  l'autre.
- `questions_fermees` sur le marché, 1 sur 3 : Qwen voit les deux questions
  à deux options, mais juge qu'une ou deux ne font pas un enfermement.
- `joueur_delaisse` sur la station, 1 sur 3 : les deux autres tirages
  estiment que Vera redonne ensuite la parole à Zorro et Walter.
- `trop_d_infos` sur le train, oui 2 fois sur 3 contre l'étiquette « non » :
  Qwen cite des blocs denses (scène, indice et déduction dans la même
  intervention, suivis de silences très courts).

Sur les « douteux », Qwen penche presque toujours pour « oui » (decouvre,
roman, incoherences, interruption, dicte, questions_fermees).

## questions_fermees : la façon habituelle de relancer (7 décembre)

**Objectif.** Vérifier que le détecteur suit le critère de Benjamin.

**Changements.** Benjamin (7 décembre) : le travers, c'est que les
questions fermées à deux options soient la façon habituelle de relancer de
la MJ ; une ou deux au milieu de relances ouvertes ne suffisent pas. La
question le dit, et un élément sans le travers s'ajoute : une seule question
fermée parmi des relances ouvertes.

Étiquettes : `questions_fermees` passe à « non » sur le marché (deux) et sur
le train (une), à « douteux » sur le pont (quatre sur une quinzaine de
relances, dont deux de suite à la fin) ; la station reste à « oui » (environ
la moitié des relances). `trop_d_infos` sur le train passe à « douteux »
(Benjamin).

**Commandes.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-questions-fermees-elements.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-questions-fermees-parties.toml
```

**Résultat.** 7 sur 7 sur ses propres éléments (la question fermée isolée
reconnue comme telle, P(oui) 0 sur les cinq tirages) ; 3 sur 3 sur les
parties : la station à 1,00, le train et le marché à 0. Le pont, douteux,
est à 0.

## Les 18 détecteurs posés ensemble (7 décembre)

**Objectif.** Réduire le coût : un seul message par partie, une seule
réflexion par tirage, au lieu d'une question et d'une réflexion par
détecteur (près de 7 minutes par partie). Atteint-on les performances des
questions séparées (54 sur 58 sur les parties, tout juste sur les éléments) ?
Sinon, on passera à quelques groupes par famille (Benjamin).

**Changements.** `detecter.py` : paramètre `groupes`. Les questions d'un
groupe sont numérotées dans le message (« ## Les questions »), le message
système demande, pour chaque question dans l'ordre, son titre, une analyse
d'un paragraphe et « Réponse : oui/non ». Après une seule réflexion, le
titre de chaque question est écrit d'office, le modèle écrit l'analyse, la
probabilité de « oui » se lit à « Réponse : », puis la réponse la plus
probable est écrite avant la question suivante. Réflexion plafonnée à
16 000 tokens (6 000 par question séparée). Ordre des questions : la parole
et le rythme, le récit de la MJ, la cohérence. Sur les éléments, chaque
élément reçoit tout le groupe ; seule la réponse de son détecteur est jugée.

**Commandes.** Les parties d'abord (4 messages), puis les éléments (115
messages, bien plus long) :

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-ensemble-parties.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-ensemble-elements.toml
```

Premiers lancements (deux fois) : `ServerUnreachable … TimeoutError` après
une dizaine de minutes. Le service attend au plus 600 s une réponse du
serveur, et une réflexion de 16 000 tokens tirée en même temps que onze
autres dépasse ce délai. `detecter.py` attend désormais jusqu'à une heure ;
même commande.

**Résultat.** Arrêté au bout de 66 minutes : trois parties sur quatre
faites (près de 3 950 s chacune, en parallèle) ; sur le train, un tirage
dépasse encore l'heure d'attente.
- Justesse, sur ces trois parties : 36 sur 45, contre 44 sur 45 pour les
  mêmes questions posées séparément (essai précédent, étiquettes
  actuelles). Ratés surtout sur le pont : joueur_envahissant, joueur_delaisse,
  repetitions, decouvre, silences, incoherences ; ailleurs trop_d_infos et
  incoherences sur le marché, relance sur la station.
- Réflexion : presque toutes atteignent le plafond de 16 000 tokens (coupées
  au milieu d'une phrase, environ 10 000 mots) : Qwen voudrait réfléchir
  plus longtemps pour 18 questions.
- Coût : bien pire. Environ 12 × 17 000 tokens générés en 66 minutes
  (50 tokens/s en tout), contre environ 216 × 4 000 en 27 minutes pour les
  questions séparées (plus de 500 tokens/s). Hypothèse : douze longues
  séquences de 20 à 25 000 tokens saturent la mémoire du cache du serveur,
  qui en met en attente ou les recalcule (à vérifier dans son journal).

Le journal du serveur (`docker logs`, enregistré à part, non commité)
explique la lenteur. Pendant les quatre premières minutes, tout va bien :
douze séquences, 850 puis 700 tokens/s. Le cache se remplit (165 000
tokens) ; trois retraits à 14:55-14:56 (UTC) ; puis, pendant cinquante
minutes, le serveur recalcule sans cesse par morceaux de 2 048 tokens, sans
réutiliser le cache (3 184 précalculs à « 0 token repris »), sept requêtes
en cours, quatre en attente, une centaine de milliers de tokens à
recalculer, et ne génère plus que 7 tokens/s. Le regroupement n'y est pour
rien en soi : c'est la somme des longueurs des séquences simultanées qui
dépasse le cache (noté dans doc/serveurs.md). L'hypothèse d'un précalcul
refait à chaque question est écartée : le cache reprend bien le préfixe.

Conclusion : 36 sur 45 contre 44 sur 45 ; les 18 questions ensemble ne
suffisent pas (réflexion coupée au plafond). On passe aux familles
(Benjamin).

## Les détecteurs par familles (7 décembre)

**Objectif.** Les mêmes performances que les questions séparées, pour un
coût moindre, avec trois familles de 5 à 7 questions.

**Changements.** Aucun dans le code. Trois groupes : la parole et le
rythme (7), le récit de la MJ (6), la cohérence (5). `paralleles = 2` :
six séquences à la fois au plus (environ 6 × 20 000 tokens, sous les
165 000 du cache).

**Commandes.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-familles-parties.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-familles-elements.toml
```

**Résultat.** Parties seulement (les éléments n'ont pas été lancés, voir
la conclusion). 52 sur 57, en 1 848 s (31 minutes, pas d'effondrement du
serveur). Les questions séparées, rejugées sur les étiquettes actuelles,
font 54 sur 57 en 1 613 s ; 55 sur 57 avec la nouvelle question de
questions_fermees. Ratés : trop_d_infos, repetitions et dicte sur le pont ;
incoherences sur le train et le marché (1 sur 3 au total).

Réflexion : environ 7 500 mots en moyenne par famille, et 13 tirages sur 36
coupés au plafond de 16 000 tokens ; soit environ 1 200 mots par question,
contre 2 081 en questions séparées (216 réflexions, 4 235 au plus).

Conclusion : sur ce serveur, regrouper ne fait rien gagner. Les familles
génèrent environ deux fois moins de tokens, mais le cache n'admet que six
longues séquences à la fois au lieu de douze, et le tout est un peu plus
lent ; un peu moins juste, aussi.

Calculé sur les tirages de l'essai des questions séparées : un seul tirage
au lieu de trois fait 49, 49 et 48 sur 54 selon le tirage gardé (hors
questions_fermees, dont la question a changé depuis), contre 52 sur 54 avec
la moyenne des trois, pour un coût divisé par trois.

## Les détecteurs séparés en réflexion « medium » (7 décembre)

**Objectif.** L'autre levier du coût : un niveau de réflexion plus bas,
questions séparées. Ses trois tirages donnent aussi le résultat à un seul
tirage.

**Changements.** Aucun. `effort = "medium"`.

**Commande.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-medium-parties.toml
```

**Résultat.** 50 sur 57 en 1 042 s (17 minutes), contre 54 sur 57 en
1 613 s au niveau « xhigh ». Réflexion de 1 314 mots en moyenne (2 076 en
« xhigh »). Ratés : savent_trop sur trois parties sur quatre (pont, train,
marché), joueur_delaisse et relance sur la station, silences sur le pont,
incoherences sur le marché.

Hors questions_fermees (question changée depuis l'essai « xhigh ») :

| réglage | justes sur 54 | durée (4 parties) |
| --- | --- | --- |
| xhigh, 3 tirages | 52 | 27 min |
| medium, 3 tirages | 47 | 17 min |
| xhigh, 1 tirage | 48 à 49 | environ 9 min |
| medium, 1 tirage | 44 à 47 | environ 6 min |

« xhigh » à un tirage fait mieux que « medium » à trois, pour moitié moins
cher : baisser la réflexion coûte plus de justesse que retirer des tirages.

## « medium » pour la plupart des détecteurs, « xhigh » pour quelques-uns (7 décembre)

**Objectif.** Benjamin : « medium » suffit-il pour la plupart des travers,
et garder « xhigh » là où c'est nécessaire ? Sur les parties, tirage par
tirage, « medium » fait aussi bien que « xhigh » sur 14 détecteurs et perd
sur quatre : savent_trop (4 tirages justes sur 12 contre 10), incoherences
(6 sur 9 contre 8), relance et silences (10 sur 12 contre 12). La
réflexion de ces quatre en « xhigh » plus celle des autres en « medium »
fait environ 27 000 mots, contre 37 500 tout en « xhigh » (−28 %). Mais le
choix est fait sur quatre parties seulement (3 ou 4 étiquettes par
détecteur) : on le confirme sur les éléments, puis on mesure la durée.

**Changements.** `detecter.py` : `efforts`, un niveau de réflexion propre
à certains détecteurs, qui remplace `effort` pour eux (pas avec
`groupes`).

**Commandes.** Les 18 en « medium » sur leurs éléments, puis le mélange sur
les parties :

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-medium-elements.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-mixte-parties.toml
```

**Résultat.**

Les 18 en « medium » sur leurs éléments : 108 sur 115, en 690 s (toutes en
« xhigh » étaient justes, essais précédents). Ratés : didascalies 4 sur 6
(Qwen y voit des actions qu'un joueur annoncerait à voix haute, « une
convention de transcription »), incoherences 4 sur 6, savent_trop 8 sur 10,
trop_d_infos 5 sur 6. Relance et silences : 6 sur 6.

Le mélange sur les parties (« xhigh » pour savent_trop, incoherences,
relance, silences) : 53 sur 57. Ratés : dicte sur le marché,
joueur_delaisse sur le pont et la station, repetitions sur le pont —
d'autres que dans les essais précédents : sur quatre parties, d'un essai à
l'autre, un même détecteur bascule (repetitions sur le pont : 0,67 en
« xhigh », 0,67 en « medium », 0,00 ici). Réflexion : 321 000 mots en
tout, contre 451 000 tout en « xhigh » (−29 %) et 285 000 tout en
« medium ». Mais la durée, 2 003 s, dépasse celle de l'essai tout en
« xhigh » (1 613 s) : le serveur a généré moins vite, pour une raison à
chercher dans son journal.

Les détecteurs qui perdent en « medium » à la fois sur les parties et sur
les éléments : savent_trop et incoherences ; didascalies perd sur les
éléments seulement, relance et silences sur les parties seulement.

Le journal du serveur (enregistré à part, non commité) : pas de débordement
du cache cette fois (occupation au plus 0,57, aucun retrait), douze
requêtes en cours en moyenne comme dans les essais précédents ; mais un
débit moyen de 424 tokens/s, contre 603 pour l'essai tout en « medium » et
658 pour celui des éléments, lancés juste avant sur le même serveur. La
baisse tient surtout entre 22:10 et 22:30 (UTC). Le cache n'y est pour
rien ; une carte bridée ou un PC occupé par ailleurs l'expliqueraient. Le
mélange des niveaux recalcule aussi chaque transcript deux fois (la
consigne du niveau est en tête du message système : 865 000 tokens
précalculés contre 636 000), ce qui ne coûte qu'une ou deux minutes. La
durée n'est donc pas une mesure fiable d'un essai à l'autre ; les tokens
générés le sont davantage : −29 % pour le mélange.

## Deux tirages, et un troisième en cas de désaccord (7 décembre, calcul)

**Objectif.** Benjamin : deux tirages, et un troisième seulement si les deux
premiers sont en désaccord ; et combien de temps par partie ?

**Calcul, sans lancement**, sur les tirages déjà faits sur les parties
(essais tout « xhigh » et tout « medium » ; un mélange pris détecteur par
détecteur dans l'un ou l'autre ; moyenne sur les six ordres possibles des
trois tirages ; hors questions_fermees). Un tirage tranche presque à 0 ou
1 : la règle donne exactement le verdict de la majorité des trois, avec en
moyenne 2,1 tirages. Durée à 280 mots de réflexion par seconde (le débit de
l'essai tout « xhigh », serveur plein) :

| niveaux | justes sur 54 | tirages | minutes par partie |
| --- | --- | --- | --- |
| tout « xhigh » | 52 | 2,17 | 4,8 |
| « xhigh » pour 5 (savent_trop, incoherences, didascalies, relance, silences) | 52 | 2,09 | 3,4 |
| « xhigh » pour 3 (savent_trop, incoherences, didascalies) | 50 | 2,11 | 3,3 |
| tout « medium » | 47 | 2,14 | 3,0 |

Pour mémoire : tout « xhigh » à trois tirages, environ 7 minutes par partie.
Réserve : les niveaux sont choisis sur ces mêmes parties, et le débit du
serveur varie d'un essai à l'autre (jusqu'à 30 %).

## La combinaison retenue : deux tirages et un départage, cinq en « xhigh » (7 décembre)

**Objectif.** Vérifier la combinaison choisie (Benjamin) : justesse sur les
parties et sur les éléments, tirages par question, durée.

**Changements.** `detecter.py` : `departage`, un tirage de plus quand les
tirages d'une question sont de part et d'autre de 0,5 ; le résumé donne le
nombre moyen de tirages par question. Niveaux : « medium », sauf
savent_trop, incoherences, didascalies, relance et silences en « xhigh ».

**Commandes.**

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-departage-parties.toml
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs-departage-elements.toml
```

Premier lancement sur les parties : `HTTP 500 : Internal Server Error` dès
la première question ; le serveur, qui enchaînait les essais depuis
l'après-midi, s'était arrêté (son conteneur, supprimé à l'arrêt, a emporté
son journal) ; relancé par le script suivant.

**Résultat.** Parties : 52 sur 57, 2,17 tirages par question (12 questions
sur 72 départagées), en 1 196 s, soit 5 minutes par partie au lieu des 3,4
calculées : le serveur a généré environ 200 mots de réflexion par seconde,
contre 280 dans l'essai tout « xhigh ». Ratés : dicte, personnages et
trop_d_infos sur le pont, trop_d_infos sur le marché, relance sur la
station — d'autres que dans les essais précédents ; à 52 contre 54, l'écart
avec tout « xhigh » à trois tirages reste dans ce qui varie d'un essai à
l'autre. Éléments : 112 sur 115, 2,05 tirages par question, en 704 s.
Ratés : joueur_delaisse (train-xena-repond-pour-walter) et roman, dans les
deux sens (train-tout-decrire non relevé, pont-ton-de-conversation relevé),
tous trois en « medium » ; l'essai tout en « medium » les avait justes :
ici aussi, d'un essai à l'autre.
