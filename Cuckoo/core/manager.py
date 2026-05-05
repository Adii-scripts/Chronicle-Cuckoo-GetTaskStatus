"""
Contains all business logic for the Cuckoo SOAR integration.
Takes raw API responses from CuckooApiClient and transforms them into clean,
meaningful data structures for the SOAR action layer.
This module has no knowledge of HTTP internals or SOAR framework specifics.
"""

from .auth import SessionAuthenticationParameters
from .api.api_client import CuckooApiClient
from typing import Optional
from datetime import datetime


# The four statuses Cuckoo can return for a submitted task.
VALID_STATUSES = {"pending", "running", "completed", "reported"}

# Statuses that cause the playbook to stop looping and branch to the next step.
TERMINAL_STATUSES = {"reported", "failed"}

# Statuses that mean analysis is still in progress — the playbook should wait and check again.
WAITING_STATUSES = {"pending", "running", "completed"}


class CuckooManager:
    """
    Orchestrates calls to CuckooApiClient and applies business logic to the results.
    This is the only class the SOAR action layer should interact with directly.
    """

    def __init__(self, auth_params: SessionAuthenticationParameters) -> None:
        """
        Initialise the manager with a fully configured API client.

        Args:
            auth_params: Credentials and connection settings extracted from the
                         SOAR integration configuration by get_auth_params().
        """
        self._client = CuckooApiClient(
            api_root=auth_params.api_root,
            api_token=auth_params.api_token,
            verify_ssl=auth_params.verify_ssl,
        )

    def _calculate_duration(
        self,
        started_on: Optional[str],
        completed_on: Optional[str],
    ) -> Optional[int]:
        """
        Calculate the elapsed analysis time in whole minutes.

        Args:
            started_on:    ISO-like datetime string when Cuckoo started the task,
                           formatted as "%Y-%m-%d %H:%M:%S".
            completed_on:  ISO-like datetime string when Cuckoo finished the task,
                           formatted as "%Y-%m-%d %H:%M:%S".

        Returns:
            Elapsed time in whole minutes as an int, or None if either timestamp
            is missing or cannot be parsed.
        """
        if started_on is None or completed_on is None:
            return None

        try:
            # Cuckoo returns timestamps in the format "YYYY-MM-DD HH:MM:SS" (no timezone).
            fmt = "%Y-%m-%d %H:%M:%S"
            start_dt = datetime.strptime(started_on, fmt)
            end_dt = datetime.strptime(completed_on, fmt)
            delta = end_dt - start_dt
            return int(delta.total_seconds() // 60)
        except Exception:
            return None

    def _build_human_readable_message(
        self,
        status: str,
        task_id: str,
        target: str,
        machine: str,
        duration_minutes: Optional[int],
        errors: list,
    ) -> str:
        """
        Build the human-readable status message displayed in the SOAR case timeline.

        Each status maps to a distinct message so analysts can understand the
        current state of the Cuckoo task at a glance without leaving the SOAR UI.

        Args:
            status:           Current Cuckoo task status string.
            task_id:          Cuckoo task identifier.
            target:           File or URL that was submitted for analysis.
            machine:          Name of the analysis VM that processed the task.
            duration_minutes: Elapsed analysis time in minutes, or None if unavailable.
            errors:           List of error strings returned by Cuckoo.

        Returns:
            A single human-readable string suitable for the SOAR timeline.
        """
        if status == "reported":
            if duration_minutes is not None:
                return (
                    f"✅ Task {task_id} is ready — analysis of {target} completed in "
                    f"{duration_minutes} minutes on {machine}. Proceed to Get Report."
                )
            return (
                f"✅ Task {task_id} is ready — analysis of {target} completed on "
                f"{machine}. Proceed to Get Report."
            )

        if status == "failed":
            error_summary = ", ".join(errors) if errors else "no details available"
            return (
                f"❌ Task {task_id} failed — Errors: {error_summary}. "
                "Manual investigation required."
            )

        if status == "pending":
            return (
                f"⏳ Task {task_id} is pending — waiting to be picked up by an analysis machine."
            )

        if status == "running":
            return (
                f"🔄 Task {task_id} is currently running on {machine}. Analysis in progress."
            )

        if status == "completed":
            return (
                f"🔄 Task {task_id} analysis is complete — generating report. Almost ready."
            )

        return f"⚠️ Task {task_id} returned unknown status: {status}."

    def get_task_status(self, task_id: str) -> dict:
        """
        Retrieve and normalise the current status of a Cuckoo task.

        Calls the API client, extracts relevant fields from the raw response,
        applies error-override logic, calculates duration, and builds a
        human-readable message — returning everything as a flat dict.

        Args:
            task_id: The numeric Cuckoo task identifier as a string.

        Returns:
            Dict with the following keys:
                task_id          — echoed back for traceability
                status           — normalised status string (may be "failed" even if
                                   Cuckoo returned a different value when errors exist)
                category         — "file" or "url"
                target           — submitted file name or URL
                machine          — name of the analysis VM
                added_on         — timestamp when the task was queued
                started_on       — timestamp when analysis began
                completed_on     — timestamp when analysis finished
                duration_minutes — elapsed time in minutes, or None
                errors           — list of error strings from Cuckoo
                human_readable   — message for the SOAR case timeline

        Raises:
            Exception: If the API response does not contain the expected "task" key.

        Error-override logic:
            If Cuckoo returns a non-empty errors list, status is forced to "failed"
            regardless of the status field value. This is necessary because Cuckoo
            sometimes returns status "completed" alongside errors when a task partially
            succeeded before crashing.
        """
        raw_response = self._client.get_task_status(task_id)

        task = raw_response.get("task")
        if task is None:
            raise Exception(
                "Unexpected response format from Cuckoo — 'task' key missing"
            )

        status: str = task.get("status", "unknown")
        category: str = task.get("category", "unknown")
        target: str = task.get("target", "unknown")
        errors: list = task.get("errors", [])

        machine_dict = task.get("machine") or {}
        machine: str = machine_dict.get("name", "unknown")

        added_on: Optional[str] = task.get("added_on", None)
        started_on: Optional[str] = task.get("started_on", None)
        completed_on: Optional[str] = task.get("completed_on", None)

        # A non-empty errors list means the task failed even if Cuckoo reported a
        # different status (e.g. "completed"). Override status to "failed" so the
        # playbook branches correctly without relying on Cuckoo's inconsistent behaviour.
        if errors:
            status = "failed"

        duration_minutes: Optional[int] = self._calculate_duration(started_on, completed_on)

        human_readable: str = self._build_human_readable_message(
            status=status,
            task_id=task_id,
            target=target,
            machine=machine,
            duration_minutes=duration_minutes,
            errors=errors,
        )

        return {
            "task_id": task_id,
            "status": status,
            "category": category,
            "target": target,
            "machine": machine,
            "added_on": added_on,
            "started_on": started_on,
            "completed_on": completed_on,
            "duration_minutes": duration_minutes,
            "errors": errors,
            "human_readable": human_readable,
        }
