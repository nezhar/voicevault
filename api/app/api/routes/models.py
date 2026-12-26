"""GET /api/models: the LLM and ASR models a user may choose (LLM_MODELS, ASR_MODELS)."""

from fastapi import APIRouter, Depends

from app.core.auth import get_current_user
from app.core.config import settings
from app.models.schemas import ModelChoice, ModelsResponse
from app.models.user import User

router = APIRouter()


@router.get("", response_model=ModelsResponse)
async def list_models(_user: User = Depends(get_current_user)):
    """The models a chat, summary (`llm`) or transcription (`asr`) may name.

    `default` is used when a request names none; for ASR it is null when the
    worker falls back to its provider's own default model. A single option, or
    none, means there is nothing to choose.
    """

    return ModelsResponse(
        llm=ModelChoice(
            default=settings.llm_model,
            options=[option.as_dict() for option in settings.llm_model_options],
        ),
        asr=ModelChoice(
            default=settings.asr_model,
            options=[option.as_dict() for option in settings.asr_model_options],
        ),
    )
