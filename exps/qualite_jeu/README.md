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
