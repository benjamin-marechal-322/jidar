"""Le service d'inférence (conception 7.2) : son interface, son double
déterministe pour les tests et ses adaptateurs de serveur."""

from .fake import FAKE_SKELETON, FakeCall, FakeInferenceService
from .service import (
    BACKGROUND_PRIORITY,
    Cancelled,
    CancelToken,
    ChatSkeleton,
    Context,
    Deadline,
    Generation,
    InferenceService,
    Sampling,
    TokenCache,
    deadline_priority,
)

__all__ = [
    "BACKGROUND_PRIORITY",
    "CancelToken",
    "Cancelled",
    "ChatSkeleton",
    "Context",
    "Deadline",
    "FAKE_SKELETON",
    "FakeCall",
    "FakeInferenceService",
    "Generation",
    "InferenceService",
    "Sampling",
    "TokenCache",
    "deadline_priority",
]
