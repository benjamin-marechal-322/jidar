"""Interface de la voie spéculative (conception 3.5) : le protocole
`SpeculativeParticipant`, le segment de génération `LlmSegment` et les
actions proposées (`Interruption`). Le vrai LLM (phase 4a) branchera ce
même protocole, synchrone : l'asynchronisme est une couche du moteur.
"""
