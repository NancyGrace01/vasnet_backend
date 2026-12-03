"""
api_admin_analytics.py
Enhanced analytics endpoints for the VASNET admin dashboard.
Covers: date-range KPIs, subscription lifecycle, publisher performance,
retention cohorts, fallback breakdown, bearer/operationId breakdown.
"""

from rest_framework.views import APIView
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from django.db.models import Sum, Count, Q, Avg
from django.utils import timezone
from datetime import timedelta, date
from dateutil.relativedelta import relativedelta

from core.models import User, Game, Subscription, Transaction
from ads.models import AdsClick

GAME_ALIASES = {
    'naijaiq':   'NaijaIQ',
    'skillup':   'SkillUp Naija',
    'goalfest':  'GoalFest',
    'mathsolve': 'Math Solve',
}


def resolve_game(game_param):
    """Return a Game queryset filter dict or None."""
    if not game_param:
        return None
    raw = str(game_param).strip().lower()
    game_name = GAME_ALIASES.get(raw, game_param)
    if str(game_name).isdigit():
        return {'current_game_id': int(game_name)}
    return {'current_game__name__iexact': game_name}


def parse_dates(request):
    """
    Parse date_from / date_to from query params.
    Falls back to current month if not supplied.
    """
    from datetime import timezone as dt_timezone, timedelta as dt_td
    WAT = dt_timezone(dt_td(hours=1))
    today = timezone.now().astimezone(WAT).date()

    date_from_str = request.query_params.get('date_from')
    date_to_str   = request.query_params.get('date_to')
    month_str     = request.query_params.get('month')   # YYYY-MM
    year_str      = request.query_params.get('year')    # YYYY

    if date_from_str and date_to_str:
        try:
            date_from = date.fromisoformat(date_from_str)
            date_to   = date.fromisoformat(date_to_str)
            return date_from, date_to
        except ValueError:
            pass

    if month_str:
        try:
            y, m = map(int, month_str.split('-'))
            date_from = date(y, m, 1)
            date_to   = (date_from + relativedelta(months=1)) - timedelta(days=1)
            return date_from, date_to
        except Exception:
            pass

    if year_str:
        try:
            y = int(year_str)
            return date(y, 1, 1), date(y, 12, 31)
        except Exception:
            pass

    # Default: current month
    date_from = today.replace(day=1)
    date_to   = today
    return date_from, date_to


class AnalyticsKPIsView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        game_param = request.query_params.get('game')
        game_filter = resolve_game(game_param)
        date_from, date_to = parse_dates(request)

        # ── Base querysets ──
        users = User.objects.all()
        subs  = Subscription.objects.all()
        clicks = AdsClick.objects.all()

        if game_filter:
            users  = users.filter(**game_filter)
            sub_gf = {k.replace('current_game', 'user__current_game'): v for k, v in game_filter.items()}
            subs   = subs.filter(**sub_gf)
            clk_gf = {}
            if 'current_game__name__iexact' in game_filter:
                name = game_filter['current_game__name__iexact'].lower().replace(' ', '')
                slug_map = {'naijaiq': 'naijaiq', 'skillupnaija': 'skillup', 'goalfest': 'goalfest', 'mathsolve': 'mathsolve'}
                slug = slug_map.get(name, name)
                clicks = clicks.filter(game=slug)

        # ── Date-scoped subscriptions ──
        subs_in_range = subs.filter(
            created_at__date__gte=date_from,
            created_at__date__lte=date_to
        )

        # ── New subscribers in range ──
        # Fix 7 — count first-per-user Subscription rows in the date range, not
        # User.date_joined. Users are created by ad redirects, free trials and
        # web signups that may involve no charge, so date_joined over-counts.
        from django.db.models import Min
        # For each user, their first-ever Subscription's created_at date.
        first_sub_dates = (
            subs
            .values('user')
            .annotate(first_sub_date=Min('created_at__date'))
        )
        # Users whose first subscription falls in the date range
        new_user_ids = [
            row['user'] for row in first_sub_dates
            if date_from <= row['first_sub_date'] <= date_to
        ]

        new_subs    = subs_in_range.filter(user__in=new_user_ids)
        renewal_subs = subs_in_range.exclude(user__in=new_user_ids)

        new_count      = len(new_user_ids)
        renewal_count  = renewal_subs.count()
        new_revenue    = new_subs.aggregate(t=Sum('amount'))['t'] or 0
        renewal_revenue = renewal_subs.aggregate(t=Sum('amount'))['t'] or 0
        total_revenue  = new_revenue + renewal_revenue

        # ── Active / Expired / Cancelled ──
        active_count = subs.filter(
            is_active=True,
            is_cancelled=False,
            expires_at__gt=timezone.now()
        ).count()

        # ── Unsubscribed (UnsubscriptionEvent) ──
        from core.models import UnsubscriptionEvent
        unsub_filter = {
            'unsubscribed_at__date__gte': date_from,
            'unsubscribed_at__date__lte': date_to,
        }
        if game_filter:
            if 'current_game_id' in game_filter:
                unsub_filter['game_id'] = game_filter['current_game_id']
            elif 'current_game__name__iexact' in game_filter:
                unsub_filter['game__name__iexact'] = game_filter['current_game__name__iexact']
        unsubscribed_count = UnsubscriptionEvent.objects.filter(
            **unsub_filter
        ).values('phone').distinct().count()

        # ── Gateway breakdown ──
        gateway_breakdown = Transaction.objects.filter(
            created_at__date__gte=date_from,
            created_at__date__lte=date_to,
            difficulty__icontains='Top-up'
        )
        if game_filter:
            gw_filter = {k.replace('current_game', 'user__current_game'): v for k, v in game_filter.items()}
            gateway_breakdown = gateway_breakdown.filter(**gw_filter)

        gateway_summary = {}
        for g in gateway_breakdown.values('difficulty').annotate(count=Count('id')).order_by('-count'):
            d_lower = g['difficulty'].lower()
            if 'evina' in d_lower:
                gateway_summary['Evina'] = gateway_summary.get('Evina', 0) + g['count']
            elif 'mfilterit' in d_lower:
                gateway_summary['mFilterIt'] = gateway_summary.get('mFilterIt', 0) + g['count']
            elif 'bbc' in d_lower:
                gateway_summary['BBC'] = gateway_summary.get('BBC', 0) + g['count']
            elif 'scienlab' in d_lower:
                gateway_summary['Scienlab'] = gateway_summary.get('Scienlab', 0) + g['count']
            elif 'paystack' in d_lower:
                gateway_summary['Paystack'] = gateway_summary.get('Paystack', 0) + g['count']

        # ── Churn rate ──
        total_ever = users.count()
        churn_rate = round(unsubscribed_count / total_ever * 100, 1) if total_ever else 0

        # ── Fallback breakdown ──
        fallback_30  = subs_in_range.filter(amount=30).count()
        fallback_50  = subs_in_range.filter(amount=50).count()
        fallback_75  = subs_in_range.filter(amount=75).count()
        full_100     = subs_in_range.filter(amount=100).count()
        full_200     = subs_in_range.filter(amount=200).count()
        full_500     = subs_in_range.filter(amount=500).count()

        # ── Revenue trend (daily) ──
        trend = (
            subs_in_range
            .values('created_at__date')
            .annotate(revenue=Sum('amount'), count=Count('id'))
            .order_by('created_at__date')
        )
        revenue_trend = [
            {
                'date': str(row['created_at__date']),
                'revenue': float(row['revenue'] or 0),
                'count': row['count']
            }
            for row in trend
        ]
        
        # ── Expired subscriptions (date range) ──
        expired_count = Subscription.objects.filter(
            expires_at__date__gte=date_from,
            expires_at__date__lte=date_to,
            is_active=False,
            is_cancelled=False
        ).values('user').distinct().count()
        if game_filter:
            exp_filter = {
                k.replace('current_game', 'user__current_game'): v
                for k, v in game_filter.items()
            }
            expired_count = Subscription.objects.filter(
                expires_at__date__gte=date_from,
                expires_at__date__lte=date_to,
                is_active=False,
                is_cancelled=False,
                **exp_filter
            ).values('user').distinct().count()

        # ── Cancelled subscriptions (date range) ──
        cancelled_count = UnsubscriptionEvent.objects.filter(
            **unsub_filter
        ).values('phone').distinct().count()

        # ── Average revenue per new subscriber ──
        avg_revenue_per_user = round(
            new_revenue / new_count if new_count > 0 else 0, 2
        )


        return Response({
            'date_from': str(date_from),
            'date_to': str(date_to),
            'new_subscribers': new_count,
            'renewal_count': renewal_count,
            'active_subscribers': active_count,
            'expired_count': expired_count,
            'cancelled_count': cancelled_count,
            'avg_revenue_per_user': float(avg_revenue_per_user),
            'unsubscribed_count': unsubscribed_count,
            'churn_rate': churn_rate,
            'new_revenue': float(new_revenue),
            'renewal_revenue': float(renewal_revenue),
            'total_revenue': float(total_revenue),
            'gateway_summary': gateway_summary,
            'fallback_breakdown': {
                '30': fallback_30,
                '50': fallback_50,
                '75': fallback_75,
                '100': full_100,
                '200': full_200,
                '500': full_500,
            },
            'revenue_trend': revenue_trend,
        })


class PublisherPerformanceView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        game_param = request.query_params.get('game')
        date_from, date_to = parse_dates(request)

        clicks = AdsClick.objects.filter(
            date_created__date__gte=date_from,
            date_created__date__lte=date_to
        )

        if game_param:
            raw = str(game_param).strip().lower()
            slug_map = {'naijaiq': 'naijaiq', 'skillupnaija': 'skillup', 'goalfest': 'goalfest', 'mathsolve': 'mathsolve'}
            if raw.isdigit():
                from core.models import Game
                game_obj = Game.objects.filter(id=int(raw)).first()
                if game_obj:
                    name = game_obj.name.lower().replace(' ', '')
                    slug = slug_map.get(name, name)
                    clicks = clicks.filter(game=slug)
            else:
                game_name = GAME_ALIASES.get(raw, raw).lower().replace(' ', '')
                slug = slug_map.get(game_name, game_name)
                clicks = clicks.filter(game=slug)

        publishers = (
            clicks
            .values('source')
            .annotate(
                total_clicks=Count('id'),
                conversions=Count('id', filter=Q(converted=True)),
                postbacks_sent=Count('id', filter=Q(postback_sent=True)),
                controlled=Count('id', filter=Q(postback_response='controlled')),
                revenue=Sum('amount_paid', filter=Q(converted=True)),
                new_users=Count('id', filter=Q(converted=True, is_new_user=True)),
                total_renewals=Sum('number_of_renewals', filter=Q(converted=True)),
                avg_renewals=Avg('number_of_renewals', filter=Q(converted=True)),
                avg_ltv=Avg('amount_paid', filter=Q(converted=True)),
            )
            .order_by('-conversions')
        )

        result = []
        for p in publishers:
            total = p['total_clicks'] or 1
            conv  = p['conversions'] or 0
            avg_renewals = round(float(p['avg_renewals'] or 0), 1)
            avg_ltv = round(float(p['avg_ltv'] or 0))
            total_renewals = p['total_renewals'] or 0
            renewal_rate = round(total_renewals / conv * 100, 1) if conv > 0 else 0

            result.append({
                'source': p['source'],
                'total_clicks': p['total_clicks'],
                'conversions': conv,
                'conversion_rate': round(conv / total * 100, 1),
                'postbacks_sent': p['postbacks_sent'],
                'controlled': p['controlled'],
                'revenue': float(p['revenue'] or 0),
                'new_users': p['new_users'],
                'total_renewals': total_renewals,
                'avg_renewals': avg_renewals,
                'renewal_rate': renewal_rate,
                'avg_ltv': avg_ltv,
            })

        return Response({'publishers': result, 'date_from': str(date_from), 'date_to': str(date_to)})


class RetentionCohortView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        game_param = request.query_params.get('game')
        game_filter = resolve_game(game_param)

        users = User.objects.all()
        subs  = Subscription.objects.all()

        if game_filter:
            users = users.filter(**game_filter)
            sub_gf = {k.replace('current_game', 'user__current_game'): v for k, v in game_filter.items()}
            subs  = subs.filter(**sub_gf)

        # Build weekly cohorts for last 6 weeks
        today = timezone.now().date()
        cohorts = []

        for week_offset in range(5, -1, -1):
            week_start = today - timedelta(weeks=week_offset + 1)
            week_end   = today - timedelta(weeks=week_offset)

            cohort_users = users.filter(
                date_joined__date__gte=week_start,
                date_joined__date__lt=week_end
            )
            cohort_count = cohort_users.count()
            if cohort_count == 0:
                continue

            cohort_ids = cohort_users.values_list('id', flat=True)

            # Check retention in subsequent weeks
            retention = []
            for w in range(0, 5):
                check_start = week_end + timedelta(weeks=w)
                check_end   = week_end + timedelta(weeks=w + 1)
                still_active = subs.filter(
                    user__in=cohort_ids,
                    created_at__date__gte=check_start,
                    created_at__date__lt=check_end
                ).values('user').distinct().count()
                pct = round(still_active / cohort_count * 100, 1)
                retention.append({'week': w + 1, 'count': still_active, 'pct': pct})

            cohorts.append({
                'cohort_week': str(week_start),
                'cohort_size': cohort_count,
                'retention': retention,
            })

        # Average subscription lifetime (days between first and last sub per user)
        avg_lifetime = None
        try:
            from django.db.models import Min, Max, F, ExpressionWrapper, DurationField
            lifetime_data = (
                subs
                .values('user')
                .annotate(
                    first_sub=Min('created_at'),
                    last_sub=Max('created_at')
                )
                .filter(first_sub__lt=F('last_sub'))
            )
            total_days = sum(
                (row['last_sub'] - row['first_sub']).days
                for row in lifetime_data
            )
            if lifetime_data.count() > 0:
                avg_lifetime = round(total_days / lifetime_data.count(), 1)
        except Exception:
            pass

        return Response({
            'cohorts': cohorts,
            'avg_lifetime_days': avg_lifetime,
        })


class SubscriptionLifecycleView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        game_param = request.query_params.get('game')
        game_filter = resolve_game(game_param)
        date_from, date_to = parse_dates(request)

        subs = Subscription.objects.all()
        if game_filter:
            sub_gf = {k.replace('current_game', 'user__current_game'): v for k, v in game_filter.items()}
            subs = subs.filter(**sub_gf)

        subs_in_range = subs.filter(
            created_at__date__gte=date_from,
            created_at__date__lte=date_to
        )

        # Bearer breakdown (how users subscribed)
        bearer_breakdown = (
            subs_in_range
            .exclude(bearer_id__isnull=True)
            .exclude(bearer_id='')
            .exclude(bearer_id='Evina')
            .values('bearer_id')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # OperationId breakdown
        operation_breakdown = (
            subs_in_range
            .values('operation_id')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # RenFlag breakdown
        renFlag_breakdown = (
            subs_in_range
            .values('ren_flag')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # New vs renewal by operationId
        new_sub_ops = {'SN', 'SP', 'SNP'}
        renewal_ops = {'YR', 'PN', 'GR', 'RR', 'SR'}

        new_count     = subs_in_range.filter(operation_id__in=new_sub_ops).count()
        renewal_count = subs_in_range.filter(operation_id__in=renewal_ops).count()

        return Response({
            'date_from': str(date_from),
            'date_to': str(date_to),
            'bearer_breakdown': list(bearer_breakdown),
            'operation_breakdown': list(operation_breakdown),
            'renFlag_breakdown': list(renFlag_breakdown),
            'new_by_operation_id': new_count,
            'renewal_by_operation_id': renewal_count,
            'total_in_range': subs_in_range.count(),
        })
        
        
class UnsubscriptionListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        game_param = request.query_params.get('game')
        game_filter = resolve_game(game_param)
        date_from, date_to = parse_dates(request)

        unsub_filter = {
            'unsubscribed_at__date__gte': date_from,
            'unsubscribed_at__date__lte': date_to,
        }
        if game_filter:
            if 'current_game_id' in game_filter:
                unsub_filter['game_id'] = game_filter['current_game_id']
            elif 'current_game__name__iexact' in game_filter:
                unsub_filter['game__name__iexact'] = game_filter['current_game__name__iexact']

        from core.models import UnsubscriptionEvent
        unsubs = UnsubscriptionEvent.objects.filter(
            **unsub_filter
        ).select_related('game').order_by('-unsubscribed_at')

        from ads.models import AdsClick

        # Deduplicate first
        seen_phones = set()
        unique_unsubs = []
        for u in unsubs:
            key = (u.phone, u.game_id)
            if key not in seen_phones:
                seen_phones.add(key)
                unique_unsubs.append(u)

        # Fetch all matching AdsClick records in ONE query
        phones = [u.phone for u in unique_unsubs]
        clicks_qs = AdsClick.objects.filter(
            phone_number__in=phones,
            converted=True
        ).order_by('-date_created').values('phone_number', 'game', 'source')

        # Build lookup dict — first click per phone
        publisher_map = {}
        for c in clicks_qs:
            if c['phone_number'] not in publisher_map:
                publisher_map[c['phone_number']] = c['source']

        # Build results using lookup dict — no DB queries in loop
        results = []
        for u in unique_unsubs:
            results.append({
                'phone': u.phone,
                'game': u.game.name if u.game else u.game_slug,
                'unsubscribed_at': u.unsubscribed_at.strftime('%Y-%m-%d %H:%M'),
                'operation_id': u.operation_id,
                'publisher': publisher_map.get(u.phone, 'Unknown'),
            })

        return Response({
            'date_from': str(date_from),
            'date_to': str(date_to),
            'total': len(results),
            'unsubscriptions': results,
        })