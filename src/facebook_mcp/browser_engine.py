"""Browser-driven Facebook Page Audit, Asset & Screenshot Engine (Persistent Chrome Profile).

Uses a dedicated persistent Google Chrome profile at `~/.facebook-mcp/chrome-profile`
(same architecture as `google-flow-mcp` and `google-ai-studio-mcp`).

Safety invariants:
- Strictly read-only page discovery, brand auditing, asset downloading, and screenshots.
- Never attempts to bypass CAPTCHAs, 2FA, or security checkpoints — stops and reports `checkpoint_required`.
- Never performs automated likes, comments, follows, or bulk messaging.
"""

from __future__ import annotations

import base64
import os
import re
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

FB_HOME_URL = "https://www.facebook.com/"


def get_profile_dir() -> str:
    default_dir = os.path.expanduser("~/.facebook-mcp/chrome-profile")
    profile_dir = os.environ.get("FB_CHROME_PROFILE") or default_dir
    os.makedirs(profile_dir, exist_ok=True)
    return profile_dir


def get_media_dir() -> str:
    default_dir = os.path.expanduser("~/Downloads/facebook-mcp")
    media_dir = os.path.expanduser(os.environ.get("FB_MEDIA_DIR") or default_dir)
    os.makedirs(media_dir, exist_ok=True)
    return media_dir


def get_debug_dir() -> str:
    d = os.path.join(get_media_dir(), "_debug")
    os.makedirs(d, exist_ok=True)
    return d


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:45] or "fb_page"


def _page_slug_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.strip("/")
    if not path:
        return "facebook_home"
    parts = [p for p in path.split("/") if p and p not in ("pg", "p", "people")]
    return _slugify(parts[0] if parts else path)


def _normalize_fb_url(url_or_handle: str) -> str:
    s = (url_or_handle or "").strip()
    if not s:
        return FB_HOME_URL
    if s.startswith("http://") or s.startswith("https://"):
        return s
    return f"https://www.facebook.com/{s.lstrip('@/')}"


def _want_hidden(show_browser: Optional[bool] = None) -> bool:
    if show_browser is not None:
        return not show_browser
    return os.getenv("FB_SHOW_BROWSER", "").strip().lower() not in ("1", "true", "yes")


def _cleanup_stale_locks(profile_dir: str) -> None:
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        lock_file = os.path.join(profile_dir, name)
        if os.path.lexists(lock_file):
            try:
                os.remove(lock_file)
            except OSError:
                pass


def _launch_persistent_context(
    playwright: Any,
    hidden: bool = False,
    viewport: Optional[Dict[str, int]] = None,
):
    profile_dir = get_profile_dir()
    _cleanup_stale_locks(profile_dir)

    vp = viewport or {"width": 1440, "height": 900}
    hidden_args = (
        [
            "--window-position=-32000,-32000",
            f"--window-size={vp['width']},{vp['height']}",
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
        ]
        if hidden
        else [f"--window-size={vp['width']},{vp['height']}"]
    )

    return playwright.chromium.launch_persistent_context(
        user_data_dir=profile_dir,
        channel="chrome",
        headless=False,
        chromium_sandbox=True,
        accept_downloads=True,
        locale="en-US",
        ignore_default_args=["--enable-automation"],
        extra_http_headers={"Accept-Language": "en-US,en;q=0.9,ar;q=0.8"},
        viewport=vp,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
            "--lang=en-US",
            *hidden_args,
        ],
    )


def _goto(page: Any, url: str, timeout: int = 60000) -> None:
    for attempt in range(3):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            return
        except Exception as e:
            if "ERR_ABORTED" not in str(e) or attempt == 2:
                raise
            time.sleep(2.5)


def _save_debug_screenshot(page: Any, tag: str) -> str:
    out = os.path.join(get_debug_dir(), f"{tag}_{int(time.time())}.png")
    try:
        page.screenshot(path=out, full_page=False)
    except Exception:
        pass
    return out


def _detect_checkpoint_or_captcha(page: Any) -> Optional[str]:
    url = (page.url or "").lower()
    if any(k in url for k in ("/checkpoint", "/two_step_verification", "/recover", "captcha")):
        return f"Facebook security check/checkpoint detected at {page.url}"
    try:
        body_text = (page.inner_text("body") or "")[:2000].lower()
        if any(
            phrase in body_text
            for phrase in (
                "enter the characters you see",
                "security check",
                "confirm you're human",
                "two-factor authentication required",
                "we suspended your account",
            )
        ):
            return "Facebook security check or CAPTCHA challenge detected on page."
    except Exception:
        pass
    return None


def _is_logged_in(page: Any) -> bool:
    url = (page.url or "").lower()
    if any(k in url for k in ("/login", "/checkpoint", "/two_step_verification")):
        return False
    try:
        cookies = page.context.cookies("https://www.facebook.com")
        names = {c.get("name") for c in cookies}
        if "c_user" in names and "xs" in names:
            return True
    except Exception:
        pass
    try:
        has_nav = page.locator(
            'div[role="navigation"] a[aria-label*="Home" i], '
            'div[aria-label="Your profile"], '
            'svg[aria-label="Your profile"]'
        ).count() > 0
        if has_nav:
            return True
    except Exception:
        pass
    return False


def _dismiss_popups(page: Any) -> None:
    for sel in [
        'div[role="dialog"] div[aria-label="Close"]',
        'div[role="dialog"] button[aria-label="Close"]',
        'button:has-text("Allow all cookies")',
        'button:has-text("Decline optional cookies")',
        'div[aria-label="Close"][role="button"]',
    ]:
        try:
            el = page.locator(sel).first
            if el.is_visible(timeout=400):
                el.click(timeout=1200)
                time.sleep(0.4)
        except Exception:
            pass


def _download_image_in_context(page: Any, img_url: str, target_path: str) -> Optional[str]:
    if not img_url or img_url.startswith("data:image/svg"):
        return None
    try:
        resp = page.context.request.get(img_url, timeout=20000)
        if not resp.ok:
            return None
        data = resp.body()
        if len(data) < 1500:
            return None
        ct = (resp.headers.get("content-type") or "").lower()
        ext = ".jpg"
        if "png" in ct:
            ext = ".png"
        elif "webp" in ct:
            ext = ".webp"
        final = target_path if target_path.lower().endswith(ext) else os.path.splitext(target_path)[0] + ext
        os.makedirs(os.path.dirname(os.path.abspath(final)), exist_ok=True)
        with open(final, "wb") as f:
            f.write(data)
        return final
    except Exception:
        return None


def login_and_verify_fb_session(wait_seconds: int = 120) -> Dict[str, Any]:
    """Opens Facebook in a visible Chrome window so the user can sign in once."""
    from playwright.sync_api import sync_playwright

    wait_seconds = max(15, min(wait_seconds, 140))
    profile_dir = get_profile_dir()
    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=False)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.bring_to_front()
            except Exception:
                pass
            _goto(page, FB_HOME_URL)
            time.sleep(2.5)

            deadline = time.time() + wait_seconds
            while time.time() < deadline:
                if _is_logged_in(page):
                    time.sleep(2)
                    return {
                        "status": "signed_in",
                        "url": page.url,
                        "profile_dir": profile_dir,
                        "message": "Signed in to Facebook. Your session is saved in ~/.facebook-mcp/chrome-profile.",
                    }
                time.sleep(2)

            shot = _save_debug_screenshot(page, "fb_login_timeout")
            return {
                "status": "not_signed_in",
                "url": page.url,
                "profile_dir": profile_dir,
                "ui_screenshot": shot,
                "message": "Timed out waiting for Facebook sign-in. Sign in and try again.",
            }
        finally:
            context.close()


def inspect_fb_page(
    page_url: str,
    capture_screenshots: bool = True,
    include_about: bool = True,
) -> Dict[str, Any]:
    """Audits a Facebook Page and extracts brand info, contact details, followers, bio, media URLs, and screenshot."""
    from playwright.sync_api import sync_playwright

    url = _normalize_fb_url(page_url)
    slug = _page_slug_from_url(url)

    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=_want_hidden())
        try:
            page = context.pages[0] if context.pages else context.new_page()
            _goto(page, url)
            time.sleep(4)
            _dismiss_popups(page)

            chk = _detect_checkpoint_or_captcha(page)
            if chk:
                return {
                    "status": "checkpoint_required",
                    "url": page.url,
                    "ui_screenshot": _save_debug_screenshot(page, "checkpoint"),
                    "message": f"{chk} Complete verification manually via `fb_browser_login`.",
                }

            logged_in = _is_logged_in(page)
            data = page.evaluate(
                """() => {
                    const h1 = [...document.querySelectorAll('h1')].map(e => (e.innerText || '').trim()).filter(Boolean);
                    const metaDesc = document.querySelector('meta[name="description"]')?.getAttribute('content') || '';
                    const ogTitle = document.querySelector('meta[property="og:title"]')?.getAttribute('content') || '';
                    const ogImage = document.querySelector('meta[property="og:image"]')?.getAttribute('content') || '';

                    const bodyText = (document.body?.innerText || '');
                    const lines = bodyText.split(/\\n+/).map(l => l.trim()).filter(Boolean);

                    // Extract followers / likes hints
                    const followers = lines.filter(l => /(followers|likes|متابع|إعجاب)/i.test(l)).slice(0, 6);

                    // Extract contact patterns (emails, phones, external links)
                    const emails = [...new Set(bodyText.match(/[\\w.+-]+@[\\w.-]+\\.[a-zA-Z]{2,}/g) || [])].slice(0, 5);
                    const phones = [...new Set(bodyText.match(/(?:\\+?\\d[\\d\\s\\-().]{7,18}\\d)/g) || [])]
                        .map(p => p.trim())
                        .filter(p => p.replace(/\\D/g, '').length >= 8 && p.replace(/\\D/g, '').length <= 15)
                        .slice(0, 8);

                    const links = [...document.querySelectorAll('a[href]')]
                        .map(a => ({ text: (a.innerText || '').trim(), href: a.href }))
                        .filter(l => l.href && !l.href.includes('facebook.com/login') && !l.href.startsWith('javascript:'))
                        .filter(l => l.href.includes('l.facebook.com/l.php') || (!l.href.includes('facebook.com') && l.href.startsWith('http')))
                        .slice(0, 12);

                    // Cover & profile picture candidates
                    const imgs = [...document.querySelectorAll('img, image')]
                        .map(el => {
                            const src = el.getAttribute('src') || el.getAttribute('xlink:href') || '';
                            const r = el.getBoundingClientRect();
                            return { src, w: Math.round(r.width), h: Math.round(r.height), alt: el.getAttribute('alt') || '' };
                        })
                        .filter(i => i.src && i.src.startsWith('http') && i.w >= 60 && i.h >= 60);

                    const cover = imgs.find(i => i.w >= 500 && i.h >= 180) || null;
                    const profile = imgs.find(i => i.w >= 80 && i.w <= 260 && Math.abs(i.w - i.h) <= 25) || null;

                    return {
                        title: document.title,
                        final_url: location.href,
                        page_name: h1[h1.length - 1] || ogTitle || document.title,
                        meta_description: metaDesc,
                        og_image: ogImage,
                        followers_lines: followers,
                        emails,
                        phones,
                        external_links: links,
                        cover_image_url: cover ? cover.src : null,
                        profile_image_url: profile ? profile.src : (ogImage || null),
                        intro_excerpt: lines.slice(0, 60),
                    };
                }"""
            )

            screenshot_path: Optional[str] = None
            if capture_screenshots:
                screenshot_path = os.path.join(get_media_dir(), f"{slug}_page_{int(time.time())}.png")
                page.screenshot(path=screenshot_path, full_page=False)

            about_excerpt: List[str] = []
            if include_about:
                about_url = url.rstrip("/") + ("&sk=about" if "profile.php" in url else "/about")
                try:
                    _goto(page, about_url)
                    time.sleep(3)
                    _dismiss_popups(page)
                    about_excerpt = page.evaluate(
                        """() => (document.body?.innerText || '')
                            .split(/\\n+/).map(l => l.trim()).filter(Boolean).slice(0, 90)"""
                    )
                except Exception:
                    pass

            return {
                "status": "success",
                "logged_in": logged_in,
                "output_path": screenshot_path,
                **data,
                "about_lines": about_excerpt,
            }
        finally:
            context.close()


def get_fb_page_posts(
    page_url: str,
    max_posts: int = 10,
    scroll_rounds: int = 4,
) -> Dict[str, Any]:
    """Collects recent posts from a Facebook Page for content audit & copy analysis."""
    from playwright.sync_api import sync_playwright

    url = _normalize_fb_url(page_url)
    max_posts = max(1, min(max_posts, 25))
    scroll_rounds = max(1, min(scroll_rounds, 10))

    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=_want_hidden())
        try:
            page = context.pages[0] if context.pages else context.new_page()
            _goto(page, url)
            time.sleep(4)
            _dismiss_popups(page)

            chk = _detect_checkpoint_or_captcha(page)
            if chk:
                return {
                    "status": "checkpoint_required",
                    "url": page.url,
                    "ui_screenshot": _save_debug_screenshot(page, "posts_checkpoint"),
                    "message": f"{chk} Complete verification manually via `fb_browser_login`.",
                }

            for _ in range(scroll_rounds):
                page.mouse.wheel(0, 1400)
                time.sleep(2)
                # Expand "See more" buttons if visible
                try:
                    btns = page.locator('div[role="button"]:has-text("See more"), div[role="button"]:has-text("عرض المزيد")')
                    for i in range(min(btns.count(), 4)):
                        try:
                            if btns.nth(i).is_visible(timeout=200):
                                btns.nth(i).click(timeout=800)
                        except Exception:
                            pass
                except Exception:
                    pass

            posts = page.evaluate(
                """(limit) => {
                    const articles = [...document.querySelectorAll('div[role="article"]')];
                    const results = [];
                    const seen = new Set();
                    for (const art of articles) {
                        const raw = (art.innerText || '').trim();
                        if (raw.length < 20) continue;
                        const sig = raw.slice(0, 120);
                        if (seen.has(sig)) continue;
                        seen.add(sig);

                        const imgs = [...art.querySelectorAll('img')]
                            .filter(i => i.naturalWidth >= 180 && i.naturalHeight >= 120)
                            .map(i => i.src)
                            .filter(s => s && s.startsWith('http'));

                        const postLinks = [...art.querySelectorAll('a[href*="/posts/"], a[href*="/photos/"], a[href*="/videos/"], a[href*="permalink"], a[href*="/reel/"]')]
                            .map(a => a.href)
                            .filter(Boolean);

                        results.push({
                            text: raw.slice(0, 1500),
                            permalink: postLinks[0] || null,
                            image_urls: [...new Set(imgs)].slice(0, 6),
                        });
                        if (results.length >= limit) break;
                    }
                    return results;
                }""",
                max_posts,
            )

            return {
                "status": "success",
                "url": page.url,
                "logged_in": _is_logged_in(page),
                "count": len(posts),
                "posts": posts,
            }
        finally:
            context.close()


def download_fb_page_assets(
    page_url: str,
    max_post_images: int = 6,
    output_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Downloads a Facebook Page's logo/profile photo, cover photo, and recent post images locally."""
    from playwright.sync_api import sync_playwright

    url = _normalize_fb_url(page_url)
    slug = _page_slug_from_url(url)
    target_dir = output_dir or os.path.join(get_media_dir(), slug)
    os.makedirs(target_dir, exist_ok=True)
    max_post_images = max(0, min(max_post_images, 20))

    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=_want_hidden())
        try:
            page = context.pages[0] if context.pages else context.new_page()
            _goto(page, url)
            time.sleep(4)
            _dismiss_popups(page)

            chk = _detect_checkpoint_or_captcha(page)
            if chk:
                return {
                    "status": "checkpoint_required",
                    "url": page.url,
                    "ui_screenshot": _save_debug_screenshot(page, "assets_checkpoint"),
                    "message": f"{chk} Complete verification manually via `fb_browser_login`.",
                }

            for _ in range(3):
                page.mouse.wheel(0, 1200)
                time.sleep(1.5)

            urls = page.evaluate(
                """() => {
                    const ogImage = document.querySelector('meta[property="og:image"]')?.getAttribute('content') || null;
                    const allImgs = [...document.querySelectorAll('img, image')].map(el => {
                        const src = el.getAttribute('src') || el.getAttribute('xlink:href') || '';
                        const r = el.getBoundingClientRect();
                        return {
                            src,
                            w: Math.round(r.width),
                            h: Math.round(r.height),
                            nw: el.naturalWidth || 0,
                            nh: el.naturalHeight || 0,
                            inArticle: !!el.closest('div[role="article"]'),
                        };
                    }).filter(i => i.src && i.src.startsWith('http'));

                    const cover = allImgs.find(i => !i.inArticle && i.w >= 500 && i.h >= 160)?.src || null;
                    const profile = allImgs.find(i => !i.inArticle && i.w >= 80 && i.w <= 260 && Math.abs(i.w - i.h) <= 25)?.src || ogImage;
                    const postImgs = [...new Set(
                        allImgs.filter(i => i.inArticle && (i.nw >= 240 || i.w >= 240)).map(i => i.src)
                    )];
                    return { profile, cover, postImgs };
                }"""
            )

            saved: Dict[str, Any] = {"output_dir": target_dir, "profile_path": None, "cover_path": None, "post_images": []}

            if urls.get("profile"):
                saved["profile_path"] = _download_image_in_context(
                    page, urls["profile"], os.path.join(target_dir, "profile_logo.jpg")
                )
            if urls.get("cover"):
                saved["cover_path"] = _download_image_in_context(
                    page, urls["cover"], os.path.join(target_dir, "cover_banner.jpg")
                )
            for idx, img_u in enumerate((urls.get("postImgs") or [])[:max_post_images], start=1):
                p_saved = _download_image_in_context(
                    page, img_u, os.path.join(target_dir, f"post_{idx:02d}.jpg")
                )
                if p_saved:
                    saved["post_images"].append(p_saved)

            return {"status": "success", "url": page.url, **saved}
        finally:
            context.close()


def capture_fb_screenshot(
    url: str,
    full_page: bool = False,
    mobile_viewport: bool = False,
    output_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Captures a clean desktop or mobile screenshot of a Facebook Page or post."""
    from playwright.sync_api import sync_playwright

    target_url = _normalize_fb_url(url)
    slug = _page_slug_from_url(target_url)
    vp = {"width": 430, "height": 932} if mobile_viewport else {"width": 1440, "height": 900}
    out = output_path or os.path.join(
        get_media_dir(), f"{slug}_{'mobile' if mobile_viewport else 'desktop'}_{uuid.uuid4().hex[:6]}.png"
    )
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=_want_hidden(), viewport=vp)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            _goto(page, target_url)
            time.sleep(4)
            _dismiss_popups(page)
            page.screenshot(path=out, full_page=full_page)
            return {
                "status": "success",
                "url": page.url,
                "logged_in": _is_logged_in(page),
                "viewport": vp,
                "output_path": out,
                "size_bytes": os.path.getsize(out),
            }
        finally:
            context.close()


def search_fb_pages(query: str, max_results: int = 10) -> Dict[str, Any]:
    """Read-only search for Facebook Pages matching a keyword or brand name."""
    from playwright.sync_api import sync_playwright

    q = urllib.parse.quote(query.strip())
    search_url = f"https://www.facebook.com/search/pages/?q={q}"
    max_results = max(1, min(max_results, 20))

    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=_want_hidden())
        try:
            page = context.pages[0] if context.pages else context.new_page()
            _goto(page, search_url)
            time.sleep(4)
            _dismiss_popups(page)

            if not _is_logged_in(page):
                return {
                    "status": "login_required",
                    "ui_screenshot": _save_debug_screenshot(page, "search_login_required"),
                    "message": "Facebook search requires sign-in. Run `fb_browser_login` once first.",
                }

            chk = _detect_checkpoint_or_captcha(page)
            if chk:
                return {
                    "status": "checkpoint_required",
                    "url": page.url,
                    "ui_screenshot": _save_debug_screenshot(page, "search_checkpoint"),
                    "message": chk,
                }

            page.mouse.wheel(0, 1000)
            time.sleep(2)

            items = page.evaluate(
                """(limit) => {
                    const cards = [...document.querySelectorAll('div[role="article"], div[role="listitem"]')];
                    const out = [];
                    const seen = new Set();
                    for (const c of cards) {
                        const a = c.querySelector('a[href*="facebook.com/"]');
                        if (!a) continue;
                        const href = a.href.split('?')[0];
                        if (seen.has(href) || href.includes('/search/')) continue;
                        seen.add(href);
                        const lines = (c.innerText || '').split(/\\n+/).map(s => s.trim()).filter(Boolean);
                        out.push({
                            name: lines[0] || (a.innerText || '').trim(),
                            url: href,
                            summary: lines.slice(1, 4).join(' · '),
                        });
                        if (out.length >= limit) break;
                    }
                    return out;
                }""",
                max_results,
            )
            return {"status": "success", "query": query, "count": len(items), "pages": items}
        finally:
            context.close()


def inspect_fb_ui(url: str = FB_HOME_URL, show_browser: bool = False) -> Dict[str, Any]:
    """Diagnostic tool: captures screenshot and login/checkpoint status for any Facebook URL."""
    from playwright.sync_api import sync_playwright

    target = _normalize_fb_url(url)
    with sync_playwright() as p:
        context = _launch_persistent_context(p, hidden=not show_browser)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            _goto(page, target)
            time.sleep(3.5)
            shot = _save_debug_screenshot(page, "fb_inspect")
            return {
                "status": "ok",
                "logged_in": _is_logged_in(page),
                "checkpoint": _detect_checkpoint_or_captcha(page),
                "title": page.title(),
                "url": page.url,
                "ui_screenshot": shot,
            }
        finally:
            context.close()
