from django.core.management.base import BaseCommand
from core.models import Leaderboard, Winner
from django.utils import timezone

class Command(BaseCommand):
    help = 'Archives top players and resets leaderboards'

    def handle(self, *args, **kwargs):
        now = timezone.now()
        week_num = now.isocalendar()[1]
        month_num = now.month

        # Pick top 10 players overall before wiping
        top_players = Leaderboard.objects.order_by('-points')[:10]
        for lb in top_players:
            reward_type = 'Monthly' if week_num in [4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52] else 'Weekly'
            Winner.objects.create(
                user=lb.user,
                game=lb.game,
                points=lb.points,
                reward_type=reward_type
            )

        count = top_players.count()
        Leaderboard.objects.all().delete()
        self.stdout.write(self.style.SUCCESS(
            f'🏆 {count} winners archived and leaderboard reset successfully!'
        ))
