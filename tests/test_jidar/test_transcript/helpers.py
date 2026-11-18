from jidar.transcript.cut_points import cut_points
from jidar.transcript.model import (
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
)
from jidar.transcript.normalization import normalize, normalize_chunk


def make_participants():
    return [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="charlie", name="Charlie", role=ParticipantRole.PLAYER),
        Participant(id="denis", name="Denis", role=ParticipantRole.PLAYER),
    ]


def make_transcript():
    return Transcript(make_participants())


def make_replica():
    return TranscriptCore(make_participants())


def locution_content(raw_text):
    """Le contenu canonique d'une locution (conception 2.4, 2.1, 2.7) : le texte
    normalisé et les bornes des ticks fermés — la forme que le transcript
    du moteur calcule sur le texte brut et diffuse au cœur de la réplique."""
    text = normalize(raw_text)
    return text, tuple(c.position for c in cut_points(text)) + (len(text),)


def add_spoken(core, speaker, raw_text, visibility=None):
    """Ouvre une locution dans un cœur et y ajoute son premier texte, en
    contenu canonique : ce que le moteur transmet à une copie (conception
    3.2)."""
    event = core.add_locution(speaker, visibility=visibility)
    core.extend_locution(*locution_content(raw_text))
    return event


def extension_content(raw_text, context):
    """La partie canonique d'une extension (conception 2.4, 2.7) : la partie
    normalisée (espace de tête) et ses bornes de coupures — le chunk est
    normalisé avec le texte précédent comme contexte."""
    part = " " + normalize_chunk(raw_text, context=context)
    return part, tuple(c.position for c in cut_points(part)) + (len(part),)
