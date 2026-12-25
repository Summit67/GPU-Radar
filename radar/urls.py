from django.contrib import admin
from django.urls import path, re_path

from radar import views as v
from radar.admin import assistant_stats, dashboard
from radar.assistant.chat import chat

urlpatterns = [
    path("", v.home),
    path("admin/assistant/", admin.site.admin_view(assistant_stats)),
    path("admin/report/", admin.site.admin_view(dashboard)),
    path("admin/", admin.site.urls),
    path("go/<slug:slug>", v.go),
    path("health/", v.health),
    path("robots.txt", v.robots),
    path("sitemap.xml", v.sitemap),
    path("api/chat", chat),
    path("api/<path:key>", v.api),
    re_path(r"^(?P<lang>ru|en)(?:/(?P<page>[a-z-]+)(?:/(?P<slug>[a-zA-Z0-9_-]+))?)?/?$", v.page),
]
handler404 = "radar.views.missing"
handler500 = "radar.views.failure"
