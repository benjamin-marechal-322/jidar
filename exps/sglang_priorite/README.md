# Expérience : priorités et annulation dans SGLang

But : vérifier que SGLang se comporte comme le suppose la conception (7.2) :
la priorité choisit quelle requête en attente est admise, sans jamais
préempter une requête en cours, et `/abort_request` interrompt une requête
désignée par son identifiant.

## Lancer

Serveur Gemma (commande de `exps/sglang_lot/README.md`) avec, en plus,
`--enable-priority-scheduling --disable-priority-preemption
--schedule-low-priority-values-first`, et pour ce test seulement
`--max-running-requests 2` (deux requêtes longues suffisent alors à remplir
le serveur). Puis :

```
python exps/sglang_priorite/test.py
```

## Ce qui est vérifié

1. Durée d'une requête longue (400 tokens) seule : la référence.
2. Deux longues remplissent le serveur, puis quatre courtes arrivent avec les
   priorités 40, 10, 30, 20. Attendu : aucune courte ne finit avant les
   longues (pas de préemption), les longues durent comme la référence, et les
   courtes finissent dans l'ordre de leurs priorités (10 et 20, puis 30 et 40).
3. Deux longues ; au bout d'une seconde, `/abort_request` sur l'identifiant
   exact de la première. Attendu : elle revient aussitôt, terminée en
   `abort` ; l'autre va au bout.

## Résultats

Premier passage (12 novembre 2026), sur le serveur Qwen3.8 en pleine
précision, **sans** les options de priorité (référence) :

- une annulation sur un **préfixe** d'identifiant est ignorée : le code de
  SGLang ne l'applique que si l'identifiant est exact, quand il n'a qu'un fil
  de tokenisation. Il faut donc annuler requête par requête ;
- sans les options, les courtes passent tout de suite (6 places) ;
- en pleine précision, Qwen3.8 génère à environ 4 tokens/s (400 tokens en
  95 s) : cette configuration est inutilisable en jeu.
