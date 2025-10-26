from django.apps import AppConfig
from django.core.management import call_command
import os


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        """
        Automatically load seed data (db.json) if running on Render and the DB is empty.
        This runs once during startup and only if Game table has no data.
        """
        try:
            # Only attempt auto-load on Render deployment
            if os.environ.get("RENDER") == "true":
                from core.models import Game
                if Game.objects.count() == 0:
                    print("🌱 Loading initial seed data from db.json ...")
                    call_command('loaddata', 'db.json')
                    print("✅ Seed data successfully loaded!")
        except Exception as e:
            print(f"⚠️ Seed data load skipped or failed: {e}")
