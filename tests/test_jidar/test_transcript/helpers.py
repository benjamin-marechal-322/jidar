from jidar.transcript.cut_points import cut_points
from jidar.transcript.model import (
    EndCause,
    EventType,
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


def open_aside(transcript, members):
    """Un aparté du MJ avec `members` (MJ compris) et le silence qui le
    suit, après ce que contient le transcript du moteur (spec I.8)."""
    follow_event(transcript, EventType.ASIDE_START, payload={"participants": sorted(members)})
    return transcript.add_silence(0)


def follow_locution(transcript, speaker, raw_text=None, **options):
    """Ajoute une locution de `speaker` après ce que contient le transcript du
    moteur, en respectant « la fin dit ce qui suit » (conception 2.4) : une
    locution ou un silence en cours est d'abord terminé par la prise de
    parole de `speaker` ; après un événement d'aparté vient un silence de
    0 s. Si l'ajout est refusé, la fin posée pour lui est retirée."""
    return _follow(
        transcript,
        EndCause.TAKE_FLOOR,
        speaker,
        lambda: transcript.add_locution(speaker, raw_text, **options),
    )


def follow_silence(transcript, ticks, **options):
    """Ajoute un silence après ce que contient le transcript du moteur : une
    locution en cours est d'abord terminée par son locuteur."""
    last = transcript.event(len(transcript) - 1) if len(transcript) else None
    if last is not None and last.type not in (EventType.LOCUTION, EventType.SILENCE):
        return transcript.add_silence(ticks, **options)
    speaker = last.speaker if last is not None and last.type is EventType.LOCUTION else None
    return _follow(
        transcript,
        EndCause.STOP_SPEAKING,
        speaker,
        lambda: transcript.add_silence(ticks, **options),
    )


_ASIDE_CAUSES = {
    EventType.ASIDE_START: EndCause.ASIDE_START,
    EventType.ASIDE_ADD_PARTICIPANT: EndCause.ASIDE_ADD,
    EventType.ASIDE_REMOVE_PARTICIPANT: EndCause.ASIDE_REMOVE,
    EventType.ASIDE_END: EndCause.ASIDE_END,
}


def follow_event(transcript, type, **options):
    """Ajoute un événement d'aparté après ce que contient le transcript du
    moteur : l'événement en cours est d'abord terminé par le MJ ; après un
    autre événement d'aparté vient un silence de 0 s."""
    return _follow(
        transcript,
        _ASIDE_CAUSES[type],
        transcript.game_master().id,
        lambda: transcript.add_event(type, **options),
    )


def _follow(transcript, cause, author, add):
    if len(transcript):
        last = transcript.event(len(transcript) - 1)
        if last.type not in (EventType.LOCUTION, EventType.SILENCE):
            last = transcript.add_silence(0)
        if last.end is None and author is not None:
            transcript.end_event(cause, author)
            try:
                return add()
            except ValueError:
                transcript.remove_end()
                raise
    return add()
