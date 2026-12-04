"""Logo design for the Brand & Design Director (agent_catalog 'brand_design_director'; owner decision 2026-11-30).

Cheap sketches first, finalise only the logo the customer chooses:
  sketcher.SketchSession   3 cheap symbol sketches (flux-schnell by default), capped, ledgered; the image model never
                           sees Hebrew (guard.py)
  compose                  symbol + the business name set from a real Hebrew font as outlines; the chat's pick grid
  trace / kit.finalize     only the chosen sketch is vectorised locally (vtracer, MIT), measured against a criterion,
                           with a paid vector fallback that is recorded loudly
  kit.from_upload          an uploaded logo wins: used as it is, palette and kit from its pixels
  palette                  the logo's colours become the site's design tokens (the real g_apple contract)
"""
