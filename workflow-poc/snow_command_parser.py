"""
Parses structured !snow incident commands from raw chat message text.

Command syntax (all fields after the two quoted strings are optional):
    !snow incident "short title" "longer description" priority:High category:Software
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


SNOW_COMMAND_PREFIX = "!snow incident"
DEFAULT_PRIORITY_CODE = "3"  # Medium — ServiceNow's mid-tier default
DEFAULT_CATEGORY = "software"

# Maps human-readable priority labels to ServiceNow Table API priority field codes.
PRIORITY_LABEL_TO_CODE: dict[str, str] = {
    "critical": "1",
    "high": "2",
    "medium": "3",
    "low": "4",
}

_QUOTED_STRING_PATTERN = re.compile(r'"([^"]+)"')
_PRIORITY_PATTERN = re.compile(r"priority:(\w+)", re.IGNORECASE)
_CATEGORY_PATTERN = re.compile(r"category:(\S+)", re.IGNORECASE)


@dataclass
class ParsedIncidentCommand:
    """A validated incident command extracted from a raw chat message."""

    short_description: str
    description: str
    priority_code: str
    category: str


class SnowCommandParser:
    """Parses !snow incident commands from raw chat message text into structured data."""

    def parse_command(self, raw_message_text: str) -> Optional[ParsedIncidentCommand]:
        """
        Parse a raw chat message into a structured incident creation command.

        Returns None when the message is not a valid !snow incident command — the caller
        should silently skip it rather than treating the absence as an error.
        """
        stripped_message = raw_message_text.strip()
        if not stripped_message.lower().startswith(SNOW_COMMAND_PREFIX):
            return None

        quoted_strings = _QUOTED_STRING_PATTERN.findall(stripped_message)
        if len(quoted_strings) < 2:
            # Both title and description are required to open a meaningful ticket.
            return None

        return ParsedIncidentCommand(
            short_description=quoted_strings[0].strip(),
            description=quoted_strings[1].strip(),
            priority_code=self._extract_priority_code(stripped_message),
            category=self._extract_category(stripped_message),
        )

    def _extract_priority_code(self, raw_message_text: str) -> str:
        priority_match = _PRIORITY_PATTERN.search(raw_message_text)
        if not priority_match:
            return DEFAULT_PRIORITY_CODE
        priority_label = priority_match.group(1).lower()
        return PRIORITY_LABEL_TO_CODE.get(priority_label, DEFAULT_PRIORITY_CODE)

    def _extract_category(self, raw_message_text: str) -> str:
        category_match = _CATEGORY_PATTERN.search(raw_message_text)
        if not category_match:
            return DEFAULT_CATEGORY
        return category_match.group(1)
