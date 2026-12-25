from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


class Guard:
    def __init__(self, get_response):
        self.next = get_response

    def __call__(self, r):
        admin = r.path.startswith("/admin")
        # Staff-only dashboard links use Django's admin_view login redirect.
        dashboard = r.method in ("GET", "HEAD") and r.path.rstrip("/") in (
            "/admin/assistant",
            "/admin/report",
            "/admin/radar/affiliate",
        )
        if (
            admin
            and not dashboard
            and not r.user.is_staff
            and r.path.rstrip("/") != "/admin/login"
            and r.path != "/admin/"
        ):
            return HttpResponse(status=403)
        login = r.path.rstrip("/") == "/admin/login" and r.method == "POST"
        if login or r.path.startswith(("/api/", "/go/")):
            key = (
                str(login)
                + (r.headers.get("X-Real-IP") if settings.PROD else r.META.get("REMOTE_ADDR"))
                if not settings.PROD or r.headers.get("X-Real-IP")
                else "proxy"
            )
            cache.add(key, 0, 300 if login else 60)
            if cache.incr(key) > (8 if login else 120):
                return JsonResponse({"error": "rate_limit"}, status=429)
        response = self.next(r)
        if admin or r.path.startswith(("/api/", "/go/")):
            response["X-Robots-Tag"] = "noindex"
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response
