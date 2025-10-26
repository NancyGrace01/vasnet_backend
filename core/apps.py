from django.apps import AppConfig
from django.core.management import call_command
import os
import threading
import time


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        """
        Auto-load db.json seed only on Render, after migrations.
        """
        def load_seed_data():
            time.sleep(5)  # wait 5 seconds to ensure DB is ready
            try:
                if os.environ.get("RENDER") == "true":
                    from core.models import Game
                    if Game.objects.count() == 0:
                        print("🌱 Loading seed data from db.json...")
                        call_command('loaddata', os.path.join(os.getcwd(), 'db.json'))
                        print("✅ Seed data successfully loaded!")
                    else:
                        print("ℹ️ Seed data already present. Skipping.")
            except Exception as e:
                print(f"⚠️ Seed load skipped or failed: {e}")

        threading.Thread(target=load_seed_data).start()
