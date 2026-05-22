from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import requests

GRAPH_API_BASE = "https://graph.facebook.com"

logger = logging.getLogger(__name__)


class FacebookApiError(RuntimeError):
    """Raised when the Facebook Graph API returns an error response."""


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
    response = requests.post(url, data=payload, timeout=timeout)
    data = _handle_response(response)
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
    response = requests.get(url, params=params, timeout=timeout)
    data = _handle_response(response)
    logger.debug("Fetched Facebook page details for %s: %s", page_id, data)
    return data
