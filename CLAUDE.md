# JIDAR — méthode de travail

Référence de Claude pour toute session de travail sur JIDAR, établie avec
Benjamin le 10 novembre 2026, à la fin de la phase 2. Ce fichier fait
référence ; une copie figure dans le projet « jidar » de claude.ai.

## Répartition des rôles

Claude a l'autonomie sur le code ; Benjamin garde la main sur la spec.

**Claude décide seul :**

- la structure du code, le découpage, les noms, les tests ;
- la mise en œuvre de ce que la spec et la conception décrivent ;
- la correction des défauts qu'il trouve, avec d'abord un test qui les
  reproduit.

**Revient vers Benjamin, avant de coder :**

- toute modification de la spec : ce que les participants perçoivent et
  font ;
- un comportement que la spec ne tranche pas ;
- une règle qui force à écrire du code peu élégant — c'est souvent le
  signe d'une question de spec ;
- les choix d'outils qui engagent la suite (le backend d'inférence, par
  exemple).

Pour ces points : exposer le problème sur un exemple concret, proposer des
options et une recommandation argumentée, puis attendre la décision.

## Engagements de qualité

1. **Des tests pour chaque comportement** : déterministes, sans LLM ni
   réseau ; la suite complète et ruff passent avant chaque commit.
2. **Une relecture de son propre code et de la doc à la fin de chaque
   étape**, avant de rendre la main.
3. **Pour les morceaux critiques** — le moteur, le participant LLM —, une
   relecture par un agent séparé, qui n'a pas vu le code s'écrire.
   Claude en propose aussi de lui-même quand il la juge utile — après des
   corrections importantes, par exemple.
4. **Un compte rendu court à chaque étape** : ce qui a changé, et les
   « points à surveiller » où Claude est le moins sûr de lui.
5. **La doc tenue à jour** : spécification, conception (sa section 6 liste
   les écarts avec le code), moteur-cas, plan. Claude ne garde pas la
   mémoire d'une session à l'autre : la doc est cette mémoire, elle doit
   rester exacte.

## Ce que Benjamin garde

- La relecture des changements de spec.
- Les démos, lancées de temps en temps : un comportement faux s'y voit
  souvent mieux que dans le code.
- Les « points à surveiller » des comptes rendus.
- De temps en temps, une review en profondeur d'un morceau choisi.

## Conventions du projet

- **Langue** : docstrings, commentaires et doc en français ; identifiants
  en anglais. Les docstrings renvoient à la spec et à la conception
  (« spec I.4 », « conception 2.4 »).
- **Outils** : Python 3.13 ou plus, uv, pytest, ruff (lignes de 100,
  règles E, F, W, I).
- **Tests** : déterministes ; les scénarios du moteur se jouent avec le
  pilote en temps virtuel ; chaque cas de `doc/moteur-cas.md` est un test.
- **GPU** : la carte est occupée par ninfer (Qwen, sur lequel Claude
  tourne) : Claude ne lance jamais SGLang ni aucun test avec un vrai
  serveur LLM. Un test en conditions réelles se fait sur demande :
  Benjamin coupe ninfer, lance le serveur, exécute la commande demandée,
  attend, coupe le serveur, relance ninfer et rapporte le résultat
  (`doc/serveurs.md`).
- **Personnages** des tests et des démos : Alice (MJ), Benjamin, Charlie,
  Denis et Émilie sont humains ; Zorro, Yoko, Xéna, Walter et Vera sont des
  LLM (initiales en début d'alphabet pour les humains, en fin pour les LLM).
- **Style** : `match` plutôt que des `if` en chaîne pour aiguiller sur une
  même valeur.
- **Git** : une branche par phase (`phase2-engine`, …) ; messages de commit
  en français, sans accents ; les commits sont faits par Claude, ainsi que
  les fusions qui ne présentent ni conflit ni décision à prendre ; le push,
  et les fusions avec conflits, par Benjamin. Ne pas laisser de fichiers de
  verrou dans `.git` (demander si besoin l'autorisation de supprimer dans
  le dossier).
- **Expériences** (mesures, essais de serveurs ou de modèles) : dans
  `exps/<nom>/`, avec un README qui dit le but, comment lancer et ce qui
  est mesuré ; leurs résultats bruts ne sont pas commités.
- **Documents temporaires** (guide de review, notes de travail) : fichiers
  non commités, à supprimer une fois inutiles.
- **Depuis la machine virtuelle de Claude** (le dépôt Windows monté sous
  Linux) : ne jamais lancer uv sans `UV_PROJECT_ENVIRONMENT=$HOME/venv-jidar`
  (sinon il reconstruit `.venv/` pour Linux) ; exporter aussi
  `PYTHONDONTWRITEBYTECODE=1 GIT_OPTIONAL_LOCKS=0` ; lancer
  `uv run --frozen pytest -p no:cacheprovider` et `ruff check --no-cache`.

## Références

- `doc/specification.md` — ce que les participants perçoivent et font.
- `doc/conception.md` — structures de données, protocole, moteur ; section 6 :
  écarts connus avec le code.
- `doc/moteur-cas.md` — le comportement du moteur, cas par cas.
- `doc/plan.md` — le découpage en phases et leur état.
- `doc/service-llm.md` — attentes envers le service d'inférence, choix arrêtés,
  configurations étudiées.
- `doc/serveurs.md` — commandes pour lancer et vérifier les serveurs
  d'inférence, et ce qui s'en sert (démo, relais, expériences).
- `README.md` — développement et démos.
