"""Implémentations de la voie spéculative : les doubles déterministes de
phase 2 qui tiennent la place du vrai LLM sur le même protocole (A.23) —
l'ask est synchrone, aucun appel LLM ni réseau ; l'asynchronat réel
(latence réseau) est une préoccupation de la phase 4a, à introduire
uniformément pour `generate` et `ask`."""
