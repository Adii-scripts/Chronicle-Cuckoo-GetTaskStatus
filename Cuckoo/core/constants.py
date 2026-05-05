"""
Single source of truth for all shared constants used across the Cuckoo
Chronicle SOAR integration. Centralising constants here prevents magic numbers
and strings from being scattered across files and ensures that any change to a
shared value only needs to be made in one place.
"""


# Number of seconds before an HTTP request is aborted.
# Mandatory to prevent the SOAR playbook from hanging indefinitely if Cuckoo
# is unreachable — without a timeout the requests library will wait forever.
TIMEOUT = 15

# The four statuses Cuckoo can legitimately return for a task.
# Any status outside this set is unexpected and should be logged as a warning.
# frozenset is used instead of set because these values are immutable constants
# that must never be modified at runtime.
VALID_STATUSES = frozenset({"pending", "running", "completed", "reported"})

# Statuses that cause the playbook to stop looping and branch to the next step.
# The playbook only moves forward when one of these values is returned.
# frozenset is used instead of set because these values are immutable constants
# that must never be modified at runtime.
TERMINAL_STATUSES = frozenset({"reported", "failed"})

# Statuses that mean analysis is still in progress.
# The playbook should wait and call GetTaskStatus again when one of these is returned.
# frozenset is used instead of set because these values are immutable constants
# that must never be modified at runtime.
WAITING_STATUSES = frozenset({"pending", "running", "completed"})

# Maximum number of characters shown for the target file or URL in human-readable
# messages. Targets longer than this are truncated with "..." to keep the SOAR
# case timeline readable and prevent excessively long strings from cluttering the UI.
MAX_TARGET_LENGTH = 50

# Fake task ID used in mock responses during local development and testing.
# This value is used by CuckooApiClient when MOCK_MODE is True so that downstream
# code has a realistic-looking identifier to work with without a real Cuckoo instance.
MOCK_TASK_ID = "889621"
