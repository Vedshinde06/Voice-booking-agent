"""
Prompts Package.

Contains prompt templates for the booking agent.
"""
from app.prompts.booking import (
    SYSTEM_PROMPT,
    COLLECT_INFO_PROMPT,
    SLOT_SELECTION_PROMPT,
    CONFIRMATION_PROMPT,
    ERROR_RECOVERY_PROMPT,
)

__all__ = [
    "SYSTEM_PROMPT",
    "COLLECT_INFO_PROMPT",
    "SLOT_SELECTION_PROMPT",
    "CONFIRMATION_PROMPT",
    "ERROR_RECOVERY_PROMPT",
]