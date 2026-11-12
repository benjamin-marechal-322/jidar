# Expérience : priorités et annulation dans SGLang

But : vérifier que SGLang se comporte comme le suppose la conception (7.2) :
la priorité choisit quelle requête en attente est admise, sans jamais
préempter une requête en cours, et `/abort_request` interrompt les requêtes
dont l'identifiant commence par un préfixe donné.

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
3. Deux longues d'un même préfixe d'identifiant, annulées au bout d'une
   seconde par un seul `/abort_request` sur ce préfixe. Attendu : les deux
   reviennent aussitôt, terminées en `abort`.
