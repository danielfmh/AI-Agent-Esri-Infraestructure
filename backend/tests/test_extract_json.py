"""Tests for app/utils/llm_helpers.py — JSON extraction from LLM responses."""

import pytest

from app.utils.llm_helpers import (
    extract_json_from_response,
    extract_json_array_from_response,
    _find_balanced_json,
)


class TestFindBalancedJson:
    def test_simple_object(self):
        assert _find_balanced_json('{"key": "val"}') == '{"key": "val"}'

    def test_nested_object(self):
        text = '{"outer": {"inner": "val"}}'
        assert _find_balanced_json(text) == text

    def test_no_json(self):
        assert _find_balanced_json("plain text no json") is None

    def test_unbalanced_braces(self):
        assert _find_balanced_json('{"key": "val"') is None

    def test_escaped_quotes(self):
        text = r'{"s": "O\"Brien"}'
        result = _find_balanced_json(text)
        assert result is not None
        assert "O\\\"Brien" in result


class TestExtractJsonFromResponse:
    def test_markdown_code_block(self):
        text = '```json\n{"key": "value"}\n```'
        result = extract_json_from_response(text)
        assert result == {"key": "value"}

    def test_markdown_code_block_no_lang(self):
        text = '```\n{"key": "value"}\n```'
        result = extract_json_from_response(text)
        assert result == {"key": "value"}

    def test_raw_json_in_text(self):
        text = 'Some text {"key": "val"} more text'
        result = extract_json_from_response(text)
        assert result == {"key": "val"}

    def test_nested_json(self):
        text = '{"outer": {"inner": "val"}}'
        result = extract_json_from_response(text)
        assert result == {"outer": {"inner": "val"}}

    def test_unbalanced_returns_fallback(self):
        text = '{"key": "val"'
        result = extract_json_from_response(text, fallback={"default": True})
        assert result == {"default": True}

    def test_expected_keys_missing_still_returns(self):
        text = '{"a": 1}'
        result = extract_json_from_response(text, expected_keys=["a", "b"])
        # Should still return the parsed dict even with missing keys
        assert result == {"a": 1}

    def test_fallback_defaults_to_empty_dict(self):
        result = extract_json_from_response("not json at all")
        assert result == {}


class TestExtractJsonArrayFromResponse:
    def test_simple_array(self):
        text = "[1, 2, 3]"
        result = extract_json_array_from_response(text)
        assert result == [1, 2, 3]

    def test_array_in_code_block(self):
        text = '```json\n["a", "b"]\n```'
        result = extract_json_array_from_response(text)
        assert result == ["a", "b"]

    def test_not_array_returns_fallback(self):
        text = '{"key": "val"}'
        result = extract_json_array_from_response(text, fallback=["default"])
        assert result == ["default"]

    def test_invalid_json_returns_fallback(self):
        result = extract_json_array_from_response("not json")
        assert result == []
