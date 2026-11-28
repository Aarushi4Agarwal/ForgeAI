"""Version-controlled prompt templates.

Each file in ``app/prompts/`` has two parts separated by marker lines:

    ### SYSTEM
    ...system instructions...
    ### USER
    ...user message with $placeholders...

Placeholders use ``string.Template`` ``$name`` syntax (not ``{}``), so JSON
examples inside prompts need no escaping. Rendering is strict: a missing
variable raises instead of silently sending a broken prompt.

The prompt *version* is the first 12 hex chars of the file's SHA-256, and it
is recorded with every LLM call, so any artifact can be traced back to the
exact prompt text that produced it.
"""

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

from app.core.exceptions import ExecutionError

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
_SYSTEM_MARKER = "### SYSTEM"
_USER_MARKER = "### USER"


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    system: str
    user: str


@dataclass(frozen=True)
class RenderedPrompt:
    name: str
    version: str
    system: str
    user: str


@lru_cache
def load_prompt(name: str, prompts_dir: Path = PROMPTS_DIR) -> PromptTemplate:
    path = prompts_dir / f"{name}.txt"
    if not path.is_file():
        raise ExecutionError(f"Prompt template '{name}' not found at {path}.")
    raw = path.read_text(encoding="utf-8")
    if _SYSTEM_MARKER not in raw or _USER_MARKER not in raw:
        raise ExecutionError(f"Prompt '{name}' must contain '{_SYSTEM_MARKER}' and '{_USER_MARKER}' sections.")
    system_part, user_part = raw.split(_SYSTEM_MARKER, 1)[1].split(_USER_MARKER, 1)
    return PromptTemplate(
        name=name,
        version=hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12],
        system=system_part.strip(),
        user=user_part.strip(),
    )


def render_prompt(name: str, **variables: object) -> RenderedPrompt:
    template = load_prompt(name)
    try:
        return RenderedPrompt(
            name=template.name,
            version=template.version,
            system=Template(template.system).substitute(variables),
            user=Template(template.user).substitute(variables),
        )
    except KeyError as exc:
        raise ExecutionError(f"Prompt '{name}' is missing variable {exc}.") from exc
