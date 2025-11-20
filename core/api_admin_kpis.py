# core/api_admin_kpis.py
from django.utils import timezone
from django.db.models import Sum, Count, Q
from django.http import JsonResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAdminUser
from django.db.models.functions import TruncMonth
from datetime import datetime
from dateutil.relativedelta import relativedelta
from django.core.cache import cache

from core.models import User, Game, Transaction, Leaderboard, Winner  # adjust imports if different

# 🔥 GAME ALIAS MAP — same used everywhere
GAME_ALIASES = {
    "naijaiq": "NAIJAIQ",
    "goal fest": "GoalFest",
    "goalfest": "GoalFest",
    "skillup": "SKILLUP NAIJA",
    "skillup naija": "SKILLUP NAIJA",
}

def get_datetime_field(model_cls, candidates=("created_at", "date_joined", "registered_at")):
    """
    Return the first candidate datetime field name that exists on the model class.
    """
    for f in candidates:
        if hasattr(model_cls, f):
            return f
    return None


def last_n_months_labels(n=6, fmt="%b"):
    """
    Return list of month-start datetimes for last n months (oldest -> newest),
    and formatted labels like ['Jun','Jul',...]
    """
    today = timezone.now().date().replace(day=1)
    months = []
    for i in range(n-1, -1, -1):
        m = today - relativedelta(months=i)
        months.append(m)
    labels = [m.strftime(fmt) for m in months]
    return months, labels


# core/api_admin_kpis.py

from django.utils import timezone
from django.db.models import Sum
from django.http import JsonResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAdminUser
from django.core.cache import cache
from core.models import User, Game, Transaction, Leaderboard, Winner

# 🔥 Alias mapping (same everywhere)
GAME_ALIASES = {
    "naijaiq": "NAIJAIQ",
    "skillup": "SKILLUP NAIJA",
    "skillup naija": "SKILLUP NAIJA",
    "goalfest": "GoalFest",
    "goal fest": "GoalFest",
}


class AdminKPIsView(APIView):
    """
    GET /api/admin-kpis/
    GET /api/admin-kpis/?game=<id|name|alias>

    Multi-tenant KPI endpoint with caching.
    """

    permission_classes = (IsAdminUser,)

    def resolve_game(self, value):
        """Resolve ?game= parameter safely."""
        if not value:
            return None

        raw = value.lower().strip()
        mapped = GAME_ALIASES.get(raw, value)

        # Filter by ID if numeric
        if mapped.isdigit():
            return Game.objects.filter(id=int(mapped)).first()

        return Game.objects.filter(name__iexact=mapped).first()

    def get(self, request):
        # ----------------------------
        # 1. Resolve game selection
        # ----------------------------
        game_param = request.query_params.get("game")
        game = self.resolve_game(game_param)

        # ----------------------------
        # 2. Caching key
        # ----------------------------
        cache_key = f"admin_kpis_{game.id if game else 'all'}"

        cached = cache.get(cache_key)
        if cached:
            return JsonResponse(cached, safe=True)

        # ----------------------------
        # 3. Build querysets
        # ----------------------------
        users_qs = User.objects.all()
        tx_qs = Transaction.objects.all()
        lb_qs = Leaderboard.objects.all()
        winners_qs = Winner.objects.all()
        games_qs = Game.objects.all()

        if game:
            # Filter users by current_game field (your model)
            if hasattr(User, "current_game"):
                users_qs = users_qs.filter(current_game=game)
            elif hasattr(User, "game"):
                users_qs = users_qs.filter(game=game)

            tx_qs = tx_qs.filter(game__iexact=game.name)
            lb_qs = lb_qs.filter(game=game)
            winners_qs = winners_qs.filter(game=game)
            games_qs = Game.objects.filter(id=game.id)

        # ----------------------------
        # 4. Compute KPIs
        # ----------------------------
        total_users = users_qs.count()

        wallet_sum = users_qs.aggregate(sum=Sum("wallet_points"))["sum"] or 0

        total_transactions = tx_qs.count()

        # daily signups
        today = timezone.now().date()
        if hasattr(User, "date_joined"):
            daily_signups = users_qs.filter(date_joined__date=today).count()
        else:
            daily_signups = 0

        # per-game user distribution (for charts)
        per_game = []
        for g in games_qs:
            count = (
                User.objects.filter(current_game=g).count()
                if hasattr(User, "current_game")
                else User.objects.filter(game=g).count()
            )
            per_game.append({
                "id": g.id,
                "name": g.name,
                "users": count,
            })

        # recent winners
        recent_winners = list(
            winners_qs.order_by("-created_at")[:5].values(
                "user__username", "game__name", "points",
                "reward_type", "reward_status", "created_at"
            )
        )

        # ----------------------------
        # 5. Prepare response object
        # ----------------------------
        data = {
            "total_users": total_users,
            "wallet_sum": wallet_sum,
            "daily_signups": daily_signups,
            "total_transactions": total_transactions,
            "per_game": per_game,
            "recent_winners": recent_winners,
        }

        # ----------------------------
        # 6. Cache result for 5 minutes
        # ----------------------------
        cache.set(cache_key, data, timeout=300)

        return JsonResponse(data, safe=True)