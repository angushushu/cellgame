"""Shared code: data model, protocol, arbiter, tick utilities."""

# Browser map renderer scripts served by both web pages: URL path -> file in shared/.
RENDERER_SCRIPTS = {"/world-view.js": "world_view.js", "/world-view-models.js": "world_view_models.js",
                    "/world-view-25d.js": "world_view_25d.js", "/gl-meshes.js": "gl_meshes.js",
                    "/gl-sculpt.js": "gl_sculpt.js", "/gl-animals.js": "gl_animals.js",
                    "/gl-leaves.js": "gl_leaves.js", "/gl-nature.js": "gl_nature.js",
                    "/gl-shaders.js": "gl_shaders.js", "/gl-terrain.js": "gl_terrain.js", "/gl-scene.js": "gl_scene.js",
                    "/gl-renderer.js": "gl_renderer.js", "/world-view-3d.js": "world_view_3d.js"}

# Every shared web asset served by both web pages: URL path -> (file in shared/, content type).
WEB_ASSETS = {path: (name, "text/javascript; charset=utf-8") for path, name in RENDERER_SCRIPTS.items()}
WEB_ASSETS["/theme.js"] = ("theme.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/leaderboard.js"] = ("leaderboard.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/map-overlay.js"] = ("map_overlay.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/first-steps.js"] = ("first_steps.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/command.js"] = ("command.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/flow-model.js"] = ("flow_model.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/flow-editor.js"] = ("flow_editor.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/macro-editor.js"] = ("macro_editor.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/species-editor.js"] = ("species_editor.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/compact-entropy.js"] = ("compact_entropy.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/compact-map.js"] = ("compact_map.js", "text/javascript; charset=utf-8")
WEB_ASSETS["/ui.css"] = ("ui.css", "text/css; charset=utf-8")
