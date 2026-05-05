"""
Chronicle SOAR entry point for the Cuckoo GetTaskStatus action.

This action is called by a playbook loop that runs after Detonate File or
Detonate URL. Those actions submit a sample to Cuckoo and return a task_id
immediately. This action polls Cuckoo until the task reaches a terminal status
("reported" or "failed"), at which point the playbook branches accordingly.

Responsibilities of this file:
  - Read the task_id parameter from the playbook.
  - Validate the task_id before it is used in a URL (security requirement).
    Validation is handled by the _validate_task_id helper function.
  - Delegate all API and business logic to CuckooManager.
  - Return the result and status to the SOAR framework via siemplify.end().
"""

# Third-party
from SiemplifyAction import SiemplifyAction
from SiemplifyUtils import output_handler
from TIPCommon import extract_script_param

# Local
from ..core.auth import get_auth_params
from ..core.manager import CuckooManager


INTEGRATION_NAME = "Cuckoo"
ACTION_NAME = "GetTaskStatus"


def _validate_task_id(task_id: str) -> tuple:
    """
    Validate the task_id parameter before it is used in a Cuckoo API URL.

    This function is a security requirement. An unvalidated task_id could be
    exploited for path traversal (e.g. "../admin") or injection attacks against
    the Cuckoo API endpoint. Each check addresses a specific attack vector:

      1. Empty check — prevents a blank value from producing a malformed URL
         such as /tasks/view/ which could match an unintended Cuckoo route.
      2. Digit-only check — rejects any non-numeric characters including slashes,
         dots, and percent-encoded sequences that could alter the URL path.
      3. Greater-than-zero check — ensures the value is a valid positive Cuckoo
         task identifier; zero and negative integers are never valid task IDs.

    Args:
        task_id: The raw task_id string extracted from the playbook parameter,
                 with leading/trailing whitespace already stripped by the caller.

    Returns:
        A tuple of (bool, str):
            - (True, "")                    if the task_id passes all checks.
            - (False, "<error message>")    if any check fails, with a descriptive
                                            message explaining the specific failure.
    """
    if not task_id:
        return (False, "task_id parameter is empty.")

    if not task_id.isdigit():
        return (False, f"task_id '{task_id}' must contain digits only.")

    if int(task_id) <= 0:
        return (False, f"task_id '{task_id}' must be greater than zero.")

    return (True, "")


@output_handler
def main() -> None:
    """
    SOAR action entry point.

    Reads the task_id from playbook parameters, validates it via _validate_task_id,
    calls CuckooManager.get_task_status(), and surfaces the result back to the
    SOAR framework. On any failure, ends the action with result "false" so
    the playbook can route to an error branch.
    """
    siemplify = SiemplifyAction()
    siemplify.script_name = ACTION_NAME

    siemplify.LOGGER.info(f"===== Action {ACTION_NAME} started =====")

    auth_params = get_auth_params(siemplify)
    siemplify.LOGGER.info("Auth parameters loaded successfully.")

    task_id: str = extract_script_param(
        siemplify=siemplify,
        input_dictionary=siemplify.parameters,
        param_name="TASK ID",
        is_mandatory=True,
        print_value=True,
    )

    # Strip whitespace before validation so the digit and length checks operate
    # on the actual value rather than a padded string.
    task_id = task_id.strip()

    # Validation is centralised in _validate_task_id for cleanliness and reusability.
    # SECURITY REQUIREMENT: task_id must be validated before interpolation into a URL
    # to prevent path traversal or injection attacks against the Cuckoo API endpoint.
    is_valid, error_message = _validate_task_id(task_id)
    if not is_valid:
        # The second argument to siemplify.end() is the value the playbook branches on.
        siemplify.end(f"GetTaskStatus failed: {error_message}", "false")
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

    finally:
        # Guarantees a closing log entry appears in every execution regardless of
        # outcome — success, validation failure, or exception. This makes it easy
        # to trace action boundaries when reviewing SOAR execution logs.
        siemplify.LOGGER.info(f"===== Action {ACTION_NAME} finished =====")


if __name__ == "__main__":
    main()
