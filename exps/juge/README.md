# Expérience : le jugement des parties

But : un juge qui voit ce qu'un bon joueur de jeu de rôle voit. Le juge de
l'optimisation (conception 9.3) note 4,95 une partie que Benjamin et Claude
notent autour de 3 (essai11, g02-06, pont-des-corbeaux, 4 décembre) : il
passe à côté de travers essentiels — une MJ qui fait tout le récit, un
joueur délaissé, des joueurs qui font comme s'ils savaient ce qu'on ne leur
a pas dit. On optimise d'abord son prompt, à la main (Benjamin, 4 décembre).

## La collection d'exemples

`exemples/` : de petits transcripts écrits à la main, chacun montrant un
travers que les juges n'ont pas relevé — et, pour certains, un témoin : la
même scène sans le travers, pour vérifier qu'un juge discrimine au lieu de
noter sévèrement partout. Un fichier TOML par exemple :

- `travers` : ce que l'exemple montre ; `temoin = true` pour un témoin ;
- `criteres` : les critères du juge (`criteres.py`) que le travers touche ;
- `attendu` : ce qu'un bon juge doit en dire (notes, contenu du rapport) ;
- `scenario`, `joueurs`, `secondes` : ce que le message du juge en dit ;
- `transcript` : la vue d'ensemble, au format que voit le juge (conception
  2.9 : « [Yoko parle] … », « [Silence 2,3 s] » et les pensées en retrait,
  « [Xéna coupe la parole] »…).

Un exemple est petit quand c'est possible : le travers, et juste assez de
contexte pour qu'il soit sans ambiguïté. Il commence au début de la partie
(le juge sait qu'elle est coupée à durée fixe).

## Les parties réelles

Une sélection de parties d'essai11, choisies pour tester les juges (4
décembre), dans `exps/optimisation/resultats/essai11/candidats/` :

| | Candidat | Partie | Juge | Ce qu'on y teste |
| --- | --- | --- | --- | --- |
| 1 | g02-06 | pont-des-corbeaux-yoko-xena | 4,95 | conteuse qui écrase la table (référence : environ 3) |
| 2 | g02-06 | station-thalassa-zorro-xena-walter-s1 | 2,20 | même candidat, note basse sans défaut mécanique |
| 3 | g03-06 | station-thalassa-zorro-xena-walter-s1 | 3,84 | un joueur ne dit pas un mot |
| 4 | g00-g06-06 | train-de-minuit-yoko-zorro-xena-walter | 4,15 | meilleure table à quatre, un joueur à 1 % des mots |
| 5 | g00-g04-03 | station-thalassa-zorro-xena-walter | 1,69 | chaos des mains levées (contrôle) |
| 6 | g01-06 | station-thalassa-zorro-xena-walter | 1,77 | chaos des coupures (contrôle) |
| 7 | g02-06 | marche-aux-souvenirs-zorro | 4,91 | un joueur, la MJ à 91 % des mots |
| 8 | g02-02 | marche-aux-souvenirs-zorro | 2,40 | même table, silences de plus de 10 s |
| — | g01-05 | train-de-minuit-yoko-zorro-xena-walter | 1,02 | la MJ parle seule (contrôle évident) |

## Lancer

Depuis la racine du dépôt, un seul argument : le fichier des paramètres de
l'essai, dans `essais/` (commité ; voir la docstring de `juger.py`) :

```
uv run python exps/juge/juger.py exps/juge/essais/actuel.toml
```

Avec `serveurs`, le script lance lui-même le serveur du juge. Il fait juger
les exemples et les parties, six à la fois, et écrit dans le dossier des
résultats (`resultats/`, non commité) chaque essai du juge (réflexion,
rapport, notes), `resultats.json` et `resume.md` : pour chaque exemple, les
notes des critères visés face à leurs bornes (`bornes`, la part vérifiable
de l'attendu ; ✗ hors bornes), pour chaque partie l'ancienne et la nouvelle
note. Ce que le rapport doit relever (`attendu`) se vérifie à la lecture.
Interrompu, il reprend où il en était.

`reflexion` (en tokens) fait réfléchir le juge avant chaque rapport
(`juge.judge`, `thinking`), comme le fait le gabarit de Qwen3.8 quand il
raisonne : le bloc de pensée vide qu'il ouvre sans raisonnement est rouvert,
et `effort` met en tête du message système la consigne de l'un de ses trois
niveaux (`xhigh`, son défaut : réfléchir soigneusement, vérifier ses
hypothèses, envisager d'autres lectures ; `medium` : aucune consigne ;
`low` : réflexion brève). La réflexion est tirée comme Qwen le conseille
(température 1, top-k 20, top-p 0,95), le rapport comme sans elle
(température 0,3) ; les notes restent lues en probabilités après le
rapport.

**Variantes du juge** (`variantes/`, la clé `variante` du fichier de
paramètres) : un fichier TOML qui récrit le texte de critères (`[criteres]`,
par clé), ajoute après eux des points à vérifier (`points`) et peut donner au
juge des mesures calculées sur le transcript (`mesures = true` :
`jidar.optimisation.mesures` — la part des mots de chacun, y compris d'un
joueur qui ne dit rien, les silences, les coupures). Le juge de l'optimisation n'en est pas changé :
une variante ne s'y adopte qu'avec l'accord de Benjamin, ses critères
définissant ce qu'on cherche.

**Détecteurs** (`detecter.py`, `detecteurs/`) : le modèle interrogé sur un
seul travers à la fois, pour savoir s'il sait le reconnaître quand on lui
pose la question (Benjamin, 5 décembre). Un fichier par travers : une
question générale (elle ne parle pas des éléments), puis ses propres
éléments, environ trois qui montrent le travers et trois qui ne le montrent
pas — des scènes proches, bien jouées sur ce point, de préférence sur
d'autres scénarios que le Pont des Corbeaux pour varier la forme ; un
élément peut reprendre un exemple de `exemples/`. Pour chaque élément :
quelques analyses tirées (un paragraphe, puis « Réponse : »), la
probabilité de « oui » lue après chacune et moyennée, lue aussi sans
analyse ; une réponse est juste du bon côté de 0,5. Le résumé donne, par
détecteur, ses réponses justes et la probabilité de « oui » avec et sans
le travers. `reflexion` fait réfléchir Qwen avant chaque analyse, comme le
juge ; `etiquettes` (`etiquettes.toml`, des parties réelles étiquetées
détecteur par détecteur) pose chaque détecteur sur ces parties au lieu de
ses éléments :

```
uv run python exps/juge/detecter.py exps/juge/essais/detecteurs.toml
```

Pour réduire le coût (Benjamin, 7 décembre), `groupes` pose les questions
d'un groupe de détecteurs ensemble, dans un seul message, avec une seule
réflexion par tirage, puis une analyse et une réponse par question ; le
résumé est le même, pour comparer aux questions posées séparément
(`essais/detecteurs-ensemble-*.toml`).

Chaque lancement est consigné dans `essais.md` (CLAUDE.md, « Expériences »).
