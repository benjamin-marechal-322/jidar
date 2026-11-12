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
- `qualite.py` — le script.

## Lancer

Démarrer le serveur SGLang avec le modèle à évaluer (commandes dans
`exps/sglang_lot/README.md`), puis :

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
