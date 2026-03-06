"""Utilidades compartidas para procesamiento de respuestas LLM."""

import json
import re
import logging
from typing import Any

logger = logging.getLogger(__name__)


def _find_balanced_json(text: str) -> str | None:
    """Find the first balanced JSON object in text using brace counting.

    Unlike greedy regex ``r'\\{[\\s\\S]*\\}'``, this correctly handles
    nested objects and won't match content *between* two separate JSON blocks.

    Returns:
        The balanced JSON substring, or None if not found.
    """
    start = text.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False

    for i in range(start, len(text)):
        ch = text[i]

        if escape:
            escape = False
            continue

        if ch == "\\":
            if in_string:
                escape = True
            continue

        if ch == '"':
            in_string = not in_string
            continue

        if in_string:
            continue

        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]

    return None


def extract_json_from_response(
    response_text: str,
    expected_keys: list[str] | None = None,
    fallback: dict | None = None,
) -> dict[str, Any]:
    """Extrae JSON de respuesta LLM manejando markdown code blocks.

    Soporta múltiples formatos de respuesta:
    - JSON envuelto en ```json ... ```
    - JSON envuelto en ``` ... ```
    - JSON crudo en el texto

    Args:
        response_text: Texto crudo de la respuesta LLM
        expected_keys: Claves esperadas para validación (opcional)
        fallback: Diccionario por defecto si falla el parsing

    Returns:
        Diccionario parseado o fallback

    Examples:
        >>> extract_json_from_response('```json\\n{"key": "value"}\\n```')
        {'key': 'value'}

        >>> extract_json_from_response('Some text {"where_clause": "1=1"} more text',
        ...                            expected_keys=["where_clause"])
        {'where_clause': '1=1'}
    """
    fallback = fallback or {}
    response_text = response_text.strip()

    # Intentar extraer de code block markdown (```json o ```)
    json_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', response_text)
    if json_match:
        json_str = json_match.group(1).strip()
    else:
        # Use balanced brace parser instead of greedy regex
        json_str = _find_balanced_json(response_text) or response_text

    try:
        result = json.loads(json_str)

        # Validar claves esperadas si se proporcionaron
        if expected_keys:
            missing = [k for k in expected_keys if k not in result]
            if missing:
                logger.warning(f"Missing expected keys in LLM response: {missing}")

        return result

    except json.JSONDecodeError as e:
        logger.warning(f"JSON parse error: {e}")
        logger.debug(f"Attempted to parse: {json_str[:200]}...")
        return fallback


def extract_json_array_from_response(
    response_text: str,
    fallback: list | None = None,
) -> list[Any]:
    """Extrae un array JSON de respuesta LLM.

    Similar a extract_json_from_response pero para arrays.

    Args:
        response_text: Texto crudo de la respuesta LLM
        fallback: Lista por defecto si falla el parsing

    Returns:
        Lista parseada o fallback
    """
    fallback = fallback or []
    response_text = response_text.strip()

    # Intentar extraer de code block markdown
    json_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', response_text)
    if json_match:
        json_str = json_match.group(1).strip()
    else:
        # Buscar array JSON crudo
        json_match = re.search(r'\[[\s\S]*\]', response_text)
        json_str = json_match.group(0) if json_match else response_text

    try:
        result = json.loads(json_str)
        if isinstance(result, list):
            return result
        logger.warning("Parsed JSON is not an array, returning fallback")
        return fallback

    except json.JSONDecodeError as e:
        logger.warning(f"JSON array parse error: {e}")
        return fallback
