"""ArcGIS REST API client for querying Feature Services."""

import hashlib
import logging
import time
from datetime import timedelta
from typing import Any

import httpx

from app.config import get_settings
from app.shared.constants import (
    HTTP_TIMEOUT_SECONDS,
    HTTP_RETRY_ATTEMPTS,
    DEFAULT_GEOCODER_URL,
    DEFAULT_CRS_WKID,
)
from app.utils.retry import async_retry

logger = logging.getLogger(__name__)


class MetadataCache:
    """L1 (local dict) + L2 (Redis) cache for service metadata.

    L1 is per-process and avoids async overhead for hot lookups.
    L2 is Redis-backed and shared across workers/restarts.
    """

    TTL_SECONDS = 300

    def __init__(self, ttl_seconds: int = 300):
        self._l1: dict[str, tuple[dict[str, Any], float]] = {}
        self._ttl = ttl_seconds

    @staticmethod
    def _redis_key(service_url: str) -> str:
        url_hash = hashlib.md5(service_url.encode()).hexdigest()
        return f"metacache:{url_hash}"

    def get(self, service_url: str) -> dict[str, Any] | None:
        """Synchronous L1 lookup only."""
        if service_url in self._l1:
            data, timestamp = self._l1[service_url]
            if time.time() - timestamp < self._ttl:
                logger.debug(f"Metadata cache L1 HIT for {service_url}")
                return data
            del self._l1[service_url]
        return None

    async def aget(self, service_url: str) -> dict[str, Any] | None:
        """Async L1 + L2 lookup."""
        # L1
        result = self.get(service_url)
        if result is not None:
            return result

        # L2 (Redis)
        try:
            from app.services.state.factory import get_state_backend
            backend = get_state_backend()
            data = await backend.get(self._redis_key(service_url))
            if data:
                self._l1[service_url] = (data, time.time())
                logger.debug(f"Metadata cache L2 HIT for {service_url}")
                return data
        except Exception:
            pass

        return None

    def set(self, service_url: str, metadata: dict[str, Any]) -> None:
        """Synchronous L1 set (also schedules async L2 set)."""
        self._l1[service_url] = (metadata, time.time())
        logger.debug(f"Metadata cache L1 SET for {service_url}")

    async def aset(self, service_url: str, metadata: dict[str, Any]) -> None:
        """Async L1 + L2 set."""
        self.set(service_url, metadata)
        try:
            from app.services.state.factory import get_state_backend
            backend = get_state_backend()
            await backend.set(
                self._redis_key(service_url),
                metadata,
                ttl=timedelta(seconds=self._ttl),
            )
            logger.debug(f"Metadata cache L2 SET for {service_url}")
        except Exception:
            logger.debug(f"Failed to write metadata to Redis for {service_url}")

    def invalidate(self, service_url: str) -> None:
        if service_url in self._l1:
            del self._l1[service_url]

    def clear(self) -> None:
        self._l1.clear()


class ArcGISClient:
    """Client for interacting with ArcGIS REST services."""

    # Shared metadata cache across all client instances
    _metadata_cache = MetadataCache(ttl_seconds=300)

    def __init__(self, portal_url: str | None = None, token: str | None = None):
        """Initialize the ArcGIS client.

        Args:
            portal_url: Base URL of ArcGIS Portal
            token: Access token for authenticated requests
        """
        self.portal_url = portal_url
        self.token = token
        self.client = httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, verify=get_settings().arcgis_verify_ssl)

    @async_retry(
        max_attempts=HTTP_RETRY_ATTEMPTS,
        exceptions=(httpx.HTTPError, httpx.TimeoutException, httpx.ConnectError),
    )
    async def _request_with_retry(
        self,
        url: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Make an HTTP GET request with automatic retry on transient failures.

        Args:
            url: URL to request
            params: Query parameters

        Returns:
            JSON response data

        Raises:
            httpx.HTTPError: If request fails after all retries
            ValueError: If response contains an ArcGIS error
        """
        # OAuth2 access tokens must use standard Authorization header.
        # X-Esri-Authorization is Portal API only.
        # ?token= is for legacy ArcGIS tokens (generateToken), not OAuth2.
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        response = await self.client.get(url, params=params, headers=headers)
        logger.debug(f"HTTP {response.status_code} for {url}")
        response.raise_for_status()
        return response.json()

    async def query_feature_service(
        self,
        service_url: str,
        where: str = "1=1",
        out_fields: str = "*",
        return_geometry: bool = True,
        result_offset: int = 0,
        result_record_count: int = 1000,
        out_sr: int = 4326,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Query a Feature Service layer.

        Args:
            service_url: Full URL to the feature layer (e.g., .../FeatureServer/0)
            where: SQL WHERE clause
            out_fields: Fields to return (comma-separated or "*")
            return_geometry: Whether to return geometry
            result_offset: Pagination offset
            result_record_count: Max records to return
            out_sr: Output spatial reference (default WGS84)
            **kwargs: Additional query parameters

        Returns:
            Query response with features
        """
        query_url = f"{service_url}/query"

        params = {
            "where": where,
            "outFields": out_fields,
            "returnGeometry": str(return_geometry).lower(),
            "returnExtentOnly": "false",
            "returnExtent": "true",  # Get extent for camera positioning
            "resultOffset": result_offset,
            "resultRecordCount": result_record_count,
            "outSR": out_sr,
            "f": "json",
            **kwargs,
        }

        # === DETAILED LOGGING ===
        # Get actual record count (kwargs override if present)
        actual_record_count = kwargs.get("resultRecordCount", result_record_count)

        logger.info("=" * 60)
        logger.info("ARCGIS REST QUERY")
        logger.info(f"URL: {query_url}")
        logger.info(f"WHERE: {where}")
        logger.info(f"FIELDS: {out_fields}")
        logger.info(f"MAX RECORDS: {actual_record_count}")
        if kwargs.get("orderByFields"):
            logger.info(f"ORDER BY: {kwargs.get('orderByFields')}")
        full_url = f"{query_url}?where={where}&outFields={out_fields}&resultRecordCount={actual_record_count}&f=json"
        if kwargs.get("orderByFields"):
            full_url += f"&orderByFields={kwargs.get('orderByFields')}"
        logger.info(f"FULL URL (copy to browser): {full_url}")
        logger.info("=" * 60)

        data = await self._request_with_retry(query_url, params)

        if "error" in data:
            logger.error(f"QUERY ERROR: {data['error']}")
            raise ValueError(f"Query error: {data['error']['message']}")

        features = data.get('features', [])
        extent = data.get('extent')
        logger.info(f"RESPONSE: {len(features)} features returned")

        # Log extent if returned
        if extent:
            logger.info(f"EXTENT: xmin={extent.get('xmin')}, ymin={extent.get('ymin')}, xmax={extent.get('xmax')}, ymax={extent.get('ymax')}")

        # Log first feature as sample
        if features:
            sample = features[0]
            logger.info(f"SAMPLE FEATURE ATTRIBUTES: {list(sample.get('attributes', {}).keys())}")
            logger.info(f"SAMPLE VALUES: {sample.get('attributes', {})}")

        return data

    async def spatial_query(
        self,
        service_url: str,
        geometry: dict[str, Any],
        geometry_type: str = "esriGeometryEnvelope",
        spatial_rel: str = "esriSpatialRelIntersects",
        where: str = "1=1",
        out_fields: str = "*",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Execute a spatial query.

        Args:
            service_url: Feature layer URL
            geometry: Geometry object for spatial filter
            geometry_type: Type of geometry (Point, Polygon, Envelope, etc.)
            spatial_rel: Spatial relationship (Intersects, Contains, Within)
            where: Additional WHERE clause
            out_fields: Fields to return
            **kwargs: Additional parameters (resultRecordCount, orderByFields, etc.)

        Returns:
            Query response with features
        """
        import json

        query_url = f"{service_url}/query"

        params = {
            "where": where,
            "geometry": json.dumps(geometry),
            "geometryType": geometry_type,
            "spatialRel": spatial_rel,
            "outFields": out_fields,
            "returnGeometry": "true",
            "outSR": 4326,
            "f": "json",
            **kwargs,
        }

        # === DETAILED LOGGING ===
        logger.info("=" * 60)
        logger.info("ARCGIS SPATIAL QUERY")
        logger.info(f"URL: {query_url}")
        logger.info(f"WHERE: {where}")
        logger.info(f"GEOMETRY TYPE: {geometry_type}")
        logger.info(f"SPATIAL REL: {spatial_rel}")
        if kwargs.get("resultRecordCount"):
            logger.info(f"MAX RECORDS: {kwargs.get('resultRecordCount')}")
        if kwargs.get("orderByFields"):
            logger.info(f"ORDER BY: {kwargs.get('orderByFields')}")
        logger.info("=" * 60)

        data = await self._request_with_retry(query_url, params)

        if "error" in data:
            logger.error(f"SPATIAL QUERY ERROR: {data['error']}")
            raise ValueError(f"Spatial query error: {data['error']['message']}")

        features = data.get("features", [])
        logger.info(f"SPATIAL QUERY RESPONSE: {len(features)} features returned")

        return data

    async def get_feature_count(
        self,
        service_url: str,
        where: str = "1=1",
    ) -> int:
        """Get total count of features matching a query.

        Args:
            service_url: Feature layer URL
            where: SQL WHERE clause

        Returns:
            Total count of matching features
        """
        query_url = f"{service_url}/query"

        params = {
            "where": where,
            "returnCountOnly": "true",
            "f": "json",
        }

        data = await self._request_with_retry(query_url, params)

        if "error" in data:
            logger.error(f"COUNT QUERY ERROR: {data['error']}")
            raise ValueError(f"Count query error: {data['error']['message']}")

        count = data.get("count", 0)
        logger.info(f"TOTAL COUNT: {count} features")
        return count

    async def get_feature_by_id(
        self, service_url: str, object_id: int
    ) -> dict[str, Any]:
        """Get a single feature by its OBJECTID.

        Args:
            service_url: Feature layer URL
            object_id: The OBJECTID of the feature

        Returns:
            Single feature
        """
        result = await self.query_feature_service(
            service_url,
            where=f"OBJECTID = {object_id}",
            result_record_count=1,
        )

        features = result.get("features", [])
        if not features:
            raise ValueError(f"Feature with OBJECTID {object_id} not found")

        return features[0]

    async def get_service_metadata(self, service_url: str) -> dict[str, Any]:
        """Get metadata about a Feature Service layer.

        Uses L1 (local) + L2 (Redis) caching to avoid repeated requests.

        Args:
            service_url: Feature layer URL

        Returns:
            Service metadata including fields, extent, etc.
        """
        # Check L1 + L2 cache
        cached = await self._metadata_cache.aget(service_url)
        if cached:
            logger.info(f"Using cached metadata for {service_url}")
            return cached

        params = {"f": "json"}

        logger.info("=" * 60)
        logger.info("FETCHING SERVICE METADATA")
        logger.info(f"URL: {service_url}")
        logger.info("=" * 60)

        data = await self._request_with_retry(service_url, params)

        if "error" in data:
            logger.error(f"METADATA ERROR: {data['error']}")
            raise ValueError(f"Metadata error: {data['error']['message']}")

        # Extract and log native CRS of the service
        spatial_ref = data.get("spatialReference", {})
        native_wkid = spatial_ref.get("wkid") or spatial_ref.get("latestWkid")
        if native_wkid:
            logger.info(f"Service native CRS: EPSG:{native_wkid}")
            if native_wkid != DEFAULT_CRS_WKID:
                logger.info(f"ArcGIS will transform to EPSG:{DEFAULT_CRS_WKID} via outSR parameter")
        data["_native_crs"] = native_wkid

        # Log metadata details
        fields = data.get("fields", [])
        logger.info(f"SERVICE NAME: {data.get('name', 'Unknown')}")
        logger.info(f"GEOMETRY TYPE: {data.get('geometryType', 'Unknown')}")
        logger.info(f"MAX RECORD COUNT: {data.get('maxRecordCount', 'Not specified')}")
        logger.info(f"OBJECTID FIELD: {data.get('objectIdField', 'Not specified')}")
        logger.info(f"DISPLAY FIELD: {data.get('displayField', 'Not specified')}")
        logger.info(f"TOTAL FIELDS: {len(fields)}")
        logger.info("FIELDS:")
        for field in fields:
            field_name = field.get("name", "")
            field_type = field.get("type", "").replace("esriFieldType", "")
            field_alias = field.get("alias", field_name)
            logger.info(f"  - {field_name} ({field_type}) -> '{field_alias}'")

        # Cache the metadata (L1 + L2)
        await self._metadata_cache.aset(service_url, data)

        return data

    def extract_field_info(self, metadata: dict[str, Any]) -> list[dict[str, str]]:
        """Extract simplified field info from metadata.

        Args:
            metadata: Raw service metadata

        Returns:
            List of field info dicts with name, type, alias
        """
        fields = []
        for field in metadata.get("fields", []):
            field_type = field.get("type", "").replace("esriFieldType", "").lower()
            fields.append({
                "name": field.get("name", ""),
                "type": field_type,
                "alias": field.get("alias", field.get("name", "")),
            })
        return fields

    def format_fields_for_llm(self, metadata: dict[str, Any]) -> str:
        """Format field info as a string for LLM prompts.

        Args:
            metadata: Raw service metadata

        Returns:
            Formatted string describing available fields
        """
        fields = metadata.get("fields", [])
        if not fields:
            return "No field information available."

        lines = ["Available fields:"]
        for field in fields:
            name = field.get("name", "")
            field_type = field.get("type", "").replace("esriFieldType", "")
            alias = field.get("alias", name)

            # Skip system fields
            if name.upper() in ("OBJECTID", "SHAPE", "SHAPE_LENGTH", "SHAPE_AREA", "GLOBALID"):
                continue

            lines.append(f"  - {name} ({field_type}): {alias}")

        return "\n".join(lines)

    async def aggregate_statistics(
        self,
        service_url: str,
        where: str = "1=1",
        out_statistics: list[dict[str, str]] | None = None,
        group_by_fields: str | None = None,
    ) -> dict[str, Any]:
        """Calculate aggregate statistics on a layer.

        Args:
            service_url: Feature layer URL
            where: WHERE clause to filter records
            out_statistics: List of statistic definitions
                [{"statisticType": "COUNT", "onStatisticField": "OBJECTID", "outStatisticFieldName": "count"}]
            group_by_fields: Optional field(s) to group by

        Returns:
            Statistics results
        """
        import json

        query_url = f"{service_url}/query"

        # Default to count if no statistics specified
        if out_statistics is None:
            out_statistics = [
                {
                    "statisticType": "COUNT",
                    "onStatisticField": "OBJECTID",
                    "outStatisticFieldName": "total_count",
                }
            ]

        params = {
            "where": where,
            "outStatistics": json.dumps(out_statistics),
            "returnGeometry": "false",
            "f": "json",
        }

        if group_by_fields:
            params["groupByFieldsForStatistics"] = group_by_fields

        # === DETAILED LOGGING ===
        logger.info("=" * 60)
        logger.info("ARCGIS STATISTICS QUERY")
        logger.info(f"URL: {query_url}")
        logger.info(f"WHERE: {where}")
        logger.info(f"STATISTICS: {out_statistics}")
        if group_by_fields:
            logger.info(f"GROUP BY: {group_by_fields}")
        logger.info("=" * 60)

        data = await self._request_with_retry(query_url, params)

        if "error" in data:
            logger.error(f"STATISTICS ERROR: {data['error']}")
            raise ValueError(f"Statistics error: {data['error']['message']}")

        features = data.get("features", [])
        logger.info(f"STATISTICS RESPONSE: {len(features)} result(s)")
        if features:
            logger.info(f"SAMPLE RESULT: {features[0].get('attributes', {})}")

        return data

    async def get_distinct_values(
        self,
        service_url: str,
        field: str,
        where: str = "1=1",
        max_values: int = 20,
    ) -> list[Any]:
        """Get distinct values for a field.

        Uses returnDistinctValues parameter to get unique values.
        Useful for understanding categorical fields.

        Args:
            service_url: Feature layer URL
            field: Field name to get distinct values for
            where: WHERE clause to filter records
            max_values: Maximum number of distinct values to return

        Returns:
            List of distinct values
        """
        query_url = f"{service_url}/query"

        params = {
            "where": where,
            "outFields": field,
            "returnDistinctValues": "true",
            "returnGeometry": "false",
            "resultRecordCount": max_values,
            "f": "json",
        }

        try:
            data = await self._request_with_retry(query_url, params)

            if "error" in data:
                logger.warning(f"Error getting distinct values for {field}: {data['error']}")
                return []

            features = data.get("features", [])
            values = []
            for f in features:
                val = f.get("attributes", {}).get(field)
                if val is not None:
                    values.append(val)

            logger.info(f"DISTINCT VALUES for '{field}': {values[:10]}{'...' if len(values) > 10 else ''}")
            return values

        except Exception as e:
            logger.warning(f"Failed to get distinct values for {field}: {e}")
            return []

    async def geocode(
        self, address: str, geocode_url: str | None = None
    ) -> dict[str, Any]:
        """Geocode an address to coordinates.

        Args:
            address: Address string to geocode
            geocode_url: Optional custom geocoder URL

        Returns:
            Geocode results with candidates
        """
        # Use Esri World Geocoder as default
        url = geocode_url or DEFAULT_GEOCODER_URL

        params = {
            "SingleLine": address,
            "outFields": "*",
            "maxLocations": 5,
            "f": "json",
        }

        return await self._request_with_retry(url, params)

    async def close(self):
        """Close the HTTP client."""
        await self.client.aclose()
