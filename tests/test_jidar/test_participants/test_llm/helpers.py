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


def make_builder(service=None, form="liste_etat"):
    service = service or FakeInferenceService()
    builder = PromptBuilder(
        service, FAKE_SKELETON, SYSTEM, PROFILE, "zorro", "Zorro", form=form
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
