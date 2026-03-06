"""Geoprocessing Job Engine for ArcGIS Spatial Analysis Services.

Provides a generic, reusable engine for submitting, polling, and retrieving
results from ArcGIS Geoprocessing (GP) tasks such as CreateBuffers,
OverlayLayers, FindNearest, etc.

Supports:
- Discovery of the portal's analysis URL (helperServices.analysis.url)
- Job submission (submitJob)
- Async polling with streaming progress events
- Result retrieval (inline FeatureSet or outputName Feature Service URL)
- Chaining: run multiple jobs in sequence, passing outputs as inputs
- Cleanup of temporary Feature Services created by outputName

Usage:
    engine = GPJobEngine()
    analysis_url = await engine.discover_analysis_url(portal_url, token)
    job_id = await engine.submit_job("CreateBuffers", params, token)
    result = await engine.poll_until_done("CreateBuffers", job_id, token)
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Callable

import httpx

from app.config import get_settings
from app.shared.constants import (
    GP_POLL_INTERVAL_SECONDS,
    GP_JOB_TIMEOUT_SECONDS,
    GP_TEMP_SERVICE_PREFIX,
    HTTP_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)

# GP job terminal states
_TERMINAL_STATES = frozenset({
    "esriJobSucceeded",
    "esriJobFailed",
    "esriJobCancelled",
    "esriJobTimedOut",
    "esriJobDeleted",
})

_SUCCESS_STATE = "esriJobSucceeded"


class GPJobError(Exception):
    """Raised when a GP job fails or times out."""

    def __init__(self, message: str, job_id: str | None = None, status: str | None = None):
        super().__init__(message)
        self.job_id = job_id
        self.status = status


class GPJobEngine:
    """Generic engine for ArcGIS GP job lifecycle management.

    Handles discovery, submission, polling, result retrieval, chaining,
    and cleanup for any Spatial Analysis Service task.
    """

    def __init__(self):
        self._client = httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, verify=get_settings().arcgis_verify_ssl)
        self._analysis_url_cache: dict[str, tuple[str, float]] = {}
        self._CACHE_TTL = 3600  # 1 hour

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    async def discover_analysis_url(self, portal_url: str, token: str) -> str:
        """Discover the Spatial Analysis Service URL from the portal.

        GET {portal}/sharing/rest/portals/self?f=json
        -> helperServices.analysis.url

        Cached for 1 hour since it rarely changes.
        """
        now = time.monotonic()
        cached = self._analysis_url_cache.get(portal_url)
        if cached:
            url, ts = cached
            if now - ts < self._CACHE_TTL:
                return url

        # Try env override first
        from app.config import get_settings
        settings = get_settings()
        env_url = getattr(settings, "arcgis_analysis_url", None)
        if env_url:
            self._analysis_url_cache[portal_url] = (env_url, now)
            return env_url

        # Discover from portal
        self_url = f"{portal_url.rstrip('/')}/sharing/rest/portals/self"
        params = {"f": "json", "token": token}

        try:
            response = await self._client.get(self_url, params=params)
            response.raise_for_status()
            data = response.json()

            if "error" in data:
                raise GPJobError(
                    f"Portal self error: {data['error'].get('message', data['error'])}",
                )

            helper_services = data.get("helperServices", {})
            analysis = helper_services.get("analysis", {})
            analysis_url = analysis.get("url", "")

            if not analysis_url:
                raise GPJobError("No analysis service URL found in portal helperServices")

            self._analysis_url_cache[portal_url] = (analysis_url, now)
            logger.info(f"[GPEngine] Discovered analysis URL: {analysis_url}")
            return analysis_url

        except httpx.HTTPError as e:
            raise GPJobError(f"Failed to discover analysis URL: {e}") from e

    # ------------------------------------------------------------------
    # Submit
    # ------------------------------------------------------------------

    async def submit_job(
        self,
        analysis_url: str,
        task_name: str,
        params: dict[str, Any],
        token: str,
    ) -> str:
        """Submit a GP job and return the jobId.

        POST {analysis_url}/{task_name}/submitJob
        """
        submit_url = f"{analysis_url.rstrip('/')}/{task_name}/submitJob"

        form_data: dict[str, str] = {"f": "json", "token": token}

        for key, value in params.items():
            if isinstance(value, (dict, list)):
                form_data[key] = json.dumps(value)
            elif value is not None:
                form_data[key] = str(value)

        logger.info(f"[GPEngine] Submitting job: {task_name}")
        logger.debug(f"[GPEngine] URL: {submit_url}")
        logger.debug(f"[GPEngine] Params: {list(params.keys())}")

        try:
            response = await self._client.post(submit_url, data=form_data)
            response.raise_for_status()
            data = response.json()

            if "error" in data:
                error_msg = data["error"].get("message", str(data["error"]))
                details = data["error"].get("details", [])
                if details:
                    error_msg += f" | Details: {'; '.join(str(d) for d in details)}"
                raise GPJobError(f"Submit failed: {error_msg}")

            job_id = data.get("jobId")
            if not job_id:
                raise GPJobError(f"No jobId in response: {data}")

            logger.info(f"[GPEngine] Job submitted: {job_id}")
            return job_id

        except httpx.HTTPError as e:
            raise GPJobError(f"HTTP error submitting job: {e}") from e

    # ------------------------------------------------------------------
    # Poll
    # ------------------------------------------------------------------

    async def poll_until_done(
        self,
        analysis_url: str,
        task_name: str,
        job_id: str,
        token: str,
        stream_writer: Callable | None = None,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Poll a GP job until completion, emitting progress events.

        Returns the final job status response.
        """
        if timeout_seconds is None:
            timeout_seconds = GP_JOB_TIMEOUT_SECONDS

        status_url = f"{analysis_url.rstrip('/')}/{task_name}/jobs/{job_id}"
        params = {"f": "json", "token": token}

        start_time = time.monotonic()
        last_pct = -1

        while True:
            elapsed = time.monotonic() - start_time
            if elapsed > timeout_seconds:
                raise GPJobError(
                    f"Job timed out after {timeout_seconds}s",
                    job_id=job_id,
                    status="esriJobTimedOut",
                )

            try:
                response = await self._client.get(status_url, params=params)
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPError as e:
                logger.warning(f"[GPEngine] Poll error (retrying): {e}")
                await asyncio.sleep(GP_POLL_INTERVAL_SECONDS)
                continue

            status = data.get("jobStatus", "")
            messages = data.get("messages", [])

            # Extract progress percentage if available
            pct = None
            for msg in reversed(messages):
                desc = msg.get("description", "")
                if "%" in desc:
                    try:
                        pct = int(desc.split("%")[0].split()[-1])
                    except (ValueError, IndexError):
                        pass
                    break

            # Emit progress event
            if stream_writer and (pct != last_pct or status in _TERMINAL_STATES):
                progress_event = {
                    "type": "processing",
                    "step": f"Análisis espacial en progreso... {f'{pct}%' if pct is not None else ''}",
                    "node": "spatial_analyst",
                    "job_id": job_id,
                }
                if pct is not None:
                    progress_event["progress"] = pct
                stream_writer(progress_event)
                last_pct = pct if pct is not None else last_pct

            if status in _TERMINAL_STATES:
                if status == _SUCCESS_STATE:
                    logger.info(f"[GPEngine] Job {job_id} succeeded")
                    return data
                else:
                    # Log ALL messages for debugging, not just error type
                    all_msgs = [
                        f"  [{m.get('type', '?')}] {m.get('description', '')}"
                        for m in messages
                    ]
                    logger.error(
                        f"[GPEngine] Job {job_id} FAILED (status={status}). "
                        f"Messages ({len(messages)}):\n" + "\n".join(all_msgs)
                    )
                    error_msgs = [
                        m.get("description", "")
                        for m in messages
                        if m.get("type") == "esriJobMessageTypeError"
                    ]
                    error_text = "; ".join(error_msgs) if error_msgs else f"Job ended with status: {status}"
                    raise GPJobError(error_text, job_id=job_id, status=status)

            await asyncio.sleep(GP_POLL_INTERVAL_SECONDS)

    # ------------------------------------------------------------------
    # Get Result
    # ------------------------------------------------------------------

    async def get_result(
        self,
        analysis_url: str,
        task_name: str,
        job_id: str,
        result_param: str,
        token: str,
    ) -> dict[str, Any]:
        """Retrieve the result of a completed GP job.

        GET {analysis_url}/{task_name}/jobs/{jobId}/results/{resultParam}?f=json

        Returns either:
        - A FeatureSet (inline features) if no outputName was used
        - A reference to a Feature Service URL if outputName was used
        """
        result_url = (
            f"{analysis_url.rstrip('/')}/{task_name}/jobs/{job_id}"
            f"/results/{result_param}"
        )
        params = {"f": "json", "token": token}

        try:
            response = await self._client.get(result_url, params=params)
            response.raise_for_status()
            data = response.json()

            if "error" in data:
                raise GPJobError(f"Result retrieval failed: {data['error']}")

            result_value = data.get("value", data)

            # Extract Feature Service URL if present (outputName case)
            if isinstance(result_value, dict) and result_value.get("url"):
                logger.info(f"[GPEngine] Result is Feature Service: {result_value['url']}")
            elif isinstance(result_value, dict) and result_value.get("featureSet"):
                feature_count = len(result_value["featureSet"].get("features", []))
                logger.info(f"[GPEngine] Result is inline FeatureSet: {feature_count} features")

            return result_value

        except httpx.HTTPError as e:
            raise GPJobError(f"HTTP error getting result: {e}") from e

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    async def cleanup_temp_services(
        self,
        portal_url: str,
        service_items: list[dict[str, str]],
        token: str,
    ) -> int:
        """Delete temporary Portal items created by outputName.

        Args:
            portal_url: Portal base URL
            service_items: List of {"item_id": "...", "owner": "..."} dicts
            token: Auth token

        Returns:
            Number of items successfully deleted
        """
        deleted = 0
        for item in service_items:
            item_id = item.get("item_id", "")
            owner = item.get("owner", "")
            if not item_id or not owner:
                continue

            delete_url = (
                f"{portal_url.rstrip('/')}/sharing/rest/content"
                f"/users/{owner}/items/{item_id}/delete"
            )

            try:
                response = await self._client.post(
                    delete_url,
                    data={"f": "json", "token": token},
                )
                data = response.json()
                if data.get("success"):
                    deleted += 1
                    logger.info(f"[GPEngine] Deleted temp item: {item_id}")
                else:
                    logger.warning(f"[GPEngine] Failed to delete item {item_id}: {data}")
            except Exception as e:
                logger.warning(f"[GPEngine] Error deleting item {item_id}: {e}")

        if deleted:
            logger.info(f"[GPEngine] Cleaned up {deleted}/{len(service_items)} temp services")
        return deleted

    # ------------------------------------------------------------------
    # Chaining
    # ------------------------------------------------------------------

    async def run_chain(
        self,
        analysis_url: str,
        steps: list[dict[str, Any]],
        token: str,
        stream_writer: Callable | None = None,
    ) -> dict[str, Any]:
        """Execute a chain of GP jobs, passing each result to the next step.

        Each step: {
            "task": "CreateBuffers",
            "params": {...},
            "result_param": "bufferLayer"
        }

        Use "$PREVIOUS_RESULT" in params to reference the previous step's
        output Feature Service URL.

        Returns:
            {
                "result": <final result>,
                "result_url": <URL if outputName was used>,
                "temp_services": [<items to clean up>],
                "steps_completed": <count>
            }
        """
        temp_services: list[dict[str, str]] = []
        previous_result_url: str | None = None
        final_result: dict[str, Any] = {}
        steps_completed = 0

        for i, step in enumerate(steps):
            task_name = step["task"]
            params = dict(step.get("params", {}))
            result_param = step.get("result_param", "outputLayer")

            # Replace $PREVIOUS_RESULT placeholder (string or dict form)
            for key, value in params.items():
                if value == "$PREVIOUS_RESULT" and previous_result_url:
                    params[key] = {"url": previous_result_url}
                elif isinstance(value, dict) and value.get("url") == "$PREVIOUS_RESULT" and previous_result_url:
                    params[key] = {**value, "url": previous_result_url}

            # Auto-generate outputName for ALL steps to create Feature Services
            # with URLs that the Visualizer/frontend can load.
            # - Intermediate steps: URL used as input to next step
            # - Final step: URL sent to Visualizer for map display
            # Without outputName, results are inline FeatureSets without a URL.
            is_intermediate = i < len(steps) - 1
            if "outputName" not in params:
                temp_name = f"{GP_TEMP_SERVICE_PREFIX}{uuid.uuid4().hex[:8]}"
                params["outputName"] = {"serviceProperties": {"name": temp_name}}

            if stream_writer:
                stream_writer({
                    "type": "processing",
                    "step": f"Paso {i + 1}/{len(steps)}: Ejecutando {task_name}...",
                    "node": "spatial_analyst",
                })

            try:
                # Submit
                job_id = await self.submit_job(analysis_url, task_name, params, token)

                # Poll
                await self.poll_until_done(
                    analysis_url, task_name, job_id, token,
                    stream_writer=stream_writer,
                )

                # Get result
                result = await self.get_result(
                    analysis_url, task_name, job_id, result_param, token,
                )
            except GPJobError as e:
                # If prior steps succeeded, return partial results instead of
                # crashing the entire chain.  The caller can use the last
                # successful URL and decide how to present the partial output.
                logger.error(
                    f"[GPEngine] Step {i + 1}/{len(steps)} ({task_name}) "
                    f"failed: {e}"
                )
                return {
                    "result": final_result,
                    "result_url": previous_result_url,
                    "temp_services": temp_services,
                    "steps_completed": steps_completed,
                    "partial": steps_completed > 0,
                    "failed_step": task_name,
                    "failed_step_error": str(e),
                }

            # Extract URL for chaining and visualization
            if isinstance(result, dict) and result.get("url"):
                previous_result_url = result["url"]
                # Track ALL temp services for cleanup (intermediate + final)
                if result.get("itemId"):
                    temp_services.append({
                        "item_id": result["itemId"],
                        "owner": result.get("owner", ""),
                        "is_final": not is_intermediate,
                    })

            final_result = result
            steps_completed += 1

        return {
            "result": final_result,
            "result_url": previous_result_url,
            "temp_services": temp_services,
            "steps_completed": steps_completed,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def build_input_layer(
        self,
        service_url: str,
        where: str = "1=1",
    ) -> dict[str, Any]:
        """Build an inputLayer reference for a GP task.

        Args:
            service_url: URL to a Feature Service layer
            where: Optional WHERE filter

        Returns:
            Dict suitable for inputLayer / analysisLayer GP params
        """
        layer_ref: dict[str, Any] = {"url": service_url}
        if where and where != "1=1":
            layer_ref["filter"] = where
        return layer_ref

    async def close(self):
        """Close the underlying HTTP client."""
        await self._client.aclose()


# Module-level singleton
_gp_engine: GPJobEngine | None = None
_gp_engine_lock = __import__("threading").Lock()


def get_gp_engine() -> GPJobEngine:
    """Get the global GPJobEngine singleton."""
    global _gp_engine
    if _gp_engine is None:
        with _gp_engine_lock:
            if _gp_engine is None:
                _gp_engine = GPJobEngine()
    return _gp_engine
