"""
Reads integration-level credentials from the Chronicle SOAR global configuration
and returns them as a typed dataclass. This module is the single source of truth
for authentication parameters used by the Cuckoo integration.
"""

# Standard library
import re

# Third-party
from dataclasses import dataclass

# Local
from TIPCommon import extract_script_param


@dataclass
class SessionAuthenticationParameters:
    """
    Typed container for Cuckoo integration credentials.

    Fields:
        api_root:   Base URL of the Cuckoo instance, e.g. http://x.x.x.x:8090.
                    Trailing slashes are stripped before storage.
        api_token:  Bearer token for Cuckoo API authentication.
                    May be an empty string if the instance has no auth configured.
        verify_ssl: Whether to verify SSL certificates on outbound HTTP requests.
    """

    api_root: str
    api_token: str
    verify_ssl: bool


def get_auth_params(siemplify) -> SessionAuthenticationParameters:
    """
    Extract Cuckoo credentials from the Chronicle SOAR integration configuration
    and return them as a SessionAuthenticationParameters dataclass.

    Args:
        siemplify: The SiemplifyAction (or SiemplifyConnector) instance provided
                   by the SOAR framework. Its .parameters dict holds the values
                   configured on the integration settings page.

    Returns:
        SessionAuthenticationParameters populated with api_root, api_token,
        and verify_ssl as extracted from the SOAR global configuration.

    Raises:
        ValueError: If api_root is empty or does not start with http:// or https://.
    """

    api_root = extract_script_param(
        siemplify=siemplify,
        input_dictionary=siemplify.parameters,
        param_name="Api Root",
        is_mandatory=True,
        print_value=True,
    ).rstrip("/")  # Strip trailing slashes so URL construction never produces double slashes

    # Validate api_root early so any misconfiguration surfaces here with a clear,
    # actionable message rather than deep inside api_client.py as a confusing
    # requests.exceptions.MissingSchema or ConnectionError.
    if not api_root:
        raise ValueError(
            "Api Root cannot be empty — please provide the full URL of the "
            "Cuckoo instance e.g. http://x.x.x.x:8090"
        )
    if not api_root.startswith(("http://", "https://")):
        raise ValueError(
            f"Api Root must start with http:// or https:// — received: {api_root}"
        )

    api_token = extract_script_param(
        siemplify=siemplify,
        input_dictionary=siemplify.parameters,
        param_name="API Token",
        is_mandatory=False,
        print_value=False,  # SECURITY REQUIREMENT: never log the token — it would appear in plain text in SOAR execution logs
        default_value="",   # Empty string signals "no auth" — never substitute a real default token here
    )

    verify_ssl_raw = extract_script_param(
        siemplify=siemplify,
        input_dictionary=siemplify.parameters,
        param_name="Verify SSL",
        is_mandatory=False,
        print_value=True,
        default_value="false",  # Cuckoo docs show SSL verification unchecked by default
    )

    # SOAR stores all parameters as strings; convert to bool explicitly so callers
    # receive a proper Python boolean rather than the string "true" or "false".
    verify_ssl: bool = verify_ssl_raw.strip().lower() == "true"

    return SessionAuthenticationParameters(
        api_root=api_root,
        api_token=api_token,
        verify_ssl=verify_ssl,
    )
