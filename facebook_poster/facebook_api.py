from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests

GRAPH_API_BASE = "https://graph.facebook.com"

# Transient conditions worth another attempt. Facebook returned a response in
# these cases, so we know the request did not take effect.
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = 5

logger = logging.getLogger(__name__)


class FacebookApiError(RuntimeError):
    """Raised when the Facebook Graph API returns an error response."""


class FacebookApiUncertain(FacebookApiError):
    """Raised when a write was sent but its outcome could not be observed.

    The publish may or may not have happened on Facebook's side. Retrying is
    unsafe — it would post the photo twice — so the caller has to decide how
    to settle the ambiguity rather than blindly trying again.
    """


@dataclass(frozen=True)
class PublishedPhoto:
    photo_id: str
    post_id: Optional[str]


def _handle_response(response: requests.Response) -> dict:
    if response.status_code >= 400:
        message: Optional[str] = None
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            err = payload.get("error") or {}
            message = err.get("message")
            subcode = err.get("error_subcode")
            if subcode and message:
                message = f"{message} (subcode {subcode})"
        if not message:
            message = (response.text or "")[:300] or "no response body"
        raise FacebookApiError(
            f"Facebook Graph API error ({response.status_code}): {message}"
        )

    try:
        return response.json()
    except ValueError as exc:
        raise FacebookApiError("Failed to parse Graph API response as JSON") from exc


def _request(
    method: str,
    url: str,
    *,
    timeout: int,
    retry_safe: bool,
    label: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_seconds: int = DEFAULT_BACKOFF_SECONDS,
    **kwargs: Any,
) -> dict:
    """Perform a Graph API call, converting transport errors into our own type.

    `requests` raises subclasses of OSError, not RuntimeError, so without this
    wrapper a DNS blip or a timeout escapes every `except FacebookApiError` in
    the codebase and kills the run before the notifier can report it.

    `retry_safe` marks calls whose repetition cannot cause visible harm (plain
    GETs). For the rest, only failures that provably happened *before* the
    request was delivered are retried; anything ambiguous raises
    FacebookApiUncertain instead, because a blind retry would publish the
    photo a second time.
    """
    last_error: Optional[str] = None

    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.request(method, url, timeout=timeout, **kwargs)
        except requests.ConnectTimeout as exc:
            # The connection was never established, so nothing reached Facebook.
            last_error = f"connect timeout: {exc}"
        except requests.ReadTimeout as exc:
            # The request went out and the response never came back. For a write
            # we cannot tell whether it landed.
            if not retry_safe:
                raise FacebookApiUncertain(
                    f"{label}: request was sent but no response was read ({exc}); "
                    "the post may or may not have been published"
                ) from exc
            last_error = f"read timeout: {exc}"
        except requests.RequestException as exc:
            # Connection resets, SSL failures and the like. On a write these can
            # strike either side of delivery, so treat them as ambiguous too.
            if not retry_safe:
                raise FacebookApiUncertain(
                    f"{label}: connection failed after the request was sent ({exc}); "
                    "the post may or may not have been published"
                ) from exc
            last_error = str(exc)
        else:
            if response.status_code in RETRYABLE_STATUS and attempt < max_attempts:
                last_error = f"HTTP {response.status_code}"
            else:
                return _handle_response(response)

        if attempt >= max_attempts:
            break

        delay = backoff_seconds * attempt
        logger.warning(
            "%s failed (%s); retrying in %ss (attempt %d/%d)",
            label,
            last_error,
            delay,
            attempt + 1,
            max_attempts,
        )
        time.sleep(delay)

    raise FacebookApiError(f"{label} failed after {max_attempts} attempts: {last_error}")


def _require_field(data: dict, field: str, label: str) -> str:
    value = data.get(field)
    if not value:
        raise FacebookApiError(f"Graph API response did not include {label}")
    return value


def publish_photo(
    access_token: str,
    page_id: str,
    image_url: str,
    caption: str,
    graph_api_version: str,
    timeout: int = 60,
) -> PublishedPhoto:
    # Single-step publish: POST /{page-id}/photos with a publicly fetchable URL
    # uploads, attaches the caption, and publishes in one call. Facebook
    # downloads the URL server-side during this request, so the timeout
    # must allow for that fetch.
    url = f"{GRAPH_API_BASE}/{graph_api_version}/{page_id}/photos"
    payload = {
        "url": image_url,
        "caption": caption,
        "published": "true",
        "access_token": access_token,
    }
    data = _request(
        "POST",
        url,
        data=payload,
        timeout=timeout,
        retry_safe=False,
        label="Publish photo",
    )
    photo_id = _require_field(data, "id", "a photo ID")
    post_id = data.get("post_id")
    logger.debug("Published photo %s (post %s)", photo_id, post_id)
    return PublishedPhoto(photo_id=photo_id, post_id=post_id)


def get_page_details(
    access_token: str,
    page_id: str,
    graph_api_version: str,
    timeout: int = 30,
) -> dict:
    url = f"{GRAPH_API_BASE}/{graph_api_version}/{page_id}"
    params = {"fields": "id,name,username", "access_token": access_token}
    data = _request(
        "GET",
        url,
        params=params,
        timeout=timeout,
        retry_safe=True,
        label="Fetch page details",
    )
    logger.debug("Fetched Facebook page details for %s: %s", page_id, data)
    return data
