"""Protocole de la voie spéculative (A.23, A.24) : le contrat que le moteur
consomme — le protocole `SpeculativeParticipant` et le segment de
génération `LlmSegment` (`protocol.py`), les données des interruptions
(`InterruptionKind`, `Interruption`, `interruption.py`). Le vrai LLM
(phase 4a) branchera ce même protocole ; l'asynchronat réel (latence
réseau) est une préoccupation de cette phase, à introduire uniformément
pour `generate` et `ask`."""
