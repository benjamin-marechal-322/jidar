# Expérience : ce que l'adaptateur SGLang suppose du serveur

But : vérifier sur le serveur de référence (Gemma 4 26B A4B) ce que
l'adaptateur SGLang (`src/jidar/inference/sglang.py`, conception 7.2)
suppose sans l'avoir mesuré, et préparer la reconnaissance de la fin de tour
pour d'autres modèles (review, étape 4, constat E4-9).

## Lancer

Serveur Gemma lancé comme dans `doc/serveurs.md` (options de priorité
comprises). Puis, depuis la racine du dépôt :

```
python exps/sglang_verifs/verifs.py
python exps/sglang_verifs/temperatures.py
```

(`temperatures.py` reprend la vérification 8, répétée.)

`fin_de_tour.py` fait ce que fait le participant LLM au démarrage : découvrir
le gabarit et le token de fin de tour d'une fiche, et vérifier ce token
(conception 7.2). Avec `--fiche`, une autre fiche que celle de Gemma. Avec
`--fin-de-tour <texte>`, il remplace le token de la fiche : un token qui n'est
pas un token de fin du modèle doit être refusé. Il vérifie aussi que
l'assemblage par morceaux redonne le rendu du serveur, et affiche sinon le
premier écart ; `--systeme` change le message système de cette vérification.

Bibliothèque standard seulement ; la contrainte de caractères est lue dans
la fiche `data/modeles/gemma-4-26b-a4b.toml`.

## Ce qui est vérifié

1. **Tokens d'arrêt exposés** : les points d'entrée d'information du
   serveur (`/server_info`, `/get_model_info`, `/model_info`) contiennent-ils
   la liste des tokens de fin du modèle ?
2. **Tokens spéciaux** : `/tokenize` et `/detokenize` (avec et sans les
   tokens spéciaux) sur `<end_of_turn>`, `<eos>`, `<start_of_turn>` — un
   token spécial disparaît-il du texte quand on demande de les sauter ?
3. **Gabarit** : la fin de tour rendue après une réponse.
4. **Arrêt** : une génération libre, puis sous la contrainte de la fiche —
   raison de fin, token rencontré (`matched`), derniers tokens.
5. **Fin de tour sur le dernier token permis** : la même génération à
   température 0, refaite avec exactement autant de tokens permis qu'elle en
   a produit : fin `stop` ou `length` ?
6. **`stop_token_ids` d'une requête** : arrêt sur un token ordinaire
   fréquent (la virgule), sans puis avec la contrainte ; et, sous la
   contrainte, la probabilité d'un token spécial ajouté comme token d'arrêt
   à la fin d'une réponse complète, comparée à celle de `<end_of_turn>`.
7. **Priorité sur une requête groupée** : acceptée ou refusée.
8. **Probabilités à température 0 et à température 1** : égales ?
9. **Annulation arrivée avant sa requête** : ignorée (la requête va au
   bout) ou appliquée ?
10. **Coût d'une demande avant la génération** (E3b-8) : durée d'une
    évaluation à une fin et d'une génération de 16 tokens, sur un contexte
    d'environ 2 000 tokens.

## Résultats

20 novembre 2026, serveur Gemma 4 26B A4B (NVFP4) de `doc/serveurs.md`,
jobs 185 à 187.

1. **Aucun point d'entrée n'expose les tokens de fin du modèle**
   (`/server_info`, `/get_model_info`, `/model_info`).
2. **Un token spécial se reconnaît** : `/detokenize` sans les tokens
   spéciaux le fait disparaître (`<turn|>` → 106 → texte vide), un token
   ordinaire reste. Le gabarit de Gemma 4 utilise `<|turn>` (105) et
   `<turn|>` (106) ; `<end_of_turn>` n'y est pas un token (sept tokens
   ordinaires).
3. **Fin de tour du gabarit** : `<turn|>` puis un retour à la ligne, tokens
   `[106, 107]` — le premier est le token spécial, le second ordinaire.
4. **Arrêt** : libre ou sous la contrainte de la fiche, fin `stop`,
   `matched` = 106 ; `output_ids` se termine par 106, le texte ne le
   contient pas.
5. **Fin de tour au dernier token permis** : avec exactement 18 tokens
   permis pour une réponse de 18 (fin comprise), ce serveur rend `stop` et
   `matched` = 106 ; avec 17, `length`. Le cas « fin de tour rendue en
   `length` » ne se produit pas avec cette version.
6. **`stop_token_ids`** : un token ordinaire (la virgule) arrête la
   génération, libre ou sous contrainte, et il est rendu dans `matched`.
   Mais **sous la contrainte, un token spécial ajouté comme arrêt est
   interdit** : sa log-probabilité vaut −3,4·10³⁸ (masqué), alors que
   `<turn|>`, token de fin du modèle, reste permis. Sous contrainte, le
   modèle ne peut finir son tour que sur un token de fin du modèle.
7. **Priorité sur une requête groupée** : acceptée.
8. **Probabilités** : à température 0, elles sont celles de la température
   1 (0,6709 / 0,3291 sur deux chiffres) ; à 0,5 et 2,0, elles changent
   comme attendu. Observation à creuser : la première mesure du job 186,
   calculée sans le cache de préfixe, donnait 0,767 / 0,233 ; toutes les
   suivantes, préfixe en cache, 0,6709 / 0,3291.
9. **Annulation arrivée avant sa requête** : ignorée, la requête va au bout
   (200 tokens, 3,2 s) ; envoyée 0,3 s après, elle interrompt la requête
   (fin `abort`, 0,34 s).
10. **Coût d'une demande avant la génération** (contexte de 2 213 tokens) :
    une évaluation à une fin prend 50 à 80 ms, une génération de 16 tokens
    290 à 330 ms. Poser la demande sur l'ouverture avant la génération
    (E3b-8) retarde le premier mot d'un LLM d'environ 20 %.

Vérification de la fin de tour par l'adaptateur (21 novembre 2026, cache en
bf16, mode déterministe) : `<turn|>` (106) est trouvé seul token spécial de la
fin de tour du gabarit et accepté ; `--fin-de-tour "<|turn>"` (105) est
refusé avec le message prévu.

Muse Glimmer 30B INT4 (24 novembre 2026, jobs 250 à 254,
`--fiche data/modeles/muse-glimmer-30b.toml`) : ouverture de la réponse
`<|eot|><|start|>assistant to=user<|message|>` (prompt de génération du
gabarit, puis la suite ` to=user<|message|>`, déduite du gabarit lors de ces
jobs, déclarée par la fiche depuis), fin de tour
`<|eot|>` (200008), acceptée. L'assemblage par morceaux diffère du rendu du serveur à
un endroit : le gabarit écrit `\n\nReasoning strength: high.` juste après le
message système, et un point final du message se soude alors à `\n\n` en un
seul token (`.\n\n`) quand le serveur tokenise le tout ; par morceaux, ce sont
deux tokens. Sans point final (`--systeme Consignes`), l'assemblage est
identique. Écart sans conséquence connue, à surveiller (Gemma 4 n'est pas
concerné : la suite de son en-tête commence par un token spécial).

Gemma 4 26B A4B après l'ajout de la suite d'ouverture (24 novembre 2026, jobs
258 à 260, fiche sans `suite_ouverture`) : suite vide, ouverture
`<turn|>\n<|turn>model\n<|channel>thought\n<channel|>` (la même que dans un
prompt de parole enregistré le 14 novembre, avant le changement), fin de tour
`<turn|>` (106), assemblage identique au rendu du serveur, avec ou sans point
final au message système ; `exps/qualite_jeu/discipline.py --seule D6` tourne
normalement.

Muse Glimmer 30B INT4 avec la version finale (24 novembre 2026, jobs 261 à
263 ; serveur de `doc/serveurs.md`, « Candidat ») : la suite déclarée
` to=user<|message|>` passe la vérification en texte et en tokens (tokens
` to`, `=user`, `<|message|>`) ; assemblage identique au rendu sans point final
au message système, la soudure connue sinon ; `exps/qualite_jeu/discipline.py
--seule D6` : réponses directes du MJ, en français, dans le rôle.
