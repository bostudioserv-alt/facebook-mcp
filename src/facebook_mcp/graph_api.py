"""Official Meta Graph API Engine for Facebook Pages (Optional).

Used for safe, ToS-compliant Page management, Insights reading, and Post publishing/scheduling
on Pages you own/manage when `META_ACCESS_TOKEN` is configured.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

import httpx

GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v21.0")
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"


def get_meta_token() -> Optional[str]:
    tok = (os.environ.get("META_ACCESS_TOKEN") or "").strip()
    if not tok or tok.lower() in {"your_meta_user_or_page_access_token", "none"}:
        return None
    return tok


def _sanitize(err: Any) -> str:
    s = str(err or "")
    tok = get_meta_token()
    if tok and len(tok) >= 8:
        s = s.replace(tok, "[REDACTED_TOKEN]")
    s = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", s)
    return s[:500]


def list_managed_pages() -> Dict[str, Any]:
    token = get_meta_token()
    if not token:
        return {
            "status": "token_missing",
            "message": "Set META_ACCESS_TOKEN in mcp_config.json env to list and manage your Facebook Pages via Meta Graph API.",
        }
    try:
        with httpx.Client(timeout=20) as client:
            r = client.get(
                f"{GRAPH_BASE}/me/accounts",
                params={"fields": "id,name,category,fan_count,followers_count,link", "access_token": token},
            )
            data = r.json()
            if r.status_code >= 400 or "error" in data:
                return {"status": "error", "message": _sanitize(data.get("error", data))}
            pages = data.get("data", [])
            return {"status": "success", "count": len(pages), "pages": pages}
    except Exception as e:
        return {"status": "error", "message": _sanitize(e)}


def get_page_insights(page_id: str, period: str = "days_28") -> Dict[str, Any]:
    token = get_meta_token()
    if not token:
        return {"status": "token_missing", "message": "Set META_ACCESS_TOKEN to fetch official Meta Graph API Insights."}
    try:
        with httpx.Client(timeout=25) as client:
            info_r = client.get(
                f"{GRAPH_BASE}/{page_id}",
                params={
                    "fields": "id,name,category,about,fan_count,followers_count,website,phone,emails,link",
                    "access_token": token,
                },
            )
            posts_r = client.get(
                f"{GRAPH_BASE}/{page_id}/posts",
                params={
                    "fields": "id,message,created_time,permalink_url,shares,likes.summary(true),comments.summary(true)",
                    "limit": 10,
                    "access_token": token,
                },
            )
            insights_r = client.get(
                f"{GRAPH_BASE}/{page_id}/insights",
                params={
                    "metric": "page_impressions_unique,page_post_engagements,page_views_total",
                    "period": period,
                    "access_token": token,
                },
            )
            return {
                "status": "success",
                "page": info_r.json(),
                "recent_posts": posts_r.json().get("data", []),
                "insights": insights_r.json().get("data", []),
            }
    except Exception as e:
        return {"status": "error", "message": _sanitize(e)}


def publish_page_post(
    page_id: str,
    message: str,
    image_path: Optional[str] = None,
    link: Optional[str] = None,
    scheduled_publish_time: Optional[int] = None,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Publishes (or previews when dry_run=True) a post to a Facebook Page you manage via official Meta Graph API."""
    if dry_run:
        return {
            "status": "dry_run_preview",
            "page_id": page_id,
            "message": message,
            "image_path": image_path,
            "link": link,
            "scheduled_publish_time": scheduled_publish_time,
            "note": "Nothing was published yet (dry_run=True). Pass dry_run=False after user confirmation to publish.",
        }

    token = get_meta_token()
    if not token:
        return {"status": "token_missing", "message": "Set META_ACCESS_TOKEN (Page Access Token with pages_manage_posts) to publish."}

    try:
        with httpx.Client(timeout=45) as client:
            if image_path:
                if not os.path.isfile(image_path):
                    return {"status": "error", "message": f"Image file not found: {image_path}"}
                data: Dict[str, Any] = {"caption": message, "access_token": token}
                if scheduled_publish_time:
                    data["published"] = "false"
                    data["scheduled_publish_time"] = str(scheduled_publish_time)
                with open(image_path, "rb") as f:
                    r = client.post(
                        f"{GRAPH_BASE}/{page_id}/photos",
                        data=data,
                        files={"source": (os.path.basename(image_path), f)},
                    )
            else:
                payload: Dict[str, Any] = {"message": message, "access_token": token}
                if link:
                    payload["link"] = link
                if scheduled_publish_time:
                    payload["published"] = "false"
                    payload["scheduled_publish_time"] = str(scheduled_publish_time)
                r = client.post(f"{GRAPH_BASE}/{page_id}/feed", data=payload)

            res = r.json()
            if r.status_code >= 400 or "error" in res:
                return {"status": "error", "message": _sanitize(res.get("error", res))}
            return {"status": "published", "result": res}
    except Exception as e:
        return {"status": "error", "message": _sanitize(e)}
