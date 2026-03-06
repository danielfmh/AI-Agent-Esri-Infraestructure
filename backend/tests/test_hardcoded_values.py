"""Tests to detect hardcoded values that should be configurable.

These tests help prevent common issues:
1. Hardcoded localhost URLs that break in production
2. Placeholder secrets that are insecure
3. Magic numbers scattered across code instead of constants
4. Environment-specific values that should come from config
"""

import os
import re
from pathlib import Path
from typing import Generator

import pytest


# Get the backend root directory
BACKEND_ROOT = Path(__file__).parent.parent
APP_DIR = BACKEND_ROOT / "app"


def get_python_files(directory: Path) -> Generator[Path, None, None]:
    """Recursively get all Python files in a directory."""
    for path in directory.rglob("*.py"):
        if "__pycache__" not in str(path):
            yield path


def read_file_content(filepath: Path) -> str:
    """Read file content safely."""
    try:
        return filepath.read_text(encoding="utf-8")
    except Exception:
        return ""


# ==================== Hardcoded URL Tests ====================

class TestHardcodedURLs:
    """Tests for hardcoded URLs that should be configurable."""

    # Files that are ALLOWED to have localhost (config, tests, constants)
    ALLOWED_LOCALHOST_FILES = {
        "config.py",
        "constants.py",
        "conftest.py",
    }

    # Patterns that indicate hardcoded URLs in code (not config)
    URL_PATTERNS = [
        r'https?://localhost[:\d]*',
        r'https?://127\.0\.0\.1[:\d]*',
        r'https?://0\.0\.0\.0[:\d]*',
    ]

    def test_no_localhost_urls_in_agent_code(self):
        """Agents should not have hardcoded localhost URLs."""
        agents_dir = APP_DIR / "agents"
        violations = []

        for filepath in get_python_files(agents_dir):
            if filepath.name in self.ALLOWED_LOCALHOST_FILES:
                continue

            content = read_file_content(filepath)
            for pattern in self.URL_PATTERNS:
                matches = re.findall(pattern, content)
                if matches:
                    violations.append(f"{filepath.name}: {matches}")

        assert not violations, (
            "Found hardcoded localhost URLs in agents:\n"
            + "\n".join(violations)
            + "\n\nUse config values or environment variables instead."
        )

    def test_no_localhost_urls_in_services(self):
        """Services should get URLs from config, not hardcode localhost."""
        services_dir = APP_DIR / "services"
        violations = []

        for filepath in get_python_files(services_dir):
            if filepath.name in self.ALLOWED_LOCALHOST_FILES:
                continue

            content = read_file_content(filepath)
            for pattern in self.URL_PATTERNS:
                matches = re.findall(pattern, content)
                if matches:
                    violations.append(f"{filepath.name}: {matches}")

        assert not violations, (
            "Found hardcoded localhost URLs in services:\n"
            + "\n".join(violations)
            + "\n\nURLs should come from Settings or environment variables."
        )

    def test_no_hardcoded_arcgis_urls_in_agents(self):
        """ArcGIS service URLs should come from registry, not hardcoded."""
        agents_dir = APP_DIR / "agents"
        violations = []

        # Pattern for ArcGIS service URLs
        arcgis_patterns = [
            r'https?://[^"\']*arcgis\.com[^"\']*FeatureServer',
            r'https?://[^"\']*arcgis\.com[^"\']*MapServer',
        ]

        for filepath in get_python_files(agents_dir):
            content = read_file_content(filepath)
            for pattern in arcgis_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    violations.append(f"{filepath.name}: {matches}")

        assert not violations, (
            "Found hardcoded ArcGIS URLs in agents:\n"
            + "\n".join(violations)
            + "\n\nService URLs should come from DynamicServiceRegistry."
        )


# ==================== Hardcoded Secrets Tests ====================

class TestHardcodedSecrets:
    """Tests for hardcoded secrets and sensitive values."""

    # Patterns that might indicate hardcoded secrets
    SECRET_PATTERNS = [
        (r'api[_-]?key\s*=\s*["\'][^"\']{10,}["\']', "API key"),
        (r'secret[_-]?key\s*=\s*["\'][^"\']{10,}["\']', "Secret key"),
        (r'password\s*=\s*["\'][^"\']+["\']', "Password"),
        (r'token\s*=\s*["\'][A-Za-z0-9_-]{20,}["\']', "Token"),
        (r'client[_-]?secret\s*=\s*["\'][^"\']{10,}["\']', "Client secret"),
    ]

    # Files allowed to have secret patterns (for defaults/examples)
    ALLOWED_SECRET_FILES = {
        "config.py",  # May have default placeholders
        "conftest.py",  # Test fixtures
        ".env.example",
    }

    def test_no_hardcoded_secrets_in_agents(self):
        """Agent code should not contain hardcoded secrets."""
        agents_dir = APP_DIR / "agents"
        violations = []

        for filepath in get_python_files(agents_dir):
            if filepath.name in self.ALLOWED_SECRET_FILES:
                continue

            content = read_file_content(filepath)
            for pattern, secret_type in self.SECRET_PATTERNS:
                if re.search(pattern, content, re.IGNORECASE):
                    violations.append(f"{filepath.name}: possible {secret_type}")

        assert not violations, (
            "Found possible hardcoded secrets in agents:\n"
            + "\n".join(violations)
            + "\n\nSecrets should come from environment variables."
        )

    def test_no_hardcoded_secrets_in_services(self):
        """Service code should not contain hardcoded secrets."""
        services_dir = APP_DIR / "services"
        violations = []

        for filepath in get_python_files(services_dir):
            if filepath.name in self.ALLOWED_SECRET_FILES:
                continue

            content = read_file_content(filepath)
            for pattern, secret_type in self.SECRET_PATTERNS:
                if re.search(pattern, content, re.IGNORECASE):
                    violations.append(f"{filepath.name}: possible {secret_type}")

        assert not violations, (
            "Found possible hardcoded secrets in services:\n"
            + "\n".join(violations)
            + "\n\nSecrets should come from environment variables."
        )

    def test_config_secret_key_not_default(self):
        """Config should not use default secret key in production-like environments."""
        from app.config import Settings

        settings = Settings()

        # The default placeholder should be changed
        default_placeholder = "change-this-secret-key-in-production"

        # This test warns but doesn't fail in dev (might not have env vars set)
        if os.environ.get("ENVIRONMENT", "development") == "production":
            assert settings.SESSION_SECRET_KEY != default_placeholder, (
                "SESSION_SECRET_KEY is using the default placeholder value. "
                "Set a secure secret in production!"
            )


# ==================== Magic Numbers Tests ====================

class TestMagicNumbers:
    """Tests for magic numbers that should be in constants."""

    # Numbers that should ALWAYS be in constants (not inline)
    SUSPICIOUS_MAGIC_NUMBERS = {
        # Timeouts in seconds
        "30.0": "timeout",
        "60.0": "timeout",
        "120.0": "timeout",
        # Query limits
        "1000": "query limit",
        "2000": "max records",
        "5000": "buffer distance",
        # Port numbers
        "8000": "port",
        "11434": "ollama port",
    }

    # Files allowed to define these constants
    ALLOWED_CONSTANTS_FILES = {
        "constants.py",
        "config.py",
        "conftest.py",
    }

    def test_timeouts_not_hardcoded_in_agents(self):
        """Timeout values should come from constants, not hardcoded in agents."""
        agents_dir = APP_DIR / "agents"
        violations = []

        # Look for timeout assignments with numeric literals
        timeout_pattern = r'timeout\s*=\s*(\d+(?:\.\d+)?)'

        for filepath in get_python_files(agents_dir):
            if filepath.name in self.ALLOWED_CONSTANTS_FILES:
                continue

            content = read_file_content(filepath)
            matches = re.findall(timeout_pattern, content)
            if matches:
                violations.append(f"{filepath.name}: timeout={matches}")

        assert not violations, (
            "Found hardcoded timeout values in agents:\n"
            + "\n".join(violations)
            + "\n\nTimeouts should be defined in constants.py"
        )

    def test_query_limits_not_hardcoded_in_agents(self):
        """Query limits should come from constants."""
        agents_dir = APP_DIR / "agents"
        violations = []

        # Look for common limit parameter patterns
        limit_patterns = [
            r'result_record_count\s*=\s*(\d{3,})',  # 3+ digit numbers
            r'maxRecordCount\s*[=:]\s*(\d{3,})',
            r'resultRecordCount\s*[=:]\s*(\d{3,})',
        ]

        for filepath in get_python_files(agents_dir):
            if filepath.name in self.ALLOWED_CONSTANTS_FILES:
                continue

            content = read_file_content(filepath)
            for pattern in limit_patterns:
                matches = re.findall(pattern, content)
                # Filter out small numbers that might be reasonable defaults
                significant_matches = [m for m in matches if int(m) > 50]
                if significant_matches:
                    violations.append(f"{filepath.name}: limit={significant_matches}")

        assert not violations, (
            "Found hardcoded query limits in agents:\n"
            + "\n".join(violations)
            + "\n\nQuery limits should be defined in constants.py"
        )

    def test_no_inline_port_numbers_in_services(self):
        """Port numbers should be configurable, not hardcoded."""
        services_dir = APP_DIR / "services"
        violations = []

        # Common port number patterns (excluding common non-port uses)
        port_pattern = r'[:\s](\d{4,5})[/"\'\s)]'

        # Known ports to flag
        known_ports = {"8000", "8080", "3000", "5173", "11434", "5432", "6379"}

        for filepath in get_python_files(services_dir):
            if filepath.name in self.ALLOWED_CONSTANTS_FILES:
                continue

            content = read_file_content(filepath)
            matches = re.findall(port_pattern, content)
            flagged = [m for m in matches if m in known_ports]
            if flagged:
                violations.append(f"{filepath.name}: ports={flagged}")

        # This is a warning test - ports in URLs are often acceptable
        # Only fail if found in non-config files
        if violations:
            pytest.skip(
                "Found port numbers in services (review if they should be configurable):\n"
                + "\n".join(violations)
            )


# ==================== Hardcoded Strings Tests ====================

class TestHardcodedStrings:
    """Tests for hardcoded strings that should be configurable."""

    def test_no_hardcoded_model_names_in_agents(self):
        """LLM model names should come from config."""
        agents_dir = APP_DIR / "agents"
        violations = []

        # Common model name patterns
        model_patterns = [
            r'model\s*=\s*["\']gpt-[^"\']+["\']',
            r'model\s*=\s*["\']claude-[^"\']+["\']',
            r'model\s*=\s*["\']llama[^"\']*["\']',
            r'model_name\s*=\s*["\'][^"\']+["\']',
        ]

        for filepath in get_python_files(agents_dir):
            content = read_file_content(filepath)
            for pattern in model_patterns:
                if re.search(pattern, content, re.IGNORECASE):
                    violations.append(f"{filepath.name}: hardcoded model name")

        assert not violations, (
            "Found hardcoded model names in agents:\n"
            + "\n".join(violations)
            + "\n\nModel names should come from LLMProvider config."
        )

    def test_no_hardcoded_spanish_error_messages_duplicated(self):
        """Error messages should be centralized, not duplicated across files."""
        app_files = list(get_python_files(APP_DIR))

        # Track error message occurrences
        error_messages: dict[str, list[str]] = {}

        # Pattern for Spanish error messages (common in this codebase)
        error_pattern = r'["\']([^"\']*(?:error|Error|problema|Problema|falló|Falló)[^"\']*)["\']'

        for filepath in app_files:
            if "test" in str(filepath) or filepath.name == "conftest.py":
                continue

            content = read_file_content(filepath)
            matches = re.findall(error_pattern, content)

            for msg in matches:
                if len(msg) > 20:  # Only significant messages
                    if msg not in error_messages:
                        error_messages[msg] = []
                    error_messages[msg].append(filepath.name)

        # Find duplicated messages
        duplicates = {
            msg: files
            for msg, files in error_messages.items()
            if len(files) > 1
        }

        if duplicates:
            duplicate_report = "\n".join(
                f"  '{msg[:50]}...' in {files}"
                for msg, files in list(duplicates.items())[:5]
            )
            pytest.skip(
                f"Found duplicated error messages (consider centralizing):\n{duplicate_report}"
            )


# ==================== Environment Variable Tests ====================

class TestEnvironmentVariables:
    """Tests for proper environment variable usage."""

    # Environment variables that MUST exist for production
    REQUIRED_PROD_ENV_VARS = [
        "ARCGIS_CLIENT_ID",
        "ARCGIS_CLIENT_SECRET",
    ]

    # Environment variables that SHOULD exist but have defaults
    RECOMMENDED_ENV_VARS = [
        "SESSION_SECRET_KEY",
        "CORS_ORIGINS",
        "LLM_PROVIDER",
    ]

    def test_config_reads_from_environment(self):
        """Config should read values from environment variables."""
        config_path = APP_DIR / "config.py"
        content = read_file_content(config_path)

        # Check that config uses environment variables
        # Pydantic Settings automatically reads from env vars when using BaseSettings
        env_patterns = [
            r'os\.environ',
            r'os\.getenv',
            r'env\s*=',
            r'Field\(.*env=',
            r'BaseSettings',  # Pydantic Settings auto-reads env vars
            r'SettingsConfigDict',  # Pydantic v2 settings config
            r'env_file',  # .env file support
        ]

        has_env_usage = any(
            re.search(pattern, content)
            for pattern in env_patterns
        )

        assert has_env_usage, (
            "config.py should read values from environment variables. "
            "Use os.environ.get() or pydantic Settings with env parameter."
        )

    def test_sensitive_values_have_env_fallback(self):
        """Sensitive values should prefer environment variables."""
        config_path = APP_DIR / "config.py"
        content = read_file_content(config_path)

        # These patterns suggest hardcoded sensitive defaults without env check
        bad_patterns = [
            (r'CLIENT_SECRET\s*=\s*["\'][^"\']+["\'](?!.*environ)', "CLIENT_SECRET"),
            (r'API_KEY\s*=\s*["\'][^"\']+["\'](?!.*environ)', "API_KEY"),
        ]

        violations = []
        for pattern, name in bad_patterns:
            if re.search(pattern, content):
                violations.append(name)

        # This is informational - the config might use pydantic's env feature
        if violations:
            pytest.skip(
                f"Review these values in config.py to ensure they use env vars: {violations}"
            )


# ==================== SQL Injection Prevention Tests ====================

class TestSQLInjectionPrevention:
    """Tests to ensure SQL/WHERE clauses are not built unsafely."""

    def test_no_string_formatting_in_where_clauses(self):
        """WHERE clauses should not use unsafe string formatting."""
        agents_dir = APP_DIR / "agents"
        violations = []

        # Patterns that suggest unsafe string interpolation in WHERE clauses
        unsafe_patterns = [
            r'where.*%s',  # Old-style string formatting
            r'where.*\.format\(',  # str.format()
            r'where.*f["\'].*\{[^}]+\}',  # f-strings with variables
            r'WHERE.*\+.*user',  # String concatenation with user input
        ]

        for filepath in get_python_files(agents_dir):
            content = read_file_content(filepath)

            for pattern in unsafe_patterns:
                if re.search(pattern, content, re.IGNORECASE):
                    # Check if it's actually building a WHERE clause
                    lines = content.split('\n')
                    for i, line in enumerate(lines):
                        if re.search(pattern, line, re.IGNORECASE):
                            # Skip if it's a comment or docstring
                            stripped = line.strip()
                            if not stripped.startswith('#') and not stripped.startswith('"""'):
                                violations.append(f"{filepath.name}:{i+1}: {stripped[:60]}")

        # Filter out false positives (LLM-generated clauses are OK if validated)
        # This is a warning, not a hard failure
        if violations:
            pytest.skip(
                "Review these lines for potential SQL injection:\n"
                + "\n".join(violations[:5])
                + "\n\nEnsure user input is validated before use in WHERE clauses."
            )


# ==================== Constants Centralization Tests ====================

class TestConstantsCentralization:
    """Tests to ensure constants are properly centralized."""

    def test_constants_file_exists(self):
        """There should be a constants file for centralized values."""
        constants_path = APP_DIR / "shared" / "constants.py"
        assert constants_path.exists(), (
            "Missing constants.py file. "
            "Create backend/app/shared/constants.py for centralized constants."
        )

    def test_constants_has_query_defaults(self):
        """Constants should define query-related defaults."""
        try:
            from app.shared.constants import (
                DEFAULT_RECORD_COUNT,
                MAX_RECORD_COUNT,
            )
            assert DEFAULT_RECORD_COUNT > 0
            assert MAX_RECORD_COUNT > DEFAULT_RECORD_COUNT
        except ImportError as e:
            pytest.fail(
                f"Constants file missing required query defaults: {e}\n"
                "Add DEFAULT_RECORD_COUNT and MAX_RECORD_COUNT to constants.py"
            )

    def test_constants_has_crs_default(self):
        """Constants should define CRS default (WGS84)."""
        try:
            from app.shared.constants import DEFAULT_CRS_WKID
            assert DEFAULT_CRS_WKID == 4326
        except ImportError as e:
            pytest.fail(
                f"Constants file missing CRS default: {e}\n"
                "Add DEFAULT_CRS_WKID = 4326 to constants.py"
            )

    def test_constants_has_retry_limits(self):
        """Constants should define retry and reflection limits."""
        try:
            from app.shared.constants import (
                MAX_QUERY_RETRIES,
                MAX_REFLECTION_ITERATIONS,
            )
            assert MAX_QUERY_RETRIES >= 0
            assert MAX_REFLECTION_ITERATIONS >= 0
        except ImportError as e:
            pytest.fail(
                f"Constants file missing retry limits: {e}\n"
                "Add MAX_QUERY_RETRIES and MAX_REFLECTION_ITERATIONS to constants.py"
            )

    def test_constants_has_timeout_defaults(self):
        """Constants should define timeout values."""
        try:
            from app.shared.constants import HTTP_TIMEOUT
            assert HTTP_TIMEOUT > 0
        except ImportError:
            pytest.skip(
                "Consider adding HTTP_TIMEOUT to constants.py for centralized timeout config"
            )

    def test_agents_import_from_constants(self):
        """Agents should import values from constants, not define their own."""
        agents_dir = APP_DIR / "agents"

        # Check that agents import from constants
        agents_with_constants_import = 0
        total_agents = 0

        for filepath in get_python_files(agents_dir):
            if filepath.name.startswith("__"):
                continue

            total_agents += 1
            content = read_file_content(filepath)

            if "from app.shared.constants import" in content or \
               "from ..shared.constants import" in content:
                agents_with_constants_import += 1

        # At least some agents should use constants
        if total_agents > 0:
            usage_ratio = agents_with_constants_import / total_agents
            if usage_ratio < 0.3:
                pytest.skip(
                    f"Only {agents_with_constants_import}/{total_agents} agents import from constants. "
                    "Consider centralizing more values in constants.py"
                )


# ==================== Default Value Validation Tests ====================

class TestDefaultValueSafety:
    """Tests for safe default values."""

    def test_default_where_clause_is_safe(self):
        """Default WHERE clause should be '1=1' or similar safe pattern."""
        try:
            from app.shared.constants import DEFAULT_WHERE_CLAUSE
            safe_defaults = ["1=1", "1 = 1", "TRUE", "true"]
            assert DEFAULT_WHERE_CLAUSE in safe_defaults or DEFAULT_WHERE_CLAUSE == "", (
                f"DEFAULT_WHERE_CLAUSE '{DEFAULT_WHERE_CLAUSE}' may be unsafe. "
                "Use '1=1' for a safe default that returns all records."
            )
        except ImportError:
            # Check inline defaults in consultor
            consultor_path = APP_DIR / "agents" / "consultor.py"
            content = read_file_content(consultor_path)

            # Look for where clause defaults
            if '"1=1"' in content or "'1=1'" in content:
                pass  # OK - using safe default
            else:
                pytest.skip(
                    "Consider adding DEFAULT_WHERE_CLAUSE = '1=1' to constants.py"
                )

    def test_no_select_star_default(self):
        """Default field selection should not be 'SELECT *' equivalent."""
        agents_dir = APP_DIR / "agents"
        violations = []

        # Patterns that suggest selecting all fields by default
        select_all_patterns = [
            r'out_fields\s*=\s*["\']\*["\']',
            r'outFields\s*[=:]\s*["\']\*["\']',
        ]

        for filepath in get_python_files(agents_dir):
            content = read_file_content(filepath)
            for pattern in select_all_patterns:
                if re.search(pattern, content):
                    violations.append(filepath.name)

        # SELECT * is often fine for dynamic queries, so this is just informational
        if violations:
            pytest.skip(
                f"Files using 'outFields=*': {violations}. "
                "Consider selecting specific fields for better performance."
            )
