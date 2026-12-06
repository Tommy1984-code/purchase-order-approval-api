import json
from typing import Any

from app.core.exceptions import NavResponseError


def parse_json_object(value: str) -> dict[str, Any]:
    text = value.strip().lstrip("\ufeff")
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise NavResponseError("Received invalid JSON") from exc

    if not isinstance(payload, dict):
        raise NavResponseError("Received an unexpected JSON structure")
    return payload


def parse_int(value: str) -> int:
    text = value.strip().lstrip("\ufeff")
    try:
        return int(text)
    except (ValueError, AttributeError) as exc:
        raise NavResponseError("Received an invalid number") from exc
