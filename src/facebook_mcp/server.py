#!/usr/bin/env python3
"""Facebook MCP Server (`facebook-mcp`).

Dual-engine design matching `google-flow-mcp` and `google-ai-studio-mcp`:
1. Persistent Chrome Session Mode (Default — zero API key required):
   Drives `https://www.facebook.com` using a dedicated Chrome profile at
   `~/.facebook-mcp/chrome-profile` for Page audits, client discovery, post reading,
   brand asset downloading (logo/cover/posts), and desktop/mobile screenshots.
2. Official Meta Graph API Mode (Optional — `META_ACCESS_TOKEN`):
   Safe, ToS-compliant Page listing, official Insights, and Page post publishing/scheduling.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import threading
from typing import Any, Dict, Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP  # type: ignore

from facebook_mcp.browser_engine import (
    capture_fb_screenshot,
    download_fb_page_assets,
    get_fb_page_posts,
    get_media_dir,
    inspect_fb_page,
    inspect_fb_ui,
    login_and_verify_fb_session,
    search_fb_pages,
)
from facebook_mcp.graph_api import (
    get_page_insights,
    list_managed_pages,
    publish_page_post,
)

mcp = FastMCP(
    "facebook",
    instructions=(
        "Facebook Page Audit, Brand Discovery, Asset Harvesting & Publishing MCP Server. "
        "Uses a dedicated persistent Chrome profile (~/.facebook-mcp/chrome-profile) for Page audits, "
        "post reading, logo/cover/media downloads, and screenshots (call `fb_browser_login` once to sign in), "
        "plus optional Official Meta Graph API tools (`fb_api_*`) for managed Page insights and publishing."
    ),
)

_BROWSER_LOCK = threading.Lock()
_MAX_INLINE_IMAGE_BYTES = 3 * 1024 * 1024


def _with_inline_image(result: Dict[str, Any], show_image: bool = False) -> Any:
    path = result.get("output_path")
    if not (show_image and path and os.path.isfile(path)):
        return result
    if os.path.getsize(path) > _MAX_INLINE_IMAGE_BYTES:
        return result
    try:
        from mcp.types import CallToolResult, TextContent

        try:
            from mcp.server.mcpserver import Image
        except ImportError:
            from mcp.server.fastmcp import Image  # type: ignore

        image = Image(path=path).to_image_content()
        content = [TextContent(type="text", text=json.dumps(result, indent=2)), image]
        return CallToolResult(content=content, structured_content={"result": result})
    except Exception:
        return result


@mcp.tool()
def fb_browser_login(wait_seconds: int = 120) -> Dict[str, Any]:
    """Open Facebook (`https://www.facebook.com`) in a visible Chrome window so you can sign in once.

    Saves your session in `~/.facebook-mcp/chrome-profile` (completely isolated from your main Chrome).

    Args:
        wait_seconds: Seconds to wait for sign-in completion (default 120, max 140).
    """
    with _BROWSER_LOCK:
        return login_and_verify_fb_session(wait_seconds=wait_seconds)


@mcp.tool()
def fb_inspect_page(
    page_url: str,
    capture_screenshots: bool = True,
    include_about: bool = True,
) -> Any:
    """Audit a Facebook Page and extract real business/brand data (name, followers, bio, phones, email, website, logo/cover URLs, About tab, and screenshot).

    Ideal for client discovery, marketing proposals, and competitor audits.

    Args:
        page_url: Full Facebook Page URL or handle (e.g. 'https://www.facebook.com/SomeBrand' or 'SomeBrand').
        capture_screenshots: Capture and return a desktop screenshot of the Page (default True).
        include_about: Also visit the Page's About tab to gather phones, addresses, and services (default True).
    """
    with _BROWSER_LOCK:
        res = inspect_fb_page(
            page_url=page_url,
            capture_screenshots=capture_screenshots,
            include_about=include_about,
        )
    return _with_inline_image(res, show_image=capture_screenshots)


@mcp.tool()
def fb_get_page_posts(
    page_url: str,
    max_posts: int = 10,
    scroll_rounds: int = 4,
) -> Dict[str, Any]:
    """Read the latest posts from a Facebook Page (post copy, permalinks, and image URLs) for content & brand voice audit.

    Args:
        page_url: Full Facebook Page URL or handle.
        max_posts: Maximum number of posts to extract (1-25, default 10).
        scroll_rounds: Number of polite scroll passes (1-10, default 4).
    """
    with _BROWSER_LOCK:
        return get_fb_page_posts(page_url=page_url, max_posts=max_posts, scroll_rounds=scroll_rounds)


@mcp.tool()
def fb_download_page_assets(
    page_url: str,
    max_post_images: int = 6,
    output_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Download a Facebook Page's profile photo (logo), cover banner, and recent post images locally into `~/Downloads/facebook-mcp/<page>/`.

    Args:
        page_url: Full Facebook Page URL or handle.
        max_post_images: Max recent post images to save (0-20, default 6).
        output_dir: Optional custom folder to save the downloaded images.
    """
    with _BROWSER_LOCK:
        return download_fb_page_assets(
            page_url=page_url,
            max_post_images=max_post_images,
            output_dir=output_dir,
        )


@mcp.tool()
def fb_capture_screenshot(
    url: str,
    full_page: bool = False,
    mobile_viewport: bool = False,
    output_path: Optional[str] = None,
) -> Any:
    """Capture a crisp desktop (1440x900) or mobile (430x932) screenshot of any Facebook Page or post and return it inline.

    Args:
        url: Facebook Page or post URL.
        full_page: Capture full scrollable page height (default False).
        mobile_viewport: Use mobile 430x932 viewport when True (default False).
        output_path: Optional output PNG path.
    """
    with _BROWSER_LOCK:
        res = capture_fb_screenshot(
            url=url,
            full_page=full_page,
            mobile_viewport=mobile_viewport,
            output_path=output_path,
        )
    return _with_inline_image(res, show_image=True)


@mcp.tool()
def fb_search_pages(query: str, max_results: int = 10) -> Dict[str, Any]:
    """Search Facebook Pages by brand name or keyword (read-only discovery).

    Args:
        query: Brand name, business name, or category keyword.
        max_results: Maximum results to return (1-20, default 10).
    """
    with _BROWSER_LOCK:
        return search_fb_pages(query=query, max_results=max_results)


@mcp.tool()
def fb_api_list_my_pages() -> Dict[str, Any]:
    """List Facebook Pages you manage via the Official Meta Graph API (requires META_ACCESS_TOKEN)."""
    return list_managed_pages()


@mcp.tool()
def fb_api_get_page_insights(page_id: str, period: str = "days_28") -> Dict[str, Any]:
    """Fetch official Page metadata, recent posts, and Insights metrics via Meta Graph API (requires META_ACCESS_TOKEN).

    Args:
        page_id: Numeric Facebook Page ID.
        period: Insights period ('day', 'week', 'days_28'). Default 'days_28'.
    """
    return get_page_insights(page_id=page_id, period=period)


@mcp.tool()
def fb_api_publish_post(
    page_id: str,
    message: str,
    image_path: Optional[str] = None,
    link: Optional[str] = None,
    scheduled_publish_time: Optional[int] = None,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Preview (`dry_run=True` default) or publish/schedule a post to a Facebook Page you manage via Official Meta Graph API.

    Args:
        page_id: Numeric Facebook Page ID.
        message: Post caption / text.
        image_path: Optional local path to a photo to publish with the post.
        link: Optional URL to attach (text/link posts only).
        scheduled_publish_time: Optional UNIX timestamp (at least 10 minutes in the future) to schedule the post.
        dry_run: Safety default True previews without publishing; pass False after user confirmation to publish.
    """
    return publish_page_post(
        page_id=page_id,
        message=message,
        image_path=image_path,
        link=link,
        scheduled_publish_time=scheduled_publish_time,
        dry_run=dry_run,
    )


@mcp.tool()
def fb_show_latest(media_type: str = "any") -> Any:
    """Show the most recently saved Facebook screenshot or downloaded asset from `~/Downloads/facebook-mcp`."""
    media_dir = get_media_dir()
    files = [
        p
        for p in glob.glob(os.path.join(media_dir, "**", "*"), recursive=True)
        if os.path.isfile(p) and "_debug" not in p and os.path.splitext(p)[1].lower() in (".png", ".jpg", ".jpeg", ".webp")
    ]
    if not files:
        return {"status": "empty", "media_dir": media_dir, "message": "No saved Facebook screenshots or assets yet."}
    latest = max(files, key=os.path.getmtime)
    res = {"status": "ok", "output_path": latest, "size_bytes": os.path.getsize(latest)}
    return _with_inline_image(res, show_image=True)


@mcp.tool()
def fb_inspect_ui(url: str = "https://www.facebook.com/", show_browser: bool = False) -> Dict[str, Any]:
    """Diagnostic tool: checks Facebook login/checkpoint status and saves a screenshot.

    Args:
        url: Facebook URL to inspect.
        show_browser: Show Chrome visibly while inspecting (default False).
    """
    with _BROWSER_LOCK:
        return inspect_fb_ui(url=url, show_browser=show_browser)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Facebook MCP Server (stdio or streamable-http).")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio).",
    )
    parser.add_argument("--host", default=os.environ.get("FB_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("FB_PORT", "8020")))
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
