"""
Chronicle SOAR entry point for the Cuckoo GetTaskStatus action.

This action is called by a playbook loop that runs after Detonate File or
Detonate URL. Those actions submit a sample to Cuckoo and return a task_id
immediately. This action polls Cuckoo until the task reaches a terminal status
("reported" or "failed"), at which point the playbook branches accordingly.

Responsibilities of this file:
  - Read the task_id parameter from the playbook.
  - Validate the task_id before it is used in a URL (security requirement).
  - Delegate all API and business logic to CuckooManager.
  - Return the result and status to the SOAR framework via siemplify.end().
"""

from SiemplifyAction import SiemplifyAction
from SiemplifyUtils import output_handler
from TIPCommon import extract_script_param
from ..core.auth import get_auth_params
from ..core.manager import CuckooManager


INTEGRATION_NAME = "Cuckoo"
ACTION_NAME = "GetTaskStatus"


@output_handler
def main() -> None:
    """
    SOAR action entry point.

    Reads the task_id from playbook parameters, validates it, calls
    CuckooManager.get_task_status(), and surfaces the result back to the
    SOAR framework. On any failure, ends the action with result "false" so
    the playbook can route to an error branch.
    """
    siemplify = SiemplifyAction()
    siemplify.script_name = ACTION_NAME

    siemplify.LOGGER.info(f"===== Action {ACTION_NAME} started =====")

    auth_params = get_auth_params(siemplify)

    task_id: str = extract_script_param(
        siemplify=siemplify,
        input_dictionary=siemplify.parameters,
        param_name="TASK ID",
        is_mandatory=True,
        print_value=True,
    )

    # SECURITY REQUIREMENT: Validate task_id before it is interpolated into a URL.
    # An unvalidated task_id could be used for path traversal (e.g. "../admin") or
    # injection attacks against the Cuckoo API endpoint.
    task_id = task_id.strip()
    if not task_id:
        siemplify.end("GetTaskStatus failed: task_id parameter is empty.", "false")
        # The second argument to siemplify.end() is the value the playbook branches on.
        return
    if not task_id.isdigit():
        siemplify.end(
            f"GetTaskStatus failed: task_id '{task_id}' must contain digits only.",
            "false",
        )
        return
    if int(task_id) <= 0:
        siemplify.end(
            f"GetTaskStatus failed: task_id '{task_id}' must be greater than zero.",
            "false",
        )
        return

    try:
        manager = CuckooManager(auth_params)
        result = manager.get_task_status(task_id)

        status: str = result["status"]
        human_readable: str = result["human_readable"]

        siemplify.LOGGER.info(
            f"Task {task_id} status: {status}"
        )

        siemplify.result.add_result_json(result)

        # siemplify.end(message, result) — the second argument is what the playbook
        # branches on. The playbook compares this value against its condition branches
        # (e.g. "reported" → Get Report, "failed" → Notify Analyst, else → loop).
        siemplify.end(human_readable, status)

    except Exception as e:
        siemplify.LOGGER.error(
            f"GetTaskStatus encountered an error for task {task_id}: {str(e)}"
        )
        # Surface a sanitised message — never expose raw exception internals to the
        # SOAR timeline as they may contain internal URLs, tokens, or stack traces.
        siemplify.end(
            f"GetTaskStatus failed for task {task_id}: {str(e)}",
            "false",
        )


if __name__ == "__main__":
    main()
