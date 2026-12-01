"""Une conversation d'un tour avec le modèle du serveur — pour le juge et le
générateur (conception 9) : un message système, un message utilisateur, la
réponse entière, contrainte au besoin par une expression régulière."""

from jidar.inference import CancelToken, InferenceService, Sampling
from jidar.participants.llm import ModelSheet


def chat(
    service: InferenceService,
    sheet: ModelSheet,
    system: str,
    user: str,
    max_tokens: int,
    sampling: Sampling = Sampling(temperature=0.7),
    constraint: str | None = None,
) -> str:
    """La réponse du modèle à `user`, après `system`, dans son gabarit de chat
    tel que le décrit la fiche du modèle ; `constraint` : l'expression
    régulière que la réponse entière doit suivre."""
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    prompt = (skeleton.before_system + system + skeleton.system_to_user + user
              + skeleton.user_to_assistant)
    context = service.context(service.tokenize(prompt))
    try:
        return service.generate(context, [], max_tokens, sampling, constraint, None,
                                CancelToken()).text
    finally:
        service.release(context)
