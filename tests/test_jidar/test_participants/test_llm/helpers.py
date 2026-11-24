from jidar.inference import FAKE_SKELETON, FakeInferenceService
from jidar.participants.llm.prompt import PromptBuilder
from jidar.transcript import Participant, ParticipantRole, TranscriptCore
from test_jidar.test_transcript.helpers import add_spoken, extension_content

SYSTEM = "Consignes."
PROFILE = "Profil de Zorro."


def make_participants():
    return [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="zorro", name="Zorro", role=ParticipantRole.PLAYER),
    ]


def make_replica():
    return TranscriptCore(make_participants())


def make_builder(service=None, form="liste_etat", newline="debut"):
    service = service or FakeInferenceService()
    builder = PromptBuilder(
        service, FAKE_SKELETON, SYSTEM, PROFILE, "zorro", "Zorro", form=form, newline=newline
    )
    return service, builder


def head():
    return (
        FAKE_SKELETON.before_system + SYSTEM + FAKE_SKELETON.system_to_user + PROFILE
        + "\n\nTranscript de la partie, jusqu'à l'instant présent :\n\n"
    )


def say(replica, speaker, text):
    add_spoken(replica, speaker, text)


def say_more(replica, text, context):
    replica.extend_locution(*extension_content(text, context))


def seen(service, transcript):
    """Le texte d'un transcript, sans les sauts de ligne qui finissent l'en-tête
    et que le transcript porte en réglage `debut` (conception 7.3)."""
    text = service.detokenize(transcript)
    assert not transcript or text.startswith("\n\n"), text
    return text.removeprefix("\n\n")

