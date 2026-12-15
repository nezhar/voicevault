from enum import Enum

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.auth import require_templates_manage
from app.db.database import get_db
from app.models.schemas import SystemPromptResponse, SystemPromptUpdate
from app.models.user import User
from app.services.system_prompt_service import (
    SystemPromptService,
    validate_prompt_body,
)

router = APIRouter()


class SystemPromptTask(str, Enum):
    chat = "chat"
    summary = "summary"


# System prompts are org-wide configuration like the prompt templates, so the
# same templates.manage capability gates reads and writes (404 otherwise).


@router.get("/", response_model=list[SystemPromptResponse])
async def list_system_prompts(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_templates_manage),
):
    service = SystemPromptService(db)
    return service.list_prompts()


@router.put("/{task}", response_model=SystemPromptResponse)
async def update_system_prompt(
    task: SystemPromptTask,
    data: SystemPromptUpdate,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_templates_manage),
):
    try:
        validate_prompt_body(task.value, data.body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    service = SystemPromptService(db)
    return service.update_prompt(task.value, data.body)


@router.post("/{task}/reset", response_model=SystemPromptResponse)
async def reset_system_prompt(
    task: SystemPromptTask,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_templates_manage),
):
    service = SystemPromptService(db)
    return service.reset_to_default(task.value)
