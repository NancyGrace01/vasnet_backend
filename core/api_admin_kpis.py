# core/api_admin_kpis.py
from django.utils import timezone
from django.db.models import Sum, Count
from django.http import JsonResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAdminUser
from core.models import User, Game, Transaction, Leaderboard, Winner  # adjust imports if different

class AdminKPIsView(APIView):
    """
    GET /api/admin-kpis/                      -> global KPIs + per-game breakdown
    GET /api/admin-kpis/?game=<id_or_slug>    -> KPIs restricted to one game
    Protected: IsAdminUser (requires TokenAuth)
    """
    permission_classes = (IsAdminUser,)

    def get_date_field_filter(self, qs, field_names, days=1):
        """
        Helper to filter by a date field if present on model.
        field_names: list of candidate datetime/date field names to check.
        returns filtered queryset if a matching field exists, else original qs.
        """
        for f in field_names:
            if hasattr(qs.model, f):
                today = timezone.now().date()
                kwargs = {f"{f}__date": today}
                return qs.filter(**kwargs)
        return qs.none()

    def get(self, request):
        # optional game filter
        game_param = request.query_params.get("game")
        game = None
        if game_param:
            # try find by numeric id first
            try:
                game = Game.objects.filter(id=int(game_param)).first()
            except Exception:
                game = Game.objects.filter(name__iexact=game_param).first() or Game.objects.filter(domain__iexact=game_param).first()

        users_qs = User.objects.all()
        transactions_qs = Transaction.objects.all()
        leaderboards_qs = Leaderboard.objects.all()
        winners_qs = Winner.objects.all()
        games_qs = Game.objects.all()

        if game:
            users_qs = users_qs.filter(current_game=game) if hasattr(User, 'current_game') else users_qs.filter(game=game) if hasattr(User, 'game') else users_qs
            transactions_qs = transactions_qs.filter(game=game)
            leaderboards_qs = leaderboards_qs.filter(game=game)
            winners_qs = winners_qs.filter(game=game)
            games_qs = Game.objects.filter(id=game.id)

        # Total users
        total_users = users_qs.count()

        # Wallet sum (fallback if field missing returns 0)
        wallet_sum = users_qs.aggregate(sum=Sum('wallet_points'))['sum'] or 0

        # Total transactions
        total_transactions = transactions_qs.count()

        # Active players (unique users with transactions in last 7 days)
        seven_days_ago = timezone.now() - timezone.timedelta(days=7)
        active_players_7d = transactions_qs.filter(created_at__gte=seven_days_ago).values('user').distinct().count()

        # Daily signups - try common fields: 'date_joined', 'created_at', 'registered_at'
        daily_signups = 0
        for field in ('date_joined', 'created_at', 'registered_at'):
            if hasattr(User, field):
                daily_signups = users_qs.filter(**{f"{field}__date": timezone.now().date()}).count()
                break

        # Users per game breakdown (global view)
        per_game = []
        if not game:
            for g in games_qs:
                user_count = User.objects.filter(current_game=g).count() if hasattr(User, 'current_game') else User.objects.filter(game=g).count() if hasattr(User, 'game') else 0
                per_game.append({
                    "id": g.id,
                    "name": g.name,
                    "domain": getattr(g, 'domain', None),
                    "users": user_count
                })
        else:
            per_game.append({"id": game.id, "name": game.name, "users": total_users})

        # Recent winners (last 5)
        recent_winners = winners_qs.order_by('-created_at')[:5].values('user__username', 'game__name', 'points', 'reward_type', 'reward_status', 'created_at')

        data = {
            "total_users": total_users,
            "wallet_sum": wallet_sum,
            "daily_signups": daily_signups,
            "total_transactions": total_transactions,
            "active_players_7d": active_players_7d,
            "per_game": per_game,
            "recent_winners": list(recent_winners),
        }

        return JsonResponse(data, safe=True)
