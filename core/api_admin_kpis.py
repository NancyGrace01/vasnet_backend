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


class AdminKPIsView(APIView):
    permission_classes = (IsAdminUser,)

    def get(self, request):
        # --------------------------
        # CACHE KEY
        # --------------------------
        game_param = request.query_params.get("game", "").strip()

        cache_key = f"admin_kpis::{game_param}"
        cached_data = cache.get(cache_key)

        if cached_data:
            return JsonResponse(cached_data, safe=True)

        # --------------------------
        # ORIGINAL LOGIC CONTINUES
        # --------------------------
        game = None
        if game_param:
            try:
                game = Game.objects.filter(id=int(game_param)).first()
            except Exception:
                game = (
                    Game.objects.filter(name__iexact=game_param).first()
                    or Game.objects.filter(domain__iexact=game_param).first()
                )

        users_qs = User.objects.all()
        transactions_qs = Transaction.objects.all()
        leaderboards_qs = Leaderboard.objects.all()
        winners_qs = Winner.objects.all()
        games_qs = Game.objects.all()

        if game:
            if hasattr(User, 'current_game'):
                users_qs = users_qs.filter(current_game=game)
            elif hasattr(User, 'game'):
                users_qs = users_qs.filter(game=game)

            if hasattr(Transaction, 'game') and (
                Transaction._meta.get_field('game').get_internal_type()
                in ("CharField", "TextField")
            ):
                transactions_qs = transactions_qs.filter(game=game.name)
            else:
                transactions_qs = transactions_qs.filter(game=game)

            leaderboards_qs = leaderboards_qs.filter(game=game)
            winners_qs = winners_qs.filter(game=game)
            games_qs = games_qs.filter(id=game.id)

        total_users = users_qs.count()
        wallet_sum = users_qs.aggregate(sum=Sum('wallet_points'))['sum'] or 0
        total_transactions = transactions_qs.count()

        seven_days_ago = timezone.now() - timezone.timedelta(days=7)
        active_players_7d = (
            transactions_qs.filter(created_at__gte=seven_days_ago)
            .values("user")
            .distinct()
            .count()
        )

        # Daily signups
        daily_signups = 0
        user_date_field = get_datetime_field(User)
        if user_date_field:
            daily_signups = users_qs.filter(
                **{f"{user_date_field}__date": timezone.now().date()}
            ).count()

        # Users per game
        per_game = []
        if not game:
            for g in games_qs:
                if hasattr(User, 'current_game'):
                    count = User.objects.filter(current_game=g).count()
                elif hasattr(User, 'game'):
                    count = User.objects.filter(game=g).count()
                else:
                    count = 0
                per_game.append({
                    "id": g.id,
                    "name": g.name,
                    "domain": getattr(g, "domain", None),
                    "users": count,
                })
        else:
            per_game.append({"id": game.id, "name": game.name, "users": total_users})

        recent_winners = (
            winners_qs.order_by("-created_at")[:5].values(
                "user__username",
                "game",
                "points",
                "reward_type",
                "reward_status",
                "created_at",
            )
        )

        # --------------------------
        # MONTHLY STATS
        # --------------------------
        N_MONTHS = 6
        months_dt, months_labels = last_n_months_labels(N_MONTHS)

        # Monthly Users
        monthly_users_map = {label: 0 for label in months_labels}
        if user_date_field:
            rows = (
                users_qs.annotate(month=TruncMonth(user_date_field))
                .values("month")
                .annotate(users=Count("id"))
                .order_by("month")
            )
            for r in rows:
                if r["month"]:
                    lbl = r["month"].strftime("%b")
                    if lbl in monthly_users_map:
                        monthly_users_map[lbl] = r["users"]

        monthly_users = [
            {"month": label, "users": monthly_users_map[label]}
            for label in months_labels
        ]

        # Monthly Transactions
        tx_date_field = get_datetime_field(Transaction)
        monthly_tx_map = {label: 0 for label in months_labels}
        if tx_date_field:
            rows = (
                transactions_qs.annotate(month=TruncMonth(tx_date_field))
                .values("month")
                .annotate(transactions=Count("id"))
                .order_by("month")
            )
            for r in rows:
                if r["month"]:
                    lbl = r["month"].strftime("%b")
                    if lbl in monthly_tx_map:
                        monthly_tx_map[lbl] = r["transactions"]

        monthly_transactions = [
            {"month": label, "transactions": monthly_tx_map[label]}
            for label in months_labels
        ]

        # --------------------------
        # FINAL RESPONSE (CACHED)
        # --------------------------
        data = {
            "total_users": total_users,
            "wallet_sum": wallet_sum,
            "daily_signups": daily_signups,
            "total_transactions": total_transactions,
            "active_players_7d": active_players_7d,
            "per_game": per_game,
            "recent_winners": list(recent_winners),
            "monthly_users": monthly_users,
            "monthly_transactions": monthly_transactions,
        }

        # Store for 3 minutes
        cache.set(cache_key, data, timeout=180)

        return JsonResponse(data, safe=True)

