"""Protocole du participant spéculatif (LLM) : la réplique, la génération
de la locution par segments (III.1) et les interruptions demandées par le
moteur (A.23).

Raffinement de phase 2 du squelette de phase 1, documenté ici : la réplique
est mise à jour par les **opérations de réplique** (A.24) — append +
troncature, contenus commité et spéculatif dès l'ajout — plutôt que par des
objets d'événements ; l'ask est **synchrone** et renvoie directement les
actions de l'événement interrogé (la liste vide signe « ne pas agir ») —
une coupure du transcript rend les actions en attente obsolètes et le
moteur les purge (A.23) ; la génération renvoie un segment avec son drapeau
de fin (III.1) plutôt qu'une chaîne seule. La réalisation scriptée de phase
2 est dans `implementations/script` ; le vrai LLM (phase 4a) branchera ce
même protocole — l'asynchronat réel (latence réseau, réponse non encore
arrivée) est une préoccupation de cette phase, à introduire uniformément
pour `generate` et `ask`. Le moteur est typé contre ce protocole."""

from dataclasses import dataclass
from typing import Protocol

from jidar.participant.operation import ReplicaOperation

from .interruption import Interruption, InterruptionKind


@dataclass(frozen=True)
class LlmSegment:
    """Segment de génération (III.1) : le texte produit par un appel, et
    s'il signe la fin de la locution (`final`) — le token `<STOP>` de
    l'interface de phase 1. La locution s'interrompt par un silence dès
    qu'un segment fini a été intégré (III.1).

    Contrat : un segment non fini doit émettre du texte à la naissance
    d'une locution (ouverture, prise de parole, reprise après aparté) —
    un segment vide signe la fin de la locution (`final=True`, A.17 §2) ;
    le moteur refuse l'inverse fail-fast (`ValueError`) : sans émission
    la locution ne naît pas, le présent ne avance pas et le flux serait
    abandonné sans trace."""

    text: str
    final: bool


class SpeculativeParticipant(Protocol):
    """Protocole du participant LLM (phase 2, A.23) — la voie LLM : la
    réplique est mise à jour par les opérations du moteur (append +
    troncature, contenus commité et spéculatif dès l'ajout), la locution
    est générée par segments (`generate()`, III.1), et le moteur interroge
    sur les interruptions (`ask`, synchrone) — la réponse est immédiate
    (liste d'actions, la liste vide signant « ne pas agir ») ; une coupure
    du transcript rend les actions en attente obsolètes et le moteur les
    purge (A.23).

    `ScriptedSpeculativeParticipant` est la réalisation de phase 2 ; le
    vrai LLM (phase 4a) branchera le même protocole — l'asynchronat réel
    (latence réseau) est une préoccupation de cette phase, à introduire
    uniformément pour `generate` et `ask`."""

    participant_id: str

    def apply(self, operation: ReplicaOperation) -> None:
        """Applique une opération de réplique à la réplique (A.24)."""
        ...

    def generate(self) -> LlmSegment:
        """Le segment suivant de la locution (« que veux-tu dire ? »,
        A.23, III.1). Contrat : le segment non fini émet du texte à la
        naissance d'une locution (frontière de mot) — un segment vide
        signe la fin de la locution (`final=True`) ; le moteur refuse
        l'inverse fail-fast (`ValueError`, `LlmSegment`)."""
        ...

    def ask(self, event_index: int, start: int, end: int) -> list[Interruption]:
        """« Veux-tu agir ? » (A.23) : renvoie les actions interruptives
        des ticks `[start, end[` de l'événement interrogé — la liste vide
        signe « ne pas agir ». L'appel est synchrone (comme `generate`) :
        l'action est immédiate et vise un tick futur du transcript — toute
        coupure depuis la question la rend obsolète (le moteur la purge à
        la coupure, A.23)."""
        ...

    @property
    def remaining_actions(self) -> list[tuple[int, int, InterruptionKind, dict]]:
        """Les actions jamais couvertes par un ask (la condition de fin de
        session de l'adaptateur temps réel)."""
        ...
