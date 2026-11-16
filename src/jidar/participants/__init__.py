"""Les participants : ceux qui jouent, derrière le protocole
(`jidar.protocol`). Les doubles scriptés de la phase 2, sans LLM ni réseau
(conception 3.6) — `scripted_human` sur la voie réactive, `scripted_llm`
sur la voie spéculative — et le participant LLM réel (`llm`, conception 7).
L'interface des humains viendra ici en phase 3."""

from .scripted_human import HumanScriptStep, ScriptedReactiveParticipant
from .scripted_llm import ScriptedSpeculativeParticipant

__all__ = [
    "HumanScriptStep",
    "ScriptedReactiveParticipant",
    "ScriptedSpeculativeParticipant",
]
