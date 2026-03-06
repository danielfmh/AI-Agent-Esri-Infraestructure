"""Dynamic service registry for ArcGIS Feature Services.

This module provides a dynamic registry that builds from WebMap layers
selected by the authenticated user. There are no static/public services -
all services come from the user's selected Enterprise WebMap.
"""

import logging
import re
from typing import Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ServiceConfig(BaseModel):
    """Configuration for an ArcGIS service."""

    url: str
    name: str
    layer_id: int = 0
    requires_auth: bool = True
    description: str = ""


class DynamicServiceRegistry:
    """Dynamic service registry built from WebMap layers.

    This registry is constructed dynamically based on the layers present
    in a user's selected WebMap from ArcGIS Enterprise. The LLM can only
    query services that are available in the current map context.
    """

    def __init__(self, webmap_layers: list[dict] | None = None):
        """Initialize the registry from WebMap layers.

        Args:
            webmap_layers: List of layer dictionaries with id, title, url, etc.
        """
        self.services: dict[str, ServiceConfig] = {}
        self._layer_mapping: dict[str, str] = {}  # Maps normalized keys to layer IDs
        self._url_to_key: dict[str, str] = {}  # Maps URLs to keys for reverse lookup

        if webmap_layers:
            self._build_from_layers(webmap_layers)

    def _build_from_layers(self, layers: list[dict]) -> None:
        """Build service configurations from WebMap layers."""
        for layer in layers:
            url = layer.get("url", "")
            if not url:
                continue

            title = layer.get("title", "Untitled")
            layer_id = layer.get("id", f"layer-{len(self.services)}")

            # Normalize the key for natural language matching
            key = self._normalize_key(title)

            # Extract layer index from URL if present (e.g., /FeatureServer/0)
            layer_index = self._extract_layer_index(url)

            self.services[key] = ServiceConfig(
                url=url,
                name=title,
                layer_id=layer_index,
                requires_auth=True,
                description=f"Capa del mapa: {title}",
            )

            self._layer_mapping[key] = layer_id
            self._url_to_key[url] = key

            # Add common aliases for better matching
            self._add_aliases(key, title, layer_id)

        logger.info(
            f"DynamicServiceRegistry built with {len(self.services)} services: "
            f"{list(self.services.keys())}"
        )

    def _extract_layer_index(self, url: str) -> int:
        """Extract layer index from URL (e.g., /FeatureServer/0 -> 0)."""
        layer_index = 0
        for pattern in ["/FeatureServer/", "/MapServer/"]:
            if pattern in url:
                try:
                    parts = url.split(pattern)
                    if len(parts) > 1 and parts[1]:
                        # Get the number after the pattern
                        num_str = parts[1].split("/")[0].split("?")[0]
                        if num_str.isdigit():
                            layer_index = int(num_str)
                except (ValueError, IndexError):
                    pass
                break
        return layer_index

    def _normalize_key(self, title: str) -> str:
        """Normalize a layer title to a service key.

        Examples:
            "World Cities (2024)" -> "world_cities_2024"
            "Departamentos de Colombia" -> "departamentos_de_colombia"
        """
        # Remove special characters except spaces, convert to lowercase
        key = re.sub(r"[^\w\s]", "", title.lower())
        # Replace multiple spaces with single underscore
        key = re.sub(r"\s+", "_", key.strip())
        return key

    def _add_aliases(self, key: str, title: str, layer_id: str) -> None:
        """Add common aliases for better natural language matching."""
        # Add singular/plural variations
        if key.endswith("s") and len(key) > 2:
            singular = key[:-1]
            if singular not in self._layer_mapping:
                self._layer_mapping[singular] = layer_id
        elif key.endswith("es") and len(key) > 3:
            singular = key[:-2]
            if singular not in self._layer_mapping:
                self._layer_mapping[singular] = layer_id
        else:
            # Add plural forms
            if key.endswith("y"):
                plural = key[:-1] + "ies"
            else:
                plural = key + "s"
            if plural not in self._layer_mapping:
                self._layer_mapping[plural] = layer_id

        # Add title words as individual aliases
        words = title.lower().split()
        for word in words:
            normalized_word = re.sub(r"[^\w]", "", word)
            if len(normalized_word) > 3 and normalized_word not in self._layer_mapping:
                self._layer_mapping[normalized_word] = layer_id

    def get_service_config(self, layer_type: str) -> Optional[ServiceConfig]:
        """Get service configuration for a layer type.

        Args:
            layer_type: Natural language layer type or key

        Returns:
            ServiceConfig if found, None otherwise
        """
        if not layer_type:
            return None

        layer_type_lower = layer_type.lower().strip()
        normalized = self._normalize_key(layer_type_lower)

        logger.info(f"REGISTRY LOOKUP: '{layer_type_lower}' -> '{normalized}'")
        logger.info(f"AVAILABLE SERVICES: {list(self.services.keys())}")

        # Direct match
        if normalized in self.services:
            config = self.services[normalized]
            logger.info(f"FOUND DIRECT MATCH: {config.name}")
            return config

        # Check alias mapping
        if normalized in self._layer_mapping:
            layer_id = self._layer_mapping[normalized]
            for key, lid in self._layer_mapping.items():
                if lid == layer_id and key in self.services:
                    config = self.services[key]
                    logger.info(f"FOUND VIA ALIAS: {config.name}")
                    return config

        # Partial matching - check if query is contained in any key
        for key, config in self.services.items():
            if normalized in key or key in normalized:
                logger.info(f"FOUND VIA PARTIAL MATCH: {config.name}")
                return config

        # Try matching against layer mapping aliases
        for alias, layer_id in self._layer_mapping.items():
            if normalized in alias or alias in normalized:
                for key, lid in self._layer_mapping.items():
                    if lid == layer_id and key in self.services:
                        config = self.services[key]
                        logger.info(f"FOUND VIA ALIAS PARTIAL: {config.name}")
                        return config

        logger.warning(
            f"NO SERVICE FOUND FOR: '{layer_type_lower}'. "
            f"Available: {list(self.services.keys())}"
        )
        return None

    def get_service_by_url(self, url: str) -> Optional[ServiceConfig]:
        """Get service configuration by URL.

        Args:
            url: Service URL

        Returns:
            ServiceConfig if found, None otherwise
        """
        key = self._url_to_key.get(url)
        if key:
            return self.services.get(key)
        return None

    def get_service_keys(self) -> list[str]:
        """Get list of service keys for programmatic matching.

        Returns:
            List of normalized service keys (e.g., ["ambulancias", "hospitales"])
        """
        return list(self.services.keys())

    def get_service_names(self) -> list[str]:
        """Get list of service display names.

        Returns:
            List of service names (e.g., ["Ambulancias", "Hospitales"])
        """
        return [config.name for config in self.services.values()]

    def get_available_services_for_llm(self) -> str:
        """Generate a formatted string of available services for LLM context.

        Returns:
            Markdown-formatted list of available services
        """
        if not self.services:
            return (
                "**No hay servicios disponibles.**\n\n"
                "El usuario debe seleccionar un mapa del portal para comenzar."
            )

        lines = ["**Capas disponibles en el mapa seleccionado:**\n"]

        for key, config in self.services.items():
            lines.append(f"- **{config.name}** (usar: `{key}`)")

        lines.append(
            "\n**IMPORTANTE**: Solo puedes consultar las capas listadas arriba. "
            "Si el usuario pide datos que no están en el mapa, indícale qué capas "
            "SÍ están disponibles."
        )

        return "\n".join(lines)

    def list_services(self) -> list[dict]:
        """Get list of services for API responses."""
        return [
            {
                "key": key,
                "name": config.name,
                "url": config.url,
                "layer_id": config.layer_id,
                "description": config.description,
            }
            for key, config in self.services.items()
        ]

    def is_empty(self) -> bool:
        """Check if the registry has no services."""
        return len(self.services) == 0

    def __len__(self) -> int:
        """Return number of services in registry."""
        return len(self.services)

    def __repr__(self) -> str:
        """String representation of registry."""
        return f"DynamicServiceRegistry({len(self.services)} services)"
