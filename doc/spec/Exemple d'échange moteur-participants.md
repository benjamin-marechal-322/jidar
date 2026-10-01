# Exemple d'échange moteur / participants

Illustration du protocole d'échange décrit en A.23 : la nature des échanges
entre le moteur et les participants, et la méthode utilisée pour faire
tourner la conversation. Cet exemple traite uniquement de l'échange
d'information ; les détails d'implémentation (concurrency, latence) sont
laissés de côté.

**Participants** : Alice (MJ, humaine), Benjamin (humain), Zorro (LLM), Yoko
(LLM).

## Déroulé

1. La partie commence. La parole est à Alice (MJ, par défaut).
2. Le moteur envoie le signal `HAS_FLOOR` (« tu as la parole ») à Alice et
   attend son texte.
3. Alice répond « Bonjour ! » (la fin de sa parole sera un message
   `stop_speaking` explicite — pas un attribut du dernier chunk).
4. Le moteur ajoute la locution « B|onj|our !| » (évènement 0, longueur 3) et
   garde le présent à (0, 0).
5. Le moteur fournit l'évènement 0 (les 3 ticks) aux participants LLM.
6. Le moteur demande aux LLM s'ils souhaitent agir sur l'évènement 0, ticks
   [0, 3[.
7. Les LLM répondent qu'ils ne souhaitent pas agir.
8. Le moteur diffuse « Bonjour ! » tick par tick aux humains :
   - présent → (0,1) ; fournir « B| » ; attendre 100 ms (PacingPolicy).
   - présent → (0,2) ; fournir « onj| » ; attendre 100 ms.
     - À 30 ms, le moteur reçoit d'Alice « Comment ». Il ajoute « C|omm|ent| »
       à la locution en cours (évènement 0 = « B|onj|our !| C|omm|ent| », 6
       ticks) et lance un calcul dans un thread séparé (étape 9).
   - présent → (0,3) ; fournir « our !| » ; attendre 100 ms.
9. Thread séparé : fournir « C|omm|ent| » aux LLM et leur demander s'ils
   souhaitent agir sur l'évènement 0, ticks [3, 6[ (les 3 ticks ajoutés).
10. Supposons qu'on ait ainsi diffusé « Bonjour ! Comment allez-vous ? Que le
    premier qui lève la ».
11. Pendant la diffusion de « la| », le moteur reçoit d'Alice « m|ain| », le
    fournit aux LLM et leur demande s'ils souhaitent agir sur « m|ain| ».
    Zorro souhaite lever la main juste après « ain| ».
12. Le moteur ajoute l'annotation (lever de main) de Zorro au tick « ain| »
    et la fournit aux LLM.
13. À la diffusion aux humains : le moteur fournit le tick « ain| » puis
    l'annotation.
14. Avant d'avoir vu la main levée de Zorro, Alice avait déjà envoyé
    « se présente. » puis le message `stop_speaking` (fin de la locution).
15. Le moteur reçoit « se présente. » d'un coup (simplification) : il fournit
    « s|e| pr|és|ente.| » aux LLM et leur demande s'ils souhaitent agir. Ils
    ne souhaitent pas agir. Le moteur continue l'anticipation.
16. « se présente. » étant la fin de la locution, le moteur crée un nouvel
    évènement : un silence de 10 ticks (1 s ; 10 = paramètre du moteur).
17. Le moteur fournit le silence aux LLM et leur demande s'ils veulent agir
    sur l'évènement 1, ticks [0, 10[. Zorro répond qu'il veut prendre la
    parole à l'issue du tick 6.
18. Le moteur supprime alors les 3 derniers ticks du silence (ticks 7, 8, 9)
    — le silence devient [0, 7[ — et crée un nouvel évènement locution dont
    l'auteur est Zorro.
19. Le moteur demande à Zorro ce qu'il veut dire ; Zorro répond « Je
    m'appelle Zorro, je suis un LLM et » (pas de fin de parole).
20. Le moteur ajoute un nouvel évènement locution (auteur Zorro) : « J|e|
    m|'app|elle| Z|orr|o,| j|e| s|uis| un| L|L|M| et| » (17 ticks).
21. Le moteur fournit l'évènement 2 aux LLM et leur demande s'ils veulent
    interrompre l'évènement 2 sur les ticks [0, 17[.
22. Toute cette anticipation se joue en parallèle de la diffusion aux
    humains.
23. Après avoir fourni « és| » de « s|e| pr|és|ente.| » aux humains, le
    moteur reçoit que Benjamin prend la parole (il la prend, ne la demande
    pas).
24. Le moteur supprime tout ce qui suit « és| » du transcript et demande aux
    LLM de supprimer tout ce qui suit « és| ». (Le présent est à « és| » :
    tout ce qui suit — « ente. », le silence, la locution de Zorro — est
    l'anticipation, jetée.)
25. Le moteur envoie le signal `HAS_FLOOR` à Benjamin et attend ensuite sa
    parole.

## Règles dégagées

- **Troncature** : le transcript est append-only à la queue ; toute
  modification à un tick T tronque tout ce qui suit T (transcript +
  participants LLM). Prendre la parole, lever la main, etc. sont des
  modifications à un tick. Prolonger la même locution est un simple append.
- **Présent** : frontière « entendu », calé sur la diffusion aux humains.
- **Intégrité causale** : les LLM reçoivent l'information par blocs ; agir
  sur un tick sans dépendre des ticks suivants est la responsabilité du LLM.
- **Silence** : paramètre du moteur (ex. 10 ticks), prolongé de la même
  durée si aucune interruption.
- **Arbitrage** : plusieurs LLM au même tick → le moteur arbitre (aléatoire,
  priorité MJ, dernier orateur, …).
