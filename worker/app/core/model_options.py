"""The LLM and ASR models a user may choose (LLM_MODELS / ASR_MODELS).

Each list is comma-separated model ids, or a JSON array whose items are ids or
{"id", "label", "description"} objects (JSON is needed when an id contains a
comma, such as AssemblyAI's "assemblyai-stt-3-7,universal-2"). The default
(LLM_MODEL, ASR_MODEL) is always allowed, listed or not. A request naming a
model outside the list is refused, so the administrator decides what may run.
"""

import json
from dataclasses import asdict, dataclass

MAX_MODEL_ID_LENGTH = 255


@dataclass(frozen=True)
class ModelOption:
    id: str
    label: str
    description: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _option(item, variable: str) -> ModelOption:
    if isinstance(item, str):
        item = {"id": item}
    if not isinstance(item, dict):
        raise ValueError(
            f"{variable} items must be model ids or objects with an id, got {item!r}",
        )
    unknown = set(item) - {"id", "label", "description"}
    if unknown:
        raise ValueError(
            f"{variable}: unknown keys {sorted(unknown)} (use id, label, description)",
        )
    model_id = item.get("id")
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError(f"{variable}: every model needs a non-empty string id")
    model_id = model_id.strip()
    if len(model_id) > MAX_MODEL_ID_LENGTH:
        raise ValueError(
            f"{variable}: model id longer than {MAX_MODEL_ID_LENGTH} characters",
        )
    label = item.get("label")
    description = item.get("description")
    for key, value in (("label", label), ("description", description)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{variable}: {key} of {model_id!r} must be a string")
    return ModelOption(
        id=model_id,
        label=(label or "").strip() or model_id,
        description=(description or "").strip() or None,
    )


def parse_model_options(raw: str | None, variable: str) -> list[ModelOption]:
    """Parse one *_MODELS value; raises ValueError naming the variable."""

    if raw is None or not raw.strip():
        return []
    raw = raw.strip()
    if raw.startswith("["):
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError(
                f"{variable} starts with '[' but is not a JSON array; use "
                'comma-separated ids or e.g. ["model-a", {"id": "model-b", '
                '"label": "Model B"}]',
            ) from None
    else:
        items = [part for part in raw.split(",") if part.strip()]

    options: list[ModelOption] = []
    seen: set[str] = set()
    for item in items:
        option = _option(item, variable)
        if option.id not in seen:
            seen.add(option.id)
            options.append(option)
    return options


def with_default(options: list[ModelOption], default: str | None) -> list[ModelOption]:
    """The options with the default first when it is not listed."""

    if not default or any(option.id == default for option in options):
        return options
    return [ModelOption(id=default, label=default), *options]


def choose(
    requested: str | None,
    options: list[ModelOption],
    default: str | None,
    kind: str,
) -> str | None:
    """Return the model to use: the requested one if allowed, else the default.

    A blank request means the default. Raises ValueError for a model outside
    the options, naming the ones that are allowed.
    """

    if requested is None or not requested.strip():
        return default
    requested = requested.strip()
    if any(option.id == requested for option in options):
        return requested
    if not options:
        raise ValueError(f"this server offers no {kind} model choice")
    allowed = ", ".join(option.id for option in options)
    raise ValueError(
        f"{kind} model {requested!r} is not available; choose one of: {allowed}",
    )
