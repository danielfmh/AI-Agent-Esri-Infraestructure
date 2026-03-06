"""Query builder utilities for ArcGIS Feature Services."""

import re
from typing import Any

# Allowed SQL operators for WHERE clauses
ALLOWED_OPERATORS = {
    '=', '>', '<', '>=', '<=', '<>', '!=',
    'LIKE', 'NOT LIKE', 'IN', 'NOT IN',
    'BETWEEN', 'IS NULL', 'IS NOT NULL',
    'AND', 'OR', 'NOT'
}

# Dangerous SQL keywords/patterns to block
DANGEROUS_PATTERNS = ['DROP', 'DELETE', 'UPDATE', 'INSERT', 'TRUNCATE',
                      'ALTER', 'CREATE', 'EXEC', 'EXECUTE', '--', ';']


def validate_where_clause(
    where: str,
    allowed_fields: list[str] | None = None
) -> tuple[bool, str]:
    """Validate a WHERE clause for SQL injection and dangerous patterns.

    Args:
        where: The WHERE clause to validate
        allowed_fields: Optional list of allowed field names. If provided,
                       only these fields can be used in the query.

    Returns:
        Tuple of (is_valid, message) where message is "OK" on success
        or an error description on failure.
    """
    if not where or where.strip() == "1=1":
        return True, "OK"

    where_upper = where.upper()

    # Check for dangerous patterns
    for pattern in DANGEROUS_PATTERNS:
        if pattern in where_upper:
            return False, f"Dangerous pattern detected: {pattern}"

    # If allowed_fields is provided, validate that only those fields are used
    if allowed_fields:
        # Extract field names from the WHERE clause
        # Match word before comparison operators
        field_pattern = r'\b([a-zA-Z_][a-zA-Z0-9_]*)\b\s*(?:=|>|<|>=|<=|<>|!=|LIKE|IN|BETWEEN|IS)'
        used_fields = re.findall(field_pattern, where, re.IGNORECASE)

        # Normalize allowed fields for case-insensitive comparison
        allowed_upper = {f.upper() for f in allowed_fields}

        for field in used_fields:
            if field.upper() not in allowed_upper:
                # Skip SQL keywords that might be matched
                if field.upper() not in ALLOWED_OPERATORS:
                    return False, f"Field not allowed: {field}"

    return True, "OK"


def build_where_clause(filters: dict[str, Any]) -> str:
    """Build a WHERE clause from a dictionary of filters.

    Supports SQL-92 syntax for ArcGIS REST API:
    - Comparison operators: =, <>, !=, >, <, >=, <=
    - LIKE with % wildcards
    - IN (value1, value2, ...)
    - BETWEEN value1 AND value2
    - IS NULL, IS NOT NULL
    - AND, OR, NOT logical operators

    Args:
        filters: Dictionary of field:value pairs. Values can be:
            - Simple values (string, int, float, bool)
            - String with operator prefix ("> 5", "<= 100", "LIKE %pattern%")
            - Dict with operator and value keys

    Returns:
        SQL WHERE clause string
    """
    if not filters:
        return "1=1"

    conditions = []

    for field, value in filters.items():
        condition = _build_condition(field, value)
        if condition:
            conditions.append(condition)

    return " AND ".join(conditions) if conditions else "1=1"


def _build_condition(field: str, value: Any) -> str | None:
    """Build a single condition for a field.

    Args:
        field: Field name
        value: Filter value (various formats supported)

    Returns:
        SQL condition string or None if invalid
    """
    if value is None:
        return f"{field} IS NULL"

    if isinstance(value, bool):
        return f"{field} = {1 if value else 0}"

    if isinstance(value, (int, float)):
        return f"{field} = {value}"

    if isinstance(value, str):
        return _build_string_condition(field, value)

    if isinstance(value, dict):
        return _build_dict_condition(field, value)

    if isinstance(value, list):
        # List of values → IN clause
        vals = ", ".join(
            f"'{v}'" if isinstance(v, str) else str(v) for v in value
        )
        return f"{field} IN ({vals})"

    return None


def _build_string_condition(field: str, value: str) -> str:
    """Build condition from string value.

    Handles:
    - Operator prefix: "> 5", "<= 100", "!= 'value'"
    - LIKE patterns: "LIKE %pattern%"
    - IN lists: "IN ('a', 'b', 'c')"
    - BETWEEN ranges: "BETWEEN 10 AND 100"
    - IS NULL/IS NOT NULL
    - Simple equality

    Args:
        field: Field name
        value: String value with optional operator

    Returns:
        SQL condition string
    """
    value = value.strip()
    value_upper = value.upper()

    # Handle IS NULL / IS NOT NULL
    if value_upper == "IS NULL":
        return f"{field} IS NULL"
    if value_upper == "IS NOT NULL":
        return f"{field} IS NOT NULL"

    # Handle BETWEEN
    between_match = re.match(r'^BETWEEN\s+(\S+)\s+AND\s+(\S+)$', value, re.IGNORECASE)
    if between_match:
        val1 = _parse_value(between_match.group(1))
        val2 = _parse_value(between_match.group(2))
        return f"{field} BETWEEN {val1} AND {val2}"

    # Handle IN clause
    in_match = re.match(r'^(NOT\s+)?IN\s*\((.+)\)$', value, re.IGNORECASE)
    if in_match:
        not_prefix = "NOT " if in_match.group(1) else ""
        in_values = in_match.group(2).strip()
        return f"{field} {not_prefix}IN ({in_values})"

    # Handle LIKE clause
    if value_upper.startswith("LIKE "):
        pattern = value[5:].strip().strip("'\"")
        # If pattern doesn't have wildcards, add them
        if '%' not in pattern and '_' not in pattern:
            pattern = f"%{pattern}%"
        return f"UPPER({field}) LIKE UPPER('{pattern}')"

    # Handle NOT LIKE
    if value_upper.startswith("NOT LIKE "):
        pattern = value[9:].strip().strip("'\"")
        if '%' not in pattern and '_' not in pattern:
            pattern = f"%{pattern}%"
        return f"UPPER({field}) NOT LIKE UPPER('{pattern}')"

    # Handle comparison operators at start: >, <, >=, <=, <>, !=, =
    operator_match = re.match(r'^([><=!]{1,2})\s*(.+)$', value)
    if operator_match:
        operator = operator_match.group(1)
        val = operator_match.group(2).strip()
        parsed_val = _parse_value(val)
        return f"{field} {operator} {parsed_val}"

    # Regular string equality
    escaped = value.replace("'", "''")
    return f"{field} = '{escaped}'"


def _build_dict_condition(field: str, value: dict) -> str | None:
    """Build condition from dict value.

    Expected format: {"operator": "LIKE|IN|BETWEEN|>|<|etc", "value": ...}

    Args:
        field: Field name
        value: Dict with operator and value

    Returns:
        SQL condition string or None if invalid
    """
    operator = value.get("operator", "=").upper()
    val = value.get("value")

    if val is None and operator not in ("IS NULL", "IS NOT NULL"):
        return None

    # Handle LIKE
    if operator == "LIKE":
        pattern = str(val)
        if '%' not in pattern and '_' not in pattern:
            pattern = f"%{pattern}%"
        return f"UPPER({field}) LIKE UPPER('{pattern}')"

    # Handle NOT LIKE
    if operator == "NOT LIKE":
        pattern = str(val)
        if '%' not in pattern and '_' not in pattern:
            pattern = f"%{pattern}%"
        return f"UPPER({field}) NOT LIKE UPPER('{pattern}')"

    # Handle IN / NOT IN
    if operator in ("IN", "NOT IN"):
        if isinstance(val, list):
            vals = ", ".join(
                f"'{v}'" if isinstance(v, str) else str(v) for v in val
            )
            return f"{field} {operator} ({vals})"
        elif isinstance(val, str):
            return f"{field} {operator} ({val})"
        return None

    # Handle BETWEEN
    if operator == "BETWEEN":
        if isinstance(val, list) and len(val) == 2:
            val1 = _format_value(val[0])
            val2 = _format_value(val[1])
            return f"{field} BETWEEN {val1} AND {val2}"
        return None

    # Handle IS NULL / IS NOT NULL
    if operator == "IS NULL":
        return f"{field} IS NULL"
    if operator == "IS NOT NULL":
        return f"{field} IS NOT NULL"

    # Handle comparison operators
    if operator in (">", "<", ">=", "<=", "<>", "!=", "="):
        formatted_val = _format_value(val)
        return f"{field} {operator} {formatted_val}"

    return None


def _parse_value(val: str) -> str:
    """Parse a value string, returning formatted SQL value.

    Args:
        val: Value string (may be quoted or numeric)

    Returns:
        SQL-formatted value
    """
    val = val.strip()

    # Already quoted
    if (val.startswith("'") and val.endswith("'")) or \
       (val.startswith('"') and val.endswith('"')):
        return val

    # Try to parse as number
    try:
        if '.' in val:
            return str(float(val))
        return str(int(val))
    except ValueError:
        # Return as quoted string
        escaped = val.replace("'", "''")
        return f"'{escaped}'"


def _format_value(val: Any) -> str:
    """Format a value for SQL.

    Args:
        val: Value to format

    Returns:
        SQL-formatted value string
    """
    if isinstance(val, str):
        escaped = val.replace("'", "''")
        return f"'{escaped}'"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, (int, float)):
        return str(val)
    return f"'{val}'"


def build_buffer_geometry(
    longitude: float,
    latitude: float,
    distance: float,
    unit: str = "meters",
) -> dict[str, Any]:
    """Build a buffer geometry for spatial queries.

    Args:
        longitude: Center longitude
        latitude: Center latitude
        distance: Buffer distance
        unit: Distance unit (meters, feet, miles, kilometers)

    Returns:
        Buffer geometry object
    """
    # For simple circular buffers, we can use an envelope approximation
    # For more accurate buffers, use the geometry service

    # Approximate degrees per meter at equator
    meters_per_degree = 111320

    # Convert distance to degrees (rough approximation)
    unit_multipliers = {
        "meters": 1,
        "feet": 0.3048,
        "miles": 1609.34,
        "kilometers": 1000,
    }

    distance_meters = distance * unit_multipliers.get(unit, 1)
    distance_degrees = distance_meters / meters_per_degree

    return {
        "xmin": longitude - distance_degrees,
        "ymin": latitude - distance_degrees,
        "xmax": longitude + distance_degrees,
        "ymax": latitude + distance_degrees,
        "spatialReference": {"wkid": 4326},
    }


def build_extent_geometry(
    xmin: float, ymin: float, xmax: float, ymax: float
) -> dict[str, Any]:
    """Build an extent/envelope geometry.

    Args:
        xmin: Minimum X (longitude)
        ymin: Minimum Y (latitude)
        xmax: Maximum X (longitude)
        ymax: Maximum Y (latitude)

    Returns:
        Extent geometry object
    """
    return {
        "xmin": xmin,
        "ymin": ymin,
        "xmax": xmax,
        "ymax": ymax,
        "spatialReference": {"wkid": 4326},
    }


def build_point_geometry(longitude: float, latitude: float) -> dict[str, Any]:
    """Build a point geometry.

    Args:
        longitude: Point longitude
        latitude: Point latitude

    Returns:
        Point geometry object
    """
    return {
        "x": longitude,
        "y": latitude,
        "spatialReference": {"wkid": 4326},
    }


def build_polygon_geometry(rings: list[list[list[float]]]) -> dict[str, Any]:
    """Build a polygon geometry.

    Args:
        rings: List of rings, each ring is a list of [x, y] coordinate pairs

    Returns:
        Polygon geometry object
    """
    return {
        "rings": rings,
        "spatialReference": {"wkid": 4326},
    }


def build_statistics(
    field: str,
    stat_type: str = "COUNT",
    out_name: str | None = None,
) -> dict[str, str]:
    """Build a statistics definition.

    Args:
        field: Field to calculate statistics on
        stat_type: Type of statistic (COUNT, SUM, AVG, MIN, MAX, STDDEV, VAR)
        out_name: Output field name (defaults to stat_type_field)

    Returns:
        Statistics definition object
    """
    return {
        "statisticType": stat_type.upper(),
        "onStatisticField": field,
        "outStatisticFieldName": out_name or f"{stat_type.lower()}_{field}",
    }
