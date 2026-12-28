from __future__ import annotations
from fastapi.middleware.cors import CORSMiddleware
import os
from .cors_policy import parse_and_validate_origins
from .preview_runtime import preview_frame_source

def configure_web_security(app,*,raw_origins:str,production:bool)->list[str]:
    origins=parse_and_validate_origins(raw_origins,production=production)
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_credentials=True,
                       allow_methods=['GET','POST','PUT','PATCH','DELETE','OPTIONS'],
                       allow_headers=['Authorization','Content-Type','Idempotency-Key'],
                       expose_headers=['X-Request-ID'],max_age=600)
    @app.middleware('http')
    async def security_headers(request,call_next):
        response=await call_next(request)
        response.headers.setdefault('X-Content-Type-Options','nosniff')
        response.headers.setdefault('X-Frame-Options','DENY')
        response.headers.setdefault('Referrer-Policy','no-referrer')
        # the chat page alone may ask for the microphone (speaking instead of typing, the owner 2026-12-23); every other
        # route gets the closed default below, and camera and geolocation are closed everywhere
        if request.url.path == '/':
            response.headers.setdefault('Permissions-Policy','camera=(), microphone=(self), geolocation=()')
        response.headers.setdefault('Permissions-Policy','camera=(), microphone=(), geolocation=()')
        # M5-UX01: the creator workspace embeds running previews; only the
        # configured preview wildcard host may be framed.
        frame = preview_frame_source(os.getenv('PREVIEW_DOMAIN_TEMPLATE'))
        # img-src blob:/data: -- the workspace previews an image (and draws on a
        # screenshot) locally before it is uploaded. images.unsplash.com: the photo picker's thumbnails in the chat
        # (2026-11-30), images only: no script, style, frame or connection to that host.
        csp = ("default-src 'self'; style-src 'self' https://fonts.googleapis.com; "
               "font-src 'self' https://fonts.gstatic.com; "
               "img-src 'self' blob: data: https://images.unsplash.com; object-src 'none'; base-uri 'self'; "
               "frame-ancestors 'none'; form-action 'self'")
        # The owner's button (omni_prod/owner_entry.py): the new tab inherits this page's policy and posts the one-time ticket
        # to the preview host. Only the workspace page, only while the flag is on; off, the policy is what it was.
        if frame and request.url.path == '/' and os.getenv('OMNI_OWNER_ACCESS', '').strip().lower() in ('owner', 'on'):
            csp = csp.replace("form-action 'self'", f"form-action 'self' {frame}")
        if frame:
            csp += f"; frame-src 'self' {frame}"
        response.headers.setdefault('Content-Security-Policy', csp)
        response.headers.setdefault('Cross-Origin-Opener-Policy','same-origin')
        response.headers.setdefault('Cross-Origin-Resource-Policy','same-origin')
        if production:
            response.headers.setdefault('Strict-Transport-Security','max-age=31536000; includeSubDomains')
        return response
    return origins
