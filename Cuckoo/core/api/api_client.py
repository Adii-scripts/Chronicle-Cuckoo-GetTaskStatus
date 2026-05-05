"""
Handles all HTTP communication with the Cuckoo REST API.
This module is responsible only for making HTTP calls and surfacing HTTP-level
errors as clean exceptions. It contains no business logic.

TIMEOUT and MOCK_TASK_ID are imported from constants.py rather than defined
here to avoid duplication and ensure a single source of truth for shared values.
"""

# Standard library
import warnings

# Third-party
import requests
from requests.exceptions import HTTPError, ConnectionError, Timeout
from typing import Optional

# Local — TIMEOUT and MOCK_TASK_ID are centralised in constants.py to avoid duplication
from ..constants import TIMEOUT, MOCK_TASK_ID


# ============================================================
# WARNING: MOCK MODE IS ENABLED.
# THIS MUST BE SET TO FALSE BEFORE DEPLOYING TO PRODUCTION.
# MOCK MODE RETURNS FAKE DATA AND DOES NOT CONTACT THE CUCKOO INSTANCE.
# ============================================================
# Mock mode exists for local development and unit testing when no real Cuckoo
# instance is available. When True, every API method returns hardcoded fixture
# data instead of making real HTTP requests.
MOCK_MODE = True


class CuckooApiClient:
    """Low-level HTTP client for the Cuckoo REST API."""

    def __init__(self, api_root: str, api_token: str, verify_ssl: bool) -> None:
        """
        Initialise the HTTP session used for all Cuckoo API calls.

        Args:
            api_root:   Base URL of the Cuckoo instance (no trailing slash).
            api_token:  Bearer token. Pass an empty string for unauthenticated instances.
            verify_ssl: Whether to verify TLS certificates on outbound requests.
        """
        self.api_root = api_root
        self.verify_ssl = verify_ssl

        self._session = requests.Session()
        self._session.verify = verify_ssl
        self._session.headers.update({
            "Accept": "application/json",
            "Content-Type": "application/json",
        })

        # The Authorization header is only added when a token is provided because
        # some Cuckoo instances run without authentication and reject unknown headers.
        if api_token:
            self._session.headers["Authorization"] = f"Bearer {api_token}"
            # NEVER log api_token anywhere in this class — it is a secret credential.

    def __del__(self) -> None:
        """
        Close the underlying requests Session when this client is garbage collected.

        Explicitly closing the session releases the connection pool and any open
        sockets, preventing connection leaks in long-running processes such as a
        SOAR platform that may instantiate many clients over its lifetime.
        """
        try:
            self._session.close()
        except Exception:
            # Exceptions inside __del__ are suppressed because Python ignores them
            # anyway and raising here could mask the original error that triggered
            # garbage collection in the first place.
            pass

    def _get_mock_response(self) -> dict:
        """
        Return a hardcoded dict that mirrors the structure of a real Cuckoo
        GET /tasks/view/{id} response.

        WARNING: This method returns fake data for local testing only.
        It must never be called in a production deployment (set MOCK_MODE = False).
        """
        return {
            "task": {
                "id": int(MOCK_TASK_ID),
                "status": "reported",
                "category": "file",
                "target": "malware_sample.exe",
                "errors": [],
                "machine": {
                    "name": "win7x64",
                    "label": "win7x64",
                },
                "added_on": "2024-01-16 12:00:00",
                "started_on": "2024-01-16 12:03:16",
                "completed_on": "2024-01-16 12:28:55",
                "enforce_timeout": False,
                "timeout": 200,
                "memory": False,
                "priority": 1,
            }
        }

    def _handle_response(self, response: requests.Response) -> dict:
        """
        Validate an HTTP response and return its JSON body as a dict.

        Errors are caught and re-raised as clean Exception instances rather than
        raw HTTPError objects. This prevents internal HTTP details (headers, raw
        response bodies) from leaking into SOAR case timelines or logs.

        Args:
            response: The requests.Response object returned by a session call.

        Returns:
            Parsed JSON body as a dict, or an empty dict if the response has no content.

        Raises:
            Exception: On any non-2xx HTTP status, a 404 task-not-found condition,
                       or a response body that cannot be parsed as JSON.
        """
        try:
            response.raise_for_status()
        except HTTPError:
            if response.status_code == 404:
                raise Exception("Task not found — the provided task_id does not exist in Cuckoo")

            # Attempt to extract a structured error message from the JSON body.
            # Fall back to raw text if the body is not valid JSON or lacks the expected keys.
            try:
                error_body = response.json()
                detail = error_body.get("error", {}).get("message", response.text)
            except Exception:
                detail = response.text

            # Raise a clean exception — never re-raise the raw HTTPError as it may
            # contain sensitive request/response internals.
            raise Exception(f"Cuckoo API error [{response.status_code}]: {detail}")

        if not response.content:
            return {}

        # Guard against Cuckoo returning a 2xx response with a non-JSON body
        # (e.g. an HTML error page from a misconfigured reverse proxy).
        try:
            return response.json()
        except (ValueError, Exception):
            # Truncate to 200 characters to avoid flooding logs with large HTML pages.
            preview = response.text[:200]
            raise Exception(
                f"Cuckoo returned a non-JSON response — content type may be incorrect: {preview}"
            )

    def get_task_status(self, task_id: str) -> dict:
        """
        Retrieve full task details from Cuckoo for the given task ID.

        Hits GET /tasks/view/{task_id} and returns the complete response body
        as a dict. When MOCK_MODE is True, returns fixture data without making
        any real HTTP request.

        For real HTTP calls, a single retry is attempted on transient network
        failures (ConnectionError, Timeout). HTTP-level errors such as 404 or
        500 are valid Cuckoo responses and are not retried — retrying them would
        not change the outcome and would only add unnecessary latency.

        Args:
            task_id: The numeric Cuckoo task identifier as a string.

        Returns:
            Dict containing the full Cuckoo task object under the "task" key.

        Raises:
            Exception: If both retry attempts fail due to ConnectionError or Timeout.
        """
        if MOCK_MODE:
            # Mock mode is active — no real HTTP request will be made.
            warnings.warn(
                "CuckooApiClient.get_task_status: MOCK_MODE is True. "
                "Returning fake data. Set MOCK_MODE = False before deploying.",
                stacklevel=2,
            )
            return self._get_mock_response()

        # Endpoint reference: GET /tasks/view/{id} — Cuckoo REST API docs, Tasks section.
        url = f"{self.api_root}/tasks/view/{task_id}"

        # Retry loop: attempt the request up to 2 times on transient network errors.
        # Only ConnectionError and Timeout are retried because they indicate the
        # network or Cuckoo process is temporarily unavailable. HTTP errors (4xx/5xx)
        # are deterministic responses from Cuckoo and retrying them would not help.
        max_attempts = 2
        last_error = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = self._session.get(url, timeout=TIMEOUT)
                return self._handle_response(response)
            except (ConnectionError, Timeout) as e:
                last_error = e
                if attempt < max_attempts:
                    # Log the transient failure and try once more before giving up.
                    warnings.warn(
                        f"Attempt {attempt} failed: {e}. Retrying...",
                        stacklevel=2,
                    )

        # Both attempts exhausted — surface a clean error rather than the raw exception.
        raise Exception(f"Cuckoo API unreachable after {max_attempts} attempts: {last_error}")
