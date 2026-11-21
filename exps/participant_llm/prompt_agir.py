"""Affiche un prompt `<agir>` tel que le participant LLM le construit, dans la
situation de la partie à 5 LLM qui dégénère (`exps/jobs/071-…log`) : Vera
présente la partie, Xéna lève la main au milieu de « choisir » et lui coupe la
parole, Vera la coupe à son tour et dit « on ». Question posée à Xéna, juste
après ce « on ».

La copie de Xéna est remplie par les mêmes opérations que le moteur lui
enverrait. Sans `--url`, le double déterministe du service rend le texte (le
gabarit de chat est alors factice, le message utilisateur exact) ; avec
`--url`, le serveur SGLang le rend avec le gabarit du modèle.

Usage : `uv run python exps/participant_llm/prompt_agir.py [--url http://localhost:30000]`.
"""

import argparse

from jidar.inference import FakeInferenceService, SGLangService
from jidar.participants.llm import DATA_DIR, LlmParticipant, ModelSheet, profile_text
from jidar.protocol import ReplicaOperation
from jidar.protocol import ReplicaOperationKind as K
from jidar.transcript import (
    AnnotationType,
    EndCause,
    Participant,
    ParticipantRole,
    cut_points,
    normalize,
    normalize_chunk,
)

PEOPLE = [
    Participant("vera", "Vera", ParticipantRole.GAME_MASTER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
    Participant("xena", "Xéna", ParticipantRole.PLAYER),
    Participant("walter", "Walter", ParticipantRole.PLAYER),
]
ALL = frozenset(p.id for p in PEOPLE)

OPENING = (
    "Bon, on va pouvoir commencer ! On est quatre joueurs pour cette petite session, alors "
    "on va faire court et efficace. On va commencer avec les personnages. Est-ce que vous "
    "voulez"
)


def op(kind, *data):
    return ReplicaOperation(kind, data)


def locution(speaker, raw):
    """Une locution ouverte (son tick d'ouverture), puis prolongée de son
    texte, comme le moteur la transmet."""
    text = normalize(raw)
    cuts = tuple(c.position for c in cut_points(text)) + (len(text),)
    return [op(K.ADD_LOCUTION, speaker, ALL), op(K.EXTEND_LOCUTION, text, cuts)]


def extension(raw, context):
    part = " " + normalize_chunk(raw, context=context)
    return op(K.EXTEND_LOCUTION, part, tuple(c.position for c in cut_points(part)) + (len(part),))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="", help="serveur SGLang (sinon, le double)")
    args = parser.parse_args()
    service = SGLangService(args.url) if args.url else FakeInferenceService()
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    xena = LlmParticipant("xena", PEOPLE, service, sheet, profile_text("Xéna"))
    for operation in [
        op(K.ADD_SILENCE, 1, ALL),
        op(K.END_EVENT, EndCause.TAKE_FLOOR, "vera"),
        *locution("vera", OPENING),
        op(K.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "xena", ALL, None, {}),
        extension("chois", OPENING),  # le début de « choisir »
        op(K.END_EVENT, EndCause.TAKE_FLOOR, "xena"),
        *locution("xena", "Oh, allez, on"),
        op(K.END_EVENT, EndCause.TAKE_FLOOR, "vera"),
        *locution("vera", "on"),
    ]:
        xena.apply(operation)
    event = len(xena.replica) - 1
    boundary = xena.replica.event(event).duration_ticks
    tokens, options = xena._question(event, boundary)
    print(f"Question à Xéna, frontière ({event}, {boundary}) :\n")
    print(service.detokenize(tokens))
    print("\nActions proposées :", [a.value for a in options])


if __name__ == "__main__":
    main()
