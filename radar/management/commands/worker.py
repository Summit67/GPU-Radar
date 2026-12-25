import time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils.timezone import now

from radar.integrations.services import schedule
from radar.models import ChatTurn, Click, SyncRun


class Command(BaseCommand):
    def handle(self, **kw):
        while True:
            close_old_connections()
            schedule()
            for model in (Click, SyncRun):
                model.objects.filter(time__lt=now() - timedelta(days=settings.RETENTION)).delete()
            ChatTurn.objects.filter(
                time__lt=now() - timedelta(days=max(32, settings.RETENTION))
            ).delete()
            time.sleep(60)
