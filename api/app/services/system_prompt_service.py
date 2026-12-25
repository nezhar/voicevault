from string import Formatter

from loguru import logger
from sqlalchemy.orm import Session

from app.core.timeutils import utcnow
from app.models.system_prompt import SystemPrompt

DEFAULT_PROMPTS: dict[str, str] = {
    "chat": (
        "You are an AI assistant helping users analyze and discuss voice transcripts.\n"
        'You have access to a transcript from "{entry_title}".\n\n'
        "Speakers: {speakers}\n"
        "Additional context: {additional_context}\n\n"
        "TRANSCRIPT:\n"
        "{transcript}\n\n"
        "Guidelines:\n"
        "- Answer questions accurately using only the transcript content\n"
        "- Provide specific quotes when relevant\n"
        "- Help with analysis: key themes, action items, decisions, sentiment\n"
        "- If asked about something not in the transcript, say so clearly\n"
        "- Be concise but thorough"
    ),
    "summary": (
        "You are an expert analyst summarizing voice transcripts.\n"
        'The user message is the transcript of "{entry_title}".\n\n'
        "Speakers: {speakers}\n"
        "Additional context: {additional_context}\n\n"
        "Produce a structured summary with these sections:\n\n"
        "**Key Points** - the 3-5 most important topics discussed\n"
        "**Decisions Made** - concrete decisions or conclusions reached\n"
        "**Action Items** - tasks, owners, and deadlines if mentioned\n"
        "**Open Questions** - unresolved issues or topics needing follow-up\n\n"
        "Be factual. Only include sections where content exists in the transcript."
    ),
}


PLACEHOLDERS = ("entry_title", "transcript", "speakers", "additional_context")


def validate_prompt_body(task: str, body: str) -> None:
    """Refuse a prompt that would reach the LLM broken.

    Raises ValueError with a message for the person editing the prompt.
    """

    if not body.strip():
        raise ValueError(
            "A system prompt cannot be empty. Reset it to restore the default.",
        )

    try:
        fields = [name for _, name, _, _ in Formatter().parse(body) if name is not None]
    except ValueError:
        raise ValueError(
            "The prompt has an unmatched { or }. Write literal braces as {{ and }}.",
        ) from None

    for name in fields:
        if name not in PLACEHOLDERS:
            known = ", ".join("{" + placeholder + "}" for placeholder in PLACEHOLDERS)
            raise ValueError(
                f"Unknown placeholder {{{name}}}. Use {known}, "
                "and write literal braces as {{ and }}.",
            )

    try:
        body.format(**dict.fromkeys(PLACEHOLDERS, ""))
    except (KeyError, IndexError, ValueError) as exc:
        raise ValueError(f"The prompt cannot be filled in: {exc}") from None

    if task == "chat" and "transcript" not in fields:
        raise ValueError(
            "The chat prompt must contain {transcript}: it is the only way the "
            "transcript reaches the chat model.",
        )


def render_prompt_body(
    task: str,
    body: str,
    entry,
    transcript: str | None = None,
) -> str:
    """Fill a prompt's placeholders from the entry.

    `transcript` replaces the entry's transcript, e.g. with the notes taken
    from a transcript too long to send whole. A body whose placeholders cannot
    be filled (an unknown name, a stray brace) is used as it is, so a broken
    prompt degrades instead of failing every chat.
    """

    if transcript is None:
        transcript = getattr(entry, "transcript", None) or ""
    try:
        return body.format(
            entry_title=(getattr(entry, "title", None) or ""),
            transcript=transcript,
            speakers=(getattr(entry, "speakers", None) or "").strip(),
            additional_context=(
                getattr(entry, "additional_context", None) or ""
            ).strip(),
        )
    except (KeyError, IndexError, ValueError) as exc:
        logger.warning(
            f"Failed to render system prompt for task={task}: {exc!r}. Using raw body.",
        )
        return body


class SystemPromptService:
    def __init__(self, db: Session):
        self.db = db

    def get_prompt(self, task: str) -> str:
        row = self.db.query(SystemPrompt).filter(SystemPrompt.task == task).first()
        if row:
            return row.body
        return DEFAULT_PROMPTS.get(task, "")

    def render_prompt(self, task: str, entry) -> str:
        return render_prompt_body(task, self.get_prompt(task), entry)

    def update_prompt(self, task: str, body: str) -> SystemPrompt:
        row = self.db.query(SystemPrompt).filter(SystemPrompt.task == task).first()
        if row:
            row.body = body
            row.updated_at = utcnow()
        else:
            row = SystemPrompt(task=task, body=body, updated_at=utcnow())
            self.db.add(row)

        self.db.commit()
        self.db.refresh(row)
        return row

    def reset_to_default(self, task: str) -> SystemPrompt:
        return self.update_prompt(task, DEFAULT_PROMPTS[task])

    def seed_defaults(self) -> int:
        inserted = 0

        for task, body in DEFAULT_PROMPTS.items():
            existing = (
                self.db.query(SystemPrompt).filter(SystemPrompt.task == task).first()
            )
            if existing is None:
                self.db.add(SystemPrompt(task=task, body=body, updated_at=utcnow()))
                inserted += 1

        if inserted:
            self.db.commit()

        return inserted

    def list_prompts(self) -> list[SystemPrompt]:
        return self.db.query(SystemPrompt).all()
