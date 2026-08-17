"""Typed, code-owned agent definitions.

V1 deliberately has no runtime authoring path. Codex changes this registry,
tests the change, and deploys it. The stable model can later be backed by a
versioned database repository without changing consumers.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class AgentDefinition:
    key: str
    version: int
    name: str
    description: str
    trigger_kind: str
    trigger_label: str
    group_keys: tuple[str, ...]
    recipient_roles: tuple[str, ...]
    channel: str
    template_key: Optional[str]
    enabled: bool


DEFINITIONS = (
    AgentDefinition(
        key="weekly-farm-reflection",
        version=1,
        name="Weekly farm reflection",
        description="Ask reviewed farmers for one short crop update with text, voice, or photo evidence.",
        trigger_kind="weekly",
        trigger_label="Weekly · exact day configured in code",
        group_keys=("*",),
        recipient_roles=("farmer",),
        channel="whatsapp_direct",
        template_key="daily-reflection",
        enabled=False,
    ),
    AgentDefinition(
        key="farmer-no-update-7d",
        version=1,
        name="No update in 7 days",
        description="Show admins and field workers where the reported field record is stale.",
        trigger_kind="daily_check",
        trigger_label="Daily source-backed check",
        group_keys=("*",),
        recipient_roles=("admin", "field_worker"),
        channel="in_app",
        template_key=None,
        enabled=True,
    ),
    AgentDefinition(
        key="disease-watch",
        version=1,
        name="Urgent reported problems",
        description="Surface reported disease or urgent operating problems for responsible admins and workers.",
        trigger_kind="source_event_check",
        trigger_label="On each safe source refresh",
        group_keys=("*",),
        recipient_roles=("admin", "field_worker"),
        channel="in_app",
        template_key=None,
        enabled=True,
    ),
)


def definitions() -> tuple[AgentDefinition, ...]:
    return DEFINITIONS


def definition(key: str) -> AgentDefinition:
    if not isinstance(key, str) or not key.strip():
        raise ValueError("agent key is required")
    normalized = key.strip()
    for item in DEFINITIONS:
        if item.key == normalized:
            return item
    raise ValueError("code-defined agent does not exist")
