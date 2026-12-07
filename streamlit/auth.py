import logging
from collections.abc import Iterable, Mapping
from typing import Any, Optional

import streamlit as st

logger = logging.getLogger(__name__)

REQUIRED_AUTH_KEYS = (
    "redirect_uri",
    "cookie_secret",
    "client_id",
    "client_secret",
    "server_metadata_url",
)
MIN_COOKIE_SECRET_LENGTH = 32
PLACEHOLDER_PREFIX = "REPLACE_WITH_"


def _extract_string_list(section: Mapping[str, Any], key: str) -> Optional[list[str]]:
    raw = section.get(key, [])
    if raw is None:
        return []
    if isinstance(raw, str) or not isinstance(raw, Iterable):
        return None
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            return None
        value = item.strip()
        if value:
            cleaned.append(value)
    return cleaned


def validate_auth_configuration(secrets_mapping: Mapping[str, Any]) -> tuple[bool, str]:
    """Validate [auth] OIDC keys and fail-closed [access_control] allowlists."""
    try:
        auth_section = secrets_mapping.get("auth")
    except Exception:
        return False, "Missing [auth] section in Streamlit secrets."

    if not isinstance(auth_section, Mapping):
        return False, "Missing or invalid [auth] section in Streamlit secrets."

    for key in REQUIRED_AUTH_KEYS:
        value = auth_section.get(key)
        if not isinstance(value, str) or not value.strip():
            return False, f"Missing required [auth].{key} setting."
        if value.strip().startswith(PLACEHOLDER_PREFIX):
            return False, f"Placeholder value configured for [auth].{key}."

    cookie_secret = str(auth_section["cookie_secret"]).strip()
    if len(cookie_secret) < MIN_COOKIE_SECRET_LENGTH:
        return (
            False,
            f"[auth].cookie_secret must be at least {MIN_COOKIE_SECRET_LENGTH} characters.",
        )

    try:
        access_section = secrets_mapping.get("access_control")
    except Exception:
        return False, "Missing [access_control] section in Streamlit secrets."

    if not isinstance(access_section, Mapping):
        return False, "Missing or invalid [access_control] section in Streamlit secrets."

    allowed_emails = _extract_string_list(access_section, "allowed_emails")
    allowed_domains = _extract_string_list(access_section, "allowed_domains")
    if allowed_emails is None or allowed_domains is None:
        return (
            False,
            "[access_control] allowed_emails and allowed_domains must be lists of strings.",
        )

    if not allowed_emails and not allowed_domains:
        return (
            False,
            "[access_control] requires at least one entry in allowed_emails or allowed_domains.",
        )

    return True, ""


def is_user_authorized(
    email: Optional[str],
    email_verified: Any,
    allowed_emails: Iterable[str],
    allowed_domains: Iterable[str],
) -> bool:
    """Authorize a verified OIDC email against explicit email and/or domain allowlists."""
    verified = email_verified is True or (
        isinstance(email_verified, str) and email_verified.strip().lower() == "true"
    )
    if not verified:
        return False

    normalized_email = (email or "").strip().lower()
    if "@" not in normalized_email:
        return False

    local_part, domain_part = normalized_email.rsplit("@", 1)
    if not local_part or not domain_part:
        return False

    normalized_allowed_emails = {
        entry.strip().lower() for entry in allowed_emails if isinstance(entry, str) and entry.strip()
    }
    if normalized_email in normalized_allowed_emails:
        return True

    normalized_allowed_domains = {
        entry.strip().lstrip("@").lower()
        for entry in allowed_domains
        if isinstance(entry, str) and entry.strip().lstrip("@")
    }
    return domain_part in normalized_allowed_domains


def _load_secrets_safely() -> Optional[Mapping[str, Any]]:
    try:
        # Accessing keys triggers Streamlit's lazy secrets load.
        return st.secrets.to_dict()
    except Exception as exc:
        logger.error("Failed to load Streamlit secrets (%s).", type(exc).__name__)
        return None


def _render_auth_card(
    *,
    message: str,
    status: str = "info",
    button_label: Optional[str] = None,
    button_type: str = "primary",
    on_click: Any = None,
    caption: Optional[str] = None,
) -> None:
    """Render a centered, card-style authentication view using native Streamlit layout."""
    st.space("large")
    with st.container(horizontal_alignment="center"):
        with st.container(
            border=True,
            width=460,
            horizontal_alignment="center",
            gap="medium",
        ):
            st.subheader("OSU Smart Compost Console", text_alignment="center")
            if status == "error":
                st.error(message)
            else:
                st.markdown(message, width="stretch", text_alignment="center")
            if button_label and on_click is not None:
                st.button(
                    button_label,
                    type=button_type,
                    on_click=on_click,
                    width="stretch",
                )
            if caption:
                st.caption(caption, text_alignment="center")


def require_authenticated_user() -> Optional[dict[str, str]]:
    """Gate the Streamlit app behind native Google OIDC and fail-closed authorization."""
    secrets_dict = _load_secrets_safely()
    if secrets_dict is None:
        _render_auth_card(
            message=(
                "Authentication is not configured properly on the server. "
                "Contact an administrator."
            ),
            status="error",
        )
        return None

    is_valid, reason = validate_auth_configuration(secrets_dict)
    if not is_valid:
        logger.error("Invalid Streamlit OIDC configuration: %s", reason)
        _render_auth_card(
            message=(
                "Authentication is not configured properly on the server. "
                "Contact an administrator."
            ),
            status="error",
        )
        return None

    try:
        logged_in = bool(st.user.is_logged_in)
    except Exception as exc:
        logger.error("Unable to inspect OIDC login state (%s).", type(exc).__name__)
        _render_auth_card(
            message=(
                "Authentication service is temporarily unavailable. "
                "Contact an administrator."
            ),
            status="error",
        )
        return None

    if not logged_in:
        _render_auth_card(
            message=(
                "Sign in with an authorized Google account to access the "
                "OSU Smart Compost Bin console."
            ),
            button_label="Sign in with Google",
            button_type="primary",
            on_click=st.login,
            caption="Authorized internal researchers only",
        )
        return None

    email = st.user.get("email")
    email_verified = st.user.get("email_verified")
    display_name = str(st.user.get("name") or email or "Researcher")

    access_section = secrets_dict["access_control"]
    allowed_emails = _extract_string_list(access_section, "allowed_emails") or []
    allowed_domains = _extract_string_list(access_section, "allowed_domains") or []

    if not is_user_authorized(email, email_verified, allowed_emails, allowed_domains):
        logger.warning("Unauthorized OIDC login attempt denied.")
        _render_auth_card(
            message=(
                "Access denied: your Google account is not authorized to view "
                "this console."
            ),
            status="error",
            button_label="Sign out",
            button_type="secondary",
            on_click=st.logout,
        )
        return None

    with st.sidebar:
        st.caption(f"Signed in as **{display_name}**")
        if email:
            st.caption(str(email))
        st.button("Sign out", on_click=st.logout, use_container_width=True)
        st.divider()

    return {"email": str(email), "name": display_name}
