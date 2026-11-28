# Facebook MCP Server (`facebook-mcp`)

[![facebook-mcp MCP server](https://glama.ai/mcp/servers/bostudioserv-alt/facebook-mcp/badges/score.svg)](https://glama.ai/mcp/servers/bostudioserv-alt/facebook-mcp) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Model Context Protocol (MCP) server for **Facebook Page Auditing, Brand Asset Harvesting, Screenshots, and Official Meta Graph API Publishing** for **Claude Code** and **Claude Desktop**.

> **Account Safety First:** Browser inspection tools are strictly read-only and never bypass CAPTCHAs or security checkpoints. Publishing and scheduling use the **Official Meta Graph API** (`fb_api_*`) with `dry_run=True` enabled by default.

## Tools (11)

| Tool | Mode | What it does |
| :--- | :--- | :--- |
| `fb_browser_login` | Browser | Opens Facebook once in a dedicated local Chrome profile (`~/.facebook-mcp/chrome-profile`). |
| `fb_inspect_page` | Browser | Full read-only Page audit: name, followers, bio, links, logo/cover URLs, About tab & desktop screenshot. |
| `fb_get_page_posts` | Browser | Extracts latest posts (copy, permalinks, image URLs) for brand voice & competitive research. |
| `fb_download_page_assets` | Browser | Downloads profile logo, cover banner, and recent post assets locally. |
| `fb_capture_screenshot` | Browser | Captures desktop (1440×900) or mobile (430×932) screenshots and returns them inline. |
| `fb_search_pages` | Browser | Read-only search for Facebook Pages by brand/keyword. |
| `fb_api_list_my_pages` | Graph API | Lists managed Facebook Pages via `META_ACCESS_TOKEN`. |
| `fb_api_get_page_insights` | Graph API | Fetches official Page metadata, recent posts, and Insights metrics. |
| `fb_api_publish_post` | Graph API | Previews (`dry_run=True` default) or publishes/schedules text, photo, or link posts. |
| `fb_show_latest` | Local | Shows the most recently saved screenshot or asset. |
| `fb_inspect_ui` | Browser | Diagnostic login/checkpoint check + screenshot. |

## Install

### Claude Code
```bash
claude mcp add facebook -- uvx --from git+https://github.com/bostudioserv-alt/facebook-mcp facebook-mcp
```

### Claude Desktop
```json
{
  "mcpServers": {
    "facebook": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/bostudioserv-alt/facebook-mcp", "facebook-mcp"]
    }
  }
}
```

## License
MIT
