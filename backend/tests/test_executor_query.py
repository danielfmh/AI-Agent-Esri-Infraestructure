"""Tests for app/a2a/agents/executor_query.py — query validation helpers."""

import pytest

from app.a2a.agents.executor_query import validate_order_by, extract_filter_field


class TestValidateOrderBy:
    def test_none_returns_none(self):
        assert validate_order_by(None, ["magnitude"]) is None

    def test_empty_fields_returns_none(self):
        assert validate_order_by("magnitude DESC", []) is None

    def test_valid_field_with_direction(self):
        result = validate_order_by("magnitude DESC", ["magnitude", "depth"])
        assert result == "magnitude DESC"

    def test_valid_field_no_direction_defaults_asc(self):
        result = validate_order_by("magnitude", ["magnitude"])
        assert result == "magnitude ASC"

    def test_nonexistent_field_returns_none(self):
        result = validate_order_by("NONEXISTENT ASC", ["magnitude"])
        assert result is None

    def test_case_insensitive_matching(self):
        result = validate_order_by("MAGNITUDE desc", ["magnitude"])
        assert result is not None
        assert "magnitude" in result.lower()

    def test_invalid_direction_defaults_asc(self):
        result = validate_order_by("magnitude INVALID", ["magnitude"])
        assert result == "magnitude ASC"


class TestExtractFilterField:
    def test_equality(self):
        assert extract_filter_field("status = 'active'") == "status"

    def test_in_clause(self):
        assert extract_filter_field("field IN ('a','b')") == "field"

    def test_like_clause(self):
        assert extract_filter_field("name LIKE '%test%'") == "name"

    def test_one_equals_one(self):
        assert extract_filter_field("1=1") is None

    def test_none_input(self):
        assert extract_filter_field(None) is None

    def test_empty_string(self):
        assert extract_filter_field("") is None

    def test_parenthesized(self):
        assert extract_filter_field("(tipo = 'A') AND (estado = 'B')") == "tipo"

    def test_numeric_equality(self):
        assert extract_filter_field("count = 5") == "count"

    def test_not_in_clause(self):
        assert extract_filter_field("tipo NOT IN ('X','Y')") == "tipo"

    def test_between_clause(self):
        assert extract_filter_field("age BETWEEN 10 AND 20") == "age"

    def test_greater_than(self):
        assert extract_filter_field("magnitude > 5.0") == "magnitude"

    def test_less_than_equal(self):
        assert extract_filter_field("depth <= 100") == "depth"

    def test_is_null(self):
        assert extract_filter_field("name IS NULL") == "name"

    def test_not_like(self):
        assert extract_filter_field("campo NOT LIKE '%test%'") == "campo"

    def test_parenthesized_in(self):
        assert extract_filter_field("(status IN ('A','B'))") == "status"
