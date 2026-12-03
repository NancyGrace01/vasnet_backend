# core/api_admin_kpis.py
from django.utils import timezone
from django.db.models import Sum, Count, Q
from django.http import JsonResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAdminUser, AllowAny
from django.db.models.functions import TruncMonth
from datetime import datetime
from dateutil.relativedelta import relativedelta
from django.core.cache import cache
from rest_framework.response import Response
from rest_framework.decorators import permission_classes
from core.models import *
from rest_framework import status, permissions
from .models import *

# GAME ALIAS MAP — same used everywhere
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
    from datetime import timezone as dt_timezone, timedelta as dt_timedelta
    WAT = dt_timezone(dt_timedelta(hours=1))
    today = timezone.now().astimezone(WAT).date().replace(day=1)
    months = []
    for i in range(n-1, -1, -1):
        m = today - relativedelta(months=i)
        months.append(m)
    labels = [m.strftime(fmt) for m in months]
    return months, labels


@permission_classes([AllowAny])
class AdminKPIsView(APIView):

    def get(self, request):
        game_param = request.query_params.get("game")

        # Base querysets
        users = User.objects.all()
        tx = Transaction.objects.all()

        # ----------------------------
        # GAME FILTER (single source of truth)
        # ----------------------------
        if game_param:
            raw = str(game_param).strip().lower()
            game_name = GAME_ALIASES.get(raw, game_param)

            # By ID
            if str(game_name).isdigit():
                users = users.filter(current_game_id=int(game_name))
                tx = tx.filter(user__current_game_id=int(game_name))

            # By name
            else:
                users = users.filter(current_game__name__iexact=game_name)
                tx = tx.filter(user__current_game__name__iexact=game_name)

        # ----------------------------
        # METRICS
        # ----------------------------
        from datetime import timezone as dt_timezone, timedelta as dt_timedelta
        WAT = dt_timezone(dt_timedelta(hours=1))
        now = timezone.now()
        today = now.astimezone(WAT).date()
        month_start = today.replace(day=1)

        total_users = users.count()

        # Total revenue = sum of all subscription amounts paid
        from core.models import Subscription
        subs = Subscription.objects.all()
        if game_param:
            raw = str(game_param).strip().lower()
            game_name = GAME_ALIASES.get(raw, game_param)
            if str(game_name).isdigit():
                subs = subs.filter(user__current_game_id=int(game_name))
            else:
                subs = subs.filter(user__current_game__name__iexact=game_name)

        total_revenue = subs.aggregate(total=Sum("amount"))["total"] or 0
        
        total_revenue_month = subs.filter(
            created_at__date__gte=month_start
        ).aggregate(total=Sum("amount"))["total"] or 0

        daily_signups = users.filter(date_joined__date=today).count()

        transactions_today = tx.filter(created_at__date=today).count()

        # Revenue chart — use Subscription model for real amounts
        subs_this_month = (
            subs.filter(
                created_at__date__gte=month_start
            )
            .values("created_at__date")
            .annotate(total=Sum("amount"))
            .order_by("created_at__date")
        )

        revenue_series = [
            {"date": str(row["created_at__date"]), "amount": float(row["total"] or 0)}
            for row in subs_this_month
        ]

        # Top Players
        top_players = (
            users.order_by("-total_points")[:10]
            .values(
                "id", "username", "phone", "total_points",
                "bank_name", "account_number", "account_name"
            )
        )

        return Response({
            "total_users": total_users,
            "total_revenue": total_revenue,
            "total_revenue_month": total_revenue_month,
            "daily_signups": daily_signups,
            "total_transactions": transactions_today,
            "revenue_series": revenue_series,
            "top_players": list(top_players),
        })

class ContactAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        name = request.data.get("name") or ""
        email = request.data.get("email") or ""
        message = request.data.get("message") or ""

        # Save to DB so admin can view even if email service down
        ContactMessage.objects.create(
            name=name,
            email=email,
            message=message,
            source="contact_form",
            ip_address=request.META.get("REMOTE_ADDR"),
            user_agent=request.META.get("HTTP_USER_AGENT", "")[:512],
            user=request.user if request.user.is_authenticated else None
        )

        # --- existing email logic remains unchanged ---
        try:
            # your email sending code here (if any)
            pass
        except Exception as e:
            # Ensure failing email doesn't return a 500
            print("Contact email error:", e)

        return Response({"success": True}, status=status.HTTP_201_CREATED)


#  # ----------------------------
# # 6. Cache result for 5 minutes
# # ----------------------------
# cache.set(cache_key, data, timeout=300)

# return JsonResponse(data, safe=True)       