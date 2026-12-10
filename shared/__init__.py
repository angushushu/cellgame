"""Shared code: data model, protocol, arbiter, tick utilities."""

# Browser map renderer scripts served by both web pages: URL path -> file in shared/.
RENDERER_SCRIPTS = {"/world-view.js": "world_view.js", "/world-view-pixels.js": "world_view_pixels.js",
                    "/world-view-25d.js": "world_view_25d.js"}

# Every shared web asset served by both web pages: URL path -> (file in shared/, content type).
WEB_ASSETS = {path: (name, "text/javascript; charset=utf-8") for path, name in RENDERER_SCRIPTS.items()}
WEB_ASSETS["/ui.css"] = ("ui.css", "text/css; charset=utf-8")
