import os, random
import requests
import urllib.parse
import pandas as pd
import hmac
import hashlib
import uuid
import datetime
import json
from ads.models import AdsClick
from ads.views import fire_postback
from django.conf import settings
from django.http import JsonResponse
from rest_framework import viewsets, permissions, generics, status, mixins
from rest_framework.decorators import action, api_view, permission_classes, authentication_classes
from rest_framework.response import Response
from core.models import *
from core.models import WebhookEvent
from django.db.models import Sum, Q, F, Value, IntegerField
from .serializers import *
from rest_framework.permissions import AllowAny, IsAuthenticated
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from django.contrib.auth import get_user_model, authenticate
from datetime import timedelta, datetime
from .utils import handle_exception
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.db.models.functions import Coalesce
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from django.core.mail import send_mail
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator




# 🔄 GAME NAME ALIASES (frontend → actual name in DB)
GAME_ALIASES = {
    "skillup": "SkillUp Naija",
    "goalfest": "GoalFest",
    "naijaiq": "NaijaIQ",
    "mathsolve": "Math Solve",
}


# 🔄 BBC PRODUCT ID MAPPING
BBC_PLAN_MAP = {
    # Math Solve
    "23410220000051582": {"game": "Math Solve", "game_slug": "mathsolve", "plan": "daily",   "amount": 100},
    "23410220000051583": {"game": "Math Solve", "game_slug": "mathsolve", "plan": "weekly",  "amount": 200},
    "23410220000051584": {"game": "Math Solve", "game_slug": "mathsolve", "plan": "monthly", "amount": 500},

    # NaijaIQ
    "23410220000051589": {"game": "NaijaIQ",      "game_slug": "naijaiq",   "plan": "daily",   "amount": 100},
    "23410220000051590": {"game": "NaijaIQ",      "game_slug": "naijaiq",   "plan": "weekly",  "amount": 200},
    "23410220000051591": {"game": "NaijaIQ",      "game_slug": "naijaiq",   "plan": "monthly", "amount": 500},

    # SkillUp Naija
    "23410220000051598": {"game": "SkillUp Naija", "game_slug": "skillup",  "plan": "daily",   "amount": 100},
    "23410220000051599": {"game": "SkillUp Naija", "game_slug": "skillup",  "plan": "weekly",  "amount": 200},
    "23410220000051600": {"game": "SkillUp Naija", "game_slug": "skillup",  "plan": "monthly", "amount": 500},

    # GoalFest
    "23410220000051627": {"game": "GoalFest",     "game_slug": "goalfest",  "plan": "daily",   "amount": 100},
    "23410220000051628": {"game": "GoalFest",     "game_slug": "goalfest",  "plan": "weekly",  "amount": 200},
    "23410220000051629": {"game": "GoalFest",     "game_slug": "goalfest",  "plan": "monthly", "amount": 500},
}


# Fallback access duration (hours) → actual naira amount charged
FALLBACK_DURATION_MAP = {
    "daily": {
        "18": 75,
        "12": 50,
        "6":  30,
    },
    "weekly": {
        "96": 150,  # 4 days
        "24": 100,
        "18": 75,
        "12": 50,
        "6":  30,
    },
    "monthly": {
        "240": 250,  # 10 days
        "168": 200,  # 7 days
        "96":  150,  # 4 days
        "24":  100,
        "18":  75,
        "12":  50,
        "6":   30,
    },
}


# 🔄 BBC KEYWORD MAPPING (For SMS Subscriptions)
BBC_KEYWORD_MAP = {
    "MSD": {"serviceId": "234102200008629", "productId": "23410220000051582", "amount": 100},
    "MSW": {"serviceId": "234102200008629", "productId": "23410220000051583", "amount": 200},
    "MSM": {"serviceId": "234102200008629", "productId": "23410220000051584", "amount": 500},
    "NJD": {"serviceId": "234102200008631", "productId": "23410220000051589", "amount": 100},
    "NJW": {"serviceId": "234102200008631", "productId": "23410220000051590", "amount": 200},
    "NJM": {"serviceId": "234102200008631", "productId": "23410220000051591", "amount": 500},
    "SND": {"serviceId": "234102200008635", "productId": "23410220000051598", "amount": 100},
    "SNW": {"serviceId": "234102200008635", "productId": "23410220000051599", "amount": 200},
    "SNM": {"serviceId": "234102200008635", "productId": "23410220000051600", "amount": 500},
    "GFD": {"serviceId": "234102200008650", "productId": "23410220000051627", "amount": 100},
    "GFW": {"serviceId": "234102200008650", "productId": "23410220000051628", "amount": 200},
    "GFM": {"serviceId": "234102200008650", "productId": "23410220000051629", "amount": 500},
}

def generate_bbc_auth_hash(sp_id, password, timestamp):
    """Generates the MD5 hash required for BBC headers"""
    raw_string = f"{sp_id}{password}{timestamp}"
    return hashlib.md5(raw_string.encode()).hexdigest()


def normalize_bbc_phone(msisdn):
    """Converts BBC's 234XXXXXXXXXX to Django's 0XXXXXXXXXX"""
    if msisdn and msisdn.startswith("234"):
        return "0" + msisdn[3:]
    return msisdn


def record_webhook_event(channel, payload, outcome='received'):
    """
    Fix 5 — write a raw audit row for every webhook delivery, BEFORE any
    validation, so dropped/unknown events can be reconciled later.
    Never raises: audit failure must not break webhook processing.
    """
    from core.models import WebhookEvent
    try:
        return WebhookEvent.objects.create(channel=channel, payload=payload, outcome=outcome)
    except Exception as e:
        print(f"WEBHOOK EVENT WRITE ERROR ({channel}): {e}")
        return None


def finish_webhook_event(event, outcome):
    """Mark a raw audit row as processed with the given outcome."""
    if event is None:
        return
    try:
        event.processed_at = timezone.now()
        event.outcome = outcome
        event.save(update_fields=['processed_at', 'outcome'])
    except Exception as e:
        print(f"WEBHOOK EVENT UPDATE ERROR: {e}")


def deactivate_and_clear_cancelled(user):
    """
    Fix 2 — a new successful charge is a (re)subscription. Deactivate the
    user's old subscription rows, clear is_cancelled, and return so the
    caller can record the new period normally.
    """
    Subscription.objects.filter(user=user).update(
        is_active=False,
        is_cancelled=False,
    )


def bbc_recorded_charge(user, now, window_hours=48):
    """
    Fix 3 — check whether BBC actually recorded the charge, instead of
    trusting a time window. BBC is authoritative for MTN billing, so an
    alternate channel (Evina/mFilterIt) may only defer when:
      1. a BBC success webhook event exists for this phone in the window, AND
      2. the user currently holds an active, unexpired subscription
         (i.e. the charge was recorded, not dropped by a guard).
    If either is missing, the alternate channel must record the charge.
    """
    phone = user.phone or ''
    phone234 = phone if phone.startswith('234') else '234' + phone.lstrip('0')
    has_bbc_event = WebhookEvent.objects.filter(
        channel='BBC',
        outcome='success',
        received_at__gte=now - timedelta(hours=window_hours),
        payload__callingParty__in=[phone234, phone],
    ).exists()
    if not has_bbc_event:
        return False
    has_active_sub = Subscription.objects.filter(
        user=user,
        is_active=True,
        expires_at__gt=now,
    ).exists()
    return has_active_sub


User = get_user_model()

import re

@api_view(['POST'])
@permission_classes([AllowAny])
def signup(request):
    username = request.data.get('username')
    email = request.data.get('email')
    phone = request.data.get('phone')
    game_slug = request.data.get('game')

    if not all([username, email, phone, game_slug]):
        return Response({'error': 'All fields (including game) are required.'},
                        status=status.HTTP_400_BAD_REQUEST)

    # Phone format validation
    pattern = r"^0\d{10}$"
    if not re.fullmatch(pattern, phone):
        return Response(
            {'error': "Invalid phone number. Use the '08012345678' format."},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Resolve game name
    game_key = game_slug.lower().strip()
    game_name = GAME_ALIASES.get(game_key, game_slug)

    from core.models import Game
    try:
        game = Game.objects.get(name__iexact=game_name)
    except Game.DoesNotExist:
        return Response({'error': f"Invalid game: {game_slug}"}, status=status.HTTP_400_BAD_REQUEST)

    # Only prevent duplicates WITHIN the same game
    if User.objects.filter(phone=phone, current_game=game).exists():
        return Response(
            {'error': f'User with this phone already exists for {game.name}.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if User.objects.filter(email__iexact=email, current_game=game).exists():
        return Response(
            {'error': f'User with this email already exists for {game.name}.'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Create the user
    try:
        user = User.objects.create(
            username=username,
            email=email,
            phone=phone,
            current_game=game
        )
        
        # ---> PENDING PAYMENT SWEEP LOGIC <---
        pending_record = PendingBBCPayment.objects.filter(phone=phone, game=game).first()
        
        if pending_record and pending_record.wallet_points > 0:
            # 1. Transfer the points to the newly created user
            # Note: They already get 300 by default from your model, this adds on top of it.
            user.wallet_points += pending_record.wallet_points
            user.save(update_fields=['wallet_points'])
            
            # 2. Log it so the admin knows where the points came from
            Transaction.objects.create(
                user=user,
                score=pending_record.wallet_points,
                difficulty="Claimed Pending BBC Top-up",
                created_at=timezone.now(),
            )
            
            RewardHistory.objects.create(
                user=user,
                description="Swept pending MTN Airtime top-up upon registration",
                points_earned=pending_record.wallet_points,
                points_spent=0,
                balance_after=user.wallet_points,
            )
            
            # 3. Delete the pending record so it can't be claimed twice
            pending_record.delete()
        
        refresh = RefreshToken.for_user(user)
        access_token = str(refresh.access_token)

        serializer = UserSerializer(user)
        return Response(
            {
                'message': 'User created successfully.', 
                'user': serializer.data,
                'access': access_token  # Send the token back to frontend
            },
            status=status.HTTP_201_CREATED
        )

    except IntegrityError:
        return Response(
            {'error': 'Kindly use a different username.'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )




@api_view(['POST'])
@permission_classes([AllowAny])
def login(request):
    phone = request.data.get('phone')
    game_slug = request.data.get('game')
    
    if not phone or not game_slug:
        return Response({'error': 'Phone number and game are required.'},
                        status=status.HTTP_400_BAD_REQUEST)

    game_key = game_slug.lower().strip()
    game_name = GAME_ALIASES.get(game_key, game_slug)

    from core.models import Game, PendingBBCPayment, Transaction, RewardHistory
    try:
        game = Game.objects.get(name__iexact=game_name)
    except Game.DoesNotExist:
        return Response({'error': f"Invalid game: {game_slug}"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        # 1. Try to find an existing user
        user = User.objects.get(phone=phone, current_game=game)
        refresh = RefreshToken.for_user(user)
        access_token = str(refresh.access_token)
        
        serializer = UserSerializer(user)
        return Response(
            {
                'message': 'Login successful.', 
                'user': serializer.data,
                'access': access_token  # 🟢 Send the token back to frontend!
            },
            status=status.HTTP_200_OK
        )
                        
    except User.DoesNotExist:
        # 2. User doesn't exist, check if they have a trapped record in PendingBBCPayment
        pending_record = PendingBBCPayment.objects.filter(phone=phone, game=game).first()
        
        if pending_record:
            # 3. Create the user on the fly so they can log in seamlessly
            unique_username = f"{phone}_{game_slug.lower().replace(' ', '')}"
            
            try:
                with transaction.atomic():
                    user = User.objects.create(
                        username=unique_username,
                        phone=phone,
                        email=f"{phone}@{game_slug.lower()}.vasnet.ng",  # Fallback valid email string
                        current_game=game,
                        wallet_points=300  # Baseline signup bonus
                    )
                    
                    # Log the default signup bonus
                    Transaction.objects.create(
                        user=user,
                        score=300,
                        difficulty="Automated Link Signup Bonus",
                        created_at=timezone.now(),
                    )
                    
                    # 4. Transfer the pending subscription points into their new wallet
                    points_to_transfer = pending_record.wallet_points
                    user.wallet_points += points_to_transfer
                    user.save(update_fields=['wallet_points'])
                    
                    # Log the transferred subscription points
                    Transaction.objects.create(
                        user=user,
                        score=points_to_transfer,
                        difficulty="Claimed Trapped Pending BBC Top-up",
                        created_at=timezone.now(),
                    )
                    
                    RewardHistory.objects.create(
                        user=user,
                        description="Swept trapped MTN payment upon clicking SMS link",
                        points_earned=points_to_transfer,
                        points_spent=0,
                        balance_after=user.wallet_points,
                    )
                    
                    # 5. Clear the pending record so it can't be processed again
                    pending_record.delete()
                
                # 6. Log them in directly with their brand new account
                refresh = RefreshToken.for_user(user)
                access_token = str(refresh.access_token)
                
                serializer = UserSerializer(user)
                return Response({
                    'message': 'Account provisioned and pending subscription credited successfully.', 
                    'user': serializer.data,
                    'access': access_token 
                }, status=status.HTTP_201_CREATED)
                
            except IntegrityError:
                return Response(
                    {'error': 'Username collision occurred during auto-creation. Please try again.'},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )
        
        # FIX: Instead of throwing a 404, return a clean 200 false state so the frontend subscription gate can take over
        return Response({
            'is_active': False, 
            'error': f'No active subscription or user account found for {game.name}.'
        }, status=status.HTTP_200_OK)






@api_view(['GET'])
@permission_classes([AllowAny])
def user_wallet(request, user_id):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

    # 🪙 Return wallet points directly from User model
    return Response({
        "user_id": user.id,
        "wallet_points": user.wallet_points,
        "total_points": user.total_points
    }, status=status.HTTP_200_OK)


@permission_classes([AllowAny])
class AdminUserViewSet(viewsets.ModelViewSet):
    queryset = AdminUser.objects.all().order_by("-id")
    serializer_class = AdminUserSerializer

    @action(detail=True, methods=["post"])
    def toggle_active(self, request, pk=None):
        user = self.get_object()
        # Ensure date_created exists — avoids NOT NULL constraint on some DBs where column has no default
        if not getattr(user, "date_created", None):
            user.date_created = timezone.now()

        user.status = "inactive" if user.status == "active" else "active"
        user.save()
        return Response({"status": user.status})

    @action(detail=True, methods=["post"])
    def change_password(self, request, pk=None):
        user = self.get_object()
        current = request.data.get("current_password")
        new = request.data.get("new_password")

        if not user.check_password(current):
            return Response(
                {"error": "Incorrect current password"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(new)
        user.save()
        return Response({"success": True})
    


@permission_classes([AllowAny])
@method_decorator(csrf_exempt, name='dispatch')
class AdminLoginView(APIView):

    def post(self, request):
        email = request.data.get("email")
        password = request.data.get("password")

        if not email or not password:
            return Response({"error": "Email and password are required"}, status=400)

        try:
            user = AdminUser.objects.get(email=email)
        except AdminUser.DoesNotExist:
            return Response({"error": "Invalid email or password"}, status=400)

        if not user.check_password(password):
            return Response({"error": "Invalid email or password"}, status=400)

        if user.status == "inactive":
            return Response({"error": "Your account is disabled"}, status=403)

        # generate JWT token pair
        refresh = RefreshToken.for_user(user)

        return Response({
            "success": True,
            "admin": AdminUserSerializer(user).data,
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        })




class ContactMessageViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet
):
    serializer_class = ContactMessageSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = ContactMessage.objects.all().order_by("-created_at")

        # FILTER BY GAME FOR ADMIN DASHBOARD
        game_id = self.request.query_params.get("game")
        if game_id:
            qs = qs.filter(game_id=game_id)

        return qs

    def perform_create(self, serializer):
        user = self.request.user if self.request.user.is_authenticated else None
        ip = self.request.META.get("REMOTE_ADDR")
        ua = self.request.META.get("HTTP_USER_AGENT", "")[:512]

        # Messages can come from frontend as ?game= or in POST body
        game_id = (
            self.request.query_params.get("game")
            or self.request.data.get("game")
            or None
        )
        
        if game_id in ["", "null", "undefined", None]:
            game_id = None

        serializer.save(
            user=user,
            ip_address=ip,
            user_agent=ua,
            game_id=game_id,
            source="contact_form"
        )



 

# -----------------------------
# Game ViewSet
# -----------------------------
@permission_classes([AllowAny])
class GameViewSet(viewsets.ModelViewSet):
    queryset = Game.objects.all()
    serializer_class = GameSerializer


# -----------------------------
# Category ViewSet
# -----------------------------

@permission_classes([AllowAny])
class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.select_related("game").all()
    serializer_class = CategorySerializer

    # 🔁 Alias map stays to support slugs from user-end
    def get_queryset(self):
        qs = super().get_queryset()
        game_param = self.request.query_params.get("game")

        if game_param:
            raw = game_param.strip().lower()

            # 🔄 Map slugs → actual DB names
            game_name = GAME_ALIASES.get(raw, game_param)

            # 1️⃣ If numeric → filter by game_id
            if game_name.isdigit():
                qs = qs.filter(game_id=int(game_name))

            # 2️⃣ Otherwise → filter by actual game name
            else:
                qs = qs.filter(game__name__iexact=game_name)

        return qs.order_by("name")

# -----------------------------
# Question ViewSet
# -----------------------------
@permission_classes([AllowAny])
class QuestionViewSet(viewsets.ModelViewSet):
    queryset = Question.objects.all()
    serializer_class = QuestionSerializer

    def get_queryset(self):
        """
        Return queryset filtered by category / difficulty / game.
        IMPORTANT: do NOT slice here — DRF detail lookup needs an unsliced queryset.
        """
        qs = Question.objects.select_related("category", "category__game").all()

        category = self.request.query_params.get("category")
        difficulty = self.request.query_params.get("difficulty")
        game_param = self.request.query_params.get("game")

        # Filter by category ID
        if category:
            qs = qs.filter(category_id=category)

        # Filter by difficulty
        if difficulty:
            qs = qs.filter(difficulty__iexact=difficulty)

        # GAME FILTER (alias-safe)
        if game_param:
            raw = game_param.strip().lower()
            game_name = GAME_ALIASES.get(raw, game_param)

            if str(game_name).isdigit():
                qs = qs.filter(category__game_id=int(game_name))
            else:
                qs = qs.filter(category__game__name__iexact=game_name)

        return qs

    def list(self, request, *args, **kwargs):
        """
        Returns 10 truly random questions without repetition.
        Uses a large random pool (up to 50) to avoid repetition across plays.
        Falls back to pagination when page/offset/limit is passed.
        """
        qs = self.filter_queryset(self.get_queryset())

        # Determine if this call is for in-game random questions
        is_random_sample = not any(
            param in request.query_params
            for param in ("page", "limit", "offset")
        )

        if is_random_sample:
            # Fetch all IDs only (very efficient)
            question_ids = list(qs.values_list("id", flat=True))

            if not question_ids:
                return Response([], status=status.HTTP_200_OK)

            # Step 1 — randomly sample up to 50 unique questions
            pool_size = min(50, len(question_ids))
            pool_ids = random.sample(question_ids, pool_size)

            # Step 2 — shuffle the pool to avoid predictable patterns
            random.shuffle(pool_ids)

            # Step 3 — take the first 10 questions
            final_ids = pool_ids[:10]

            questions = qs.filter(id__in=final_ids)

            serializer = self.get_serializer(questions, many=True)
            return Response(serializer.data)

        # Normal list/pagination flow
        page = self.paginate_queryset(qs)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)


    @action(detail=False, methods=["POST"], url_path="bulk-upload")
    def bulk_upload(self, request):
        file = request.FILES.get("file")
        if not file:
            return Response({"error": "No file uploaded"}, status=400)

        try:
            df = pd.read_excel(file)
        except Exception:
            return Response({"error": "Invalid Excel file"}, status=400)

        required = {
            "text", "category_id", "difficulty",
            "points", "optionA", "optionB", "optionC", "correct_option"
        }
        if not required.issubset(df.columns):
            return Response(
                {"error": f"Missing required columns. Required: {required}"},
                status=400
            )

        created = 0
        errors = []

        for i, row in df.iterrows():
            row_number = i + 2  # Excel row number (header = row 1)

            try:
                # Validate category
                try:
                    category = Category.objects.get(id=row["category_id"])
                except Category.DoesNotExist:
                    raise ValueError(f"Invalid category_id '{row['category_id']}'")

                # Validate difficulty
                difficulty = str(row["difficulty"]).capitalize()
                if difficulty not in ["Easy", "Medium", "Hard"]:
                    raise ValueError("difficulty must be Easy, Medium, or Hard")

                # Validate options
                optionA = str(row["optionA"]).strip()
                optionB = str(row["optionB"]).strip()
                optionC = str(row["optionC"]).strip()
                if not optionA or not optionB or not optionC:
                    raise ValueError("Options A, B, and C cannot be empty")

                # Validate correct option
                correct = str(row["correct_option"]).strip().upper()
                if correct not in ["A", "B", "C"]:
                    raise ValueError("correct_option must be A, B, or C")

                # Create the question
                Question.objects.create(
                    text=row["text"],
                    category=category,
                    difficulty=difficulty,
                    points=int(row["points"]),
                    optionA=optionA,
                    optionB=optionB,
                    optionC=optionC,
                    correct_option=correct,
                )
                created += 1

            except Exception as e:
                errors.append({"row": row_number, "error": str(e)})

        return Response({"created": created, "errors": errors})



# -----------------------------
# User ViewSet
# -----------------------------
@permission_classes([AllowAny])
class UserViewSet(viewsets.ModelViewSet):
    """
    Handles user management, wallet operations, reward tracking,
    and leaderboard functionality for Vasnet games.
    """

    serializer_class = UserSerializer

    def get_queryset(self):
        """
        Supports:
        ?period=weekly
        ?period=monthly
        ?game=<id or name>

        Defaults to all-time leaderboard sorted by total_points.
        """
        period = self.request.query_params.get("period")
        game = self.request.query_params.get("game")  # <-- NEW
        now = timezone.now()

        queryset = User.objects.all()

        # -------------------------------
        # 🔹 FILTER BY GAME (NEW)
        # -------------------------------
        if game:
            if str(game).isdigit():
                queryset = queryset.filter(current_game_id=int(game))
            else:
                queryset = queryset.filter(current_game__name__iexact=game)

        # -------------------------------
        # 🔹 PERIOD FILTERS
        # -------------------------------
        if period == "weekly":
            one_week_ago = now - timedelta(days=7)
            queryset = queryset.annotate(
                recent_points=Sum(
                    "transactions__score",
                    filter=Q(transactions__created_at__gte=one_week_ago)
                )
            ).order_by("-recent_points")

        elif period == "monthly":
            one_month_ago = now - timedelta(days=30)
            queryset = queryset.annotate(
                recent_points=Sum(
                    "transactions__score",
                    filter=Q(transactions__created_at__gte=one_month_ago)
                )
            ).order_by("-recent_points")

        else:
            queryset = queryset.order_by("-total_points")

        return queryset


    # Helper — logs all reward activities
    def log_reward(self, user, description, points_earned=0, points_spent=0):
        RewardHistory.objects.create(
            user=user,
            description=description,
            points_earned=points_earned,
            points_spent=points_spent,
            balance_after=user.wallet_points,
        )

    # On registration, auto-credit 300 coins
    def perform_create(self, serializer):
        user = serializer.save()
        user.wallet_points = 300
        user.save()

        # Record welcome bonus
        Transaction.objects.create(
            user=user,
            score=300,
            category=None,
            difficulty="Signup Bonus",
            created_at=timezone.now(),
        )

        self.log_reward(user, "Signup Bonus", points_earned=300)

    # View wallet balance
    @action(detail=True, methods=['get'])
    def wallet(self, request, pk=None):
        user = self.get_object()
        return Response({
            "wallet_points": user.wallet_points,
            "total_points": user.total_points,
        })

    # Add funds (₦ → Coins conversion)
    @action(detail=True, methods=['post'])
    def topup(self, request, pk=None):
        """
        Convert Naira to coins and credit wallet.
        Conversion rate: ₦1 = 10 Coins.
        Minimum top-up: ₦100.
        Example body: {"amount": 500}
        """
        user = self.get_object()
        amount = request.data.get("amount")

        try:
            amount = int(amount)
        except (ValueError, TypeError):
            return Response({"error": "Invalid amount"}, status=status.HTTP_400_BAD_REQUEST)

        if amount < 100:
            return Response({"error": "Minimum top-up amount is ₦100"}, status=status.HTTP_400_BAD_REQUEST)

        coins_to_add = amount * 10
        user.wallet_points += coins_to_add
        user.save()

        Transaction.objects.create(
            user=user,
            score=coins_to_add,
            category=None,
            difficulty="Wallet Top-Up",
            created_at=timezone.now(),
        )

        self.log_reward(user, f"Wallet Top-up (₦{amount})", points_earned=coins_to_add)

        return Response({
            "message": f"Wallet credited with {coins_to_add} coins.",
            "wallet_points": user.wallet_points
        }, status=status.HTTP_200_OK)

    # 🔻 Deduct coins when answering questions
    @action(detail=True, methods=['post'])
    def deduct_wallet(self, request, pk=None):
        """
        Deduct coins from wallet when a user plays a question.
        Example: {"amount": 15}
        """
        user = self.get_object()

        # Enforce subscription validity before playing
        if not user.has_active_subscription():
            return Response(
                {"error": "You do not have an active subscription"},
                status=status.HTTP_403_FORBIDDEN
            )

        amount = request.data.get("amount")

        try:
            amount = int(amount)
        except (ValueError, TypeError):
            return Response({"error": "Invalid amount"}, status=status.HTTP_400_BAD_REQUEST)

        if amount <= 0:
            return Response({"error": "Amount must be greater than zero"}, status=status.HTTP_400_BAD_REQUEST)

        if user.wallet_points < amount:
            return Response({"error": "Insufficient wallet balance"}, status=status.HTTP_400_BAD_REQUEST)

        # Deduct coins
        user.wallet_points -= amount
        user.save()

        # Log transaction
        Transaction.objects.create(
            user=user,
            score=-amount,  # Negative for deduction
            category=None,
            difficulty="Coin Deduction",
            created_at=timezone.now(),
        )

        # Log reward history
        self.log_reward(user, "Question Attempt Deduction", points_spent=amount)

        return Response({
            "message": f"{amount} coins deducted successfully.",
            "wallet_points": user.wallet_points
        }, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def update_rewards(self, request, pk=None):
        """
        Add reward points to leaderboard after gameplay.
        Handles weekly & monthly aggregation and total_points.
        Example payload:
            {
                "points_gained": 10,
                "client_ref": "uuid",
                "game": "skillup"
            }
        """
        user = self.get_object()

        # Subscription enforcement
        if not user.has_active_subscription():
            return Response(
                {"error": "You do not have an active subscription"},
                status=status.HTTP_403_FORBIDDEN
            )

        # Extract params
        points_gained = request.data.get("points_gained", 0)
        client_ref = request.data.get("client_ref")
        game_name = request.data.get("game")

        if not client_ref:
            return Response({"error": "client_ref is required"}, status=400)

        try:
            points_gained = int(points_gained)
        except:
            return Response({"error": "Invalid points value"}, status=400)

        if points_gained <= 0:
            return Response({"error": "points_gained must be > 0"}, status=400)

        game_obj = Game.objects.filter(name__iexact=game_name).first()
        if not game_obj:
            return Response({"error": f"Invalid game '{game_name}'"}, status=400)

        # STRONG Idempotency (primary protection)
        if Transaction.objects.filter(
            user=user,
            metadata__client_ref=client_ref
        ).exists():
            return Response(
                {"message": "Already processed", "total_points": user.total_points},
                status=200
            )

        # 6️⃣ Begin atomic block
        try:
            with transaction.atomic():

                # ------------------------------------
                # A) Update Total Points
                # ------------------------------------
                user.refresh_from_db()  # Ensure latest value
                user.total_points = (user.total_points or 0) + points_gained
                user.save(update_fields=["total_points"])

                # ------------------------------------
                # B) Weekly & Monthly Leaderboard
                # ------------------------------------
                now = timezone.now()
                current_week = now.isocalendar()[1]
                current_month = now.month

                leaderboard_entry = Leaderboard.objects.filter(
                    user=user,
                    game=game_obj,
                    week=current_week,
                    month=current_month
                ).first()

                if leaderboard_entry:
                    leaderboard_entry.points = leaderboard_entry.points + points_gained
                    leaderboard_entry.save(update_fields=["points"])
                else:
                    Leaderboard.objects.create(
                        user=user,
                        game=game_obj,
                        week=current_week,
                        month=current_month,
                        points=points_gained,
                        entry_type="reward"
                    )


                # ------------------------------------
                # 🟨 C) Create Transaction
                # ------------------------------------
                Transaction.objects.create(
                    user=user,
                    score=points_gained,
                    difficulty="Game Reward",
                    category=None,
                    metadata={"client_ref": client_ref} if client_ref else {},
                    # created_at=timezone.now()
                )

                # ------------------------------------
                # 🟧 D) Log reward history
                # ------------------------------------
                self.log_reward(
                    user=user,
                    description=f"Game Reward (+{points_gained} pts)",
                    points_earned=points_gained,
                    points_spent=0
                )

        except Exception as e:
            print("🔥 update_rewards error:", e)
            return Response({"error": "Failed to update rewards"}, status=500)

        return Response(
            {
                "message": "Reward points updated successfully.",
                "total_points": user.total_points
            },
            status=200
        )


    @action(detail=True, methods=['get'])
    def resolve_account(self, request, pk=None):
        user = self.get_object()
        bank_code = request.query_params.get("bank_code")
        account_number = request.query_params.get("account_number")
        if not bank_code or not account_number:
            return Response({"error": "bank_code and account_number are required."}, status=400)

        url = f"https://api.paystack.co/bank/resolve?account_number={account_number}&bank_code={bank_code}"
        headers = {"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"}
        resp = requests.get(url, headers=headers)
        data = resp.json()
        if not data.get("status"):
            return Response({"error": "Could not resolve account."}, status=400)

        account_name = data["data"]["account_name"]
        return Response({"account_name": account_name})

        
        
    @action(detail=True, methods=["post"])
    def bank_details(self, request, pk=None):
        user = self.get_object()
        bank_name = request.data.get("bank_name")
        account_number = request.data.get("account_number")
        account_name = request.data.get("account_name")

        if not all([bank_name, account_number, account_name]):
            return Response(
                {"error": "All fields are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.bank_name = bank_name
        user.account_number = account_number
        user.account_name = account_name
        user.save()

        return Response({"message": "Bank details saved successfully!"})
    
    
    



# -----------------------------
# Transaction ViewSet
# -----------------------------

@permission_classes([AllowAny])
class TransactionViewSet(viewsets.ModelViewSet):
    queryset = Transaction.objects.all().order_by("-created_at")
    serializer_class = TransactionSerializer

    def get_queryset(self):
        qs = Transaction.objects.select_related("user", "category").all().order_by("-created_at")

        game_param = self.request.query_params.get("game")
        q = self.request.query_params.get("q")

        # ----------------------------
        # GAME FILTER (alias-safe)
        # ----------------------------
        if game_param:
            raw = game_param.strip().lower()

            # Map slug/alias → actual DB game name
            game_name = GAME_ALIASES.get(raw, game_param)

            if game_name.isdigit():
                # ?game=3
                qs = qs.filter(category__game_id=int(game_name))
            else:
                # ?game=goalfest or name
                qs = qs.filter(category__game__name__iexact=game_name)

        # ----------------------------
        # SEARCH FILTER
        # ----------------------------
        if q:
            qs = qs.filter(
                Q(user__username__icontains=q) |
                Q(category__name__icontains=q) |
                Q(difficulty__icontains=q) |
                Q(amount__icontains=q) |
                Q(score__icontains=q)
            )

        return qs


    
# -----------------------------
# Leaderboard ViewSet
# -----------------------------
@permission_classes([AllowAny])
class LeaderboardViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Dynamic leaderboard based on Leaderboard model.
    Supports ?game=<name> and ?period=all/weekly/monthly
    """
    serializer_class = LeaderboardUserSerializer

    def get_queryset(self):
        game_name = self.request.query_params.get("game")
        period = self.request.query_params.get("period", "all")

        if not game_name:
            return User.objects.none()

        # Resolve game (404 if not found)
        from django.shortcuts import get_object_or_404
        game = get_object_or_404(Game, name__iexact=game_name)
        game_id = game.id

        now = timezone.now()
        qs = User.objects.filter(is_active=True)

        # -------------------------------
        # ALL TIME
        # -------------------------------
        if period == "all":
            return (
                qs.annotate(
                    computed_total_points=Coalesce(
                        Sum(
                            "leaderboard__points",
                            filter=Q(leaderboard__game_id=game_id),
                            output_field=IntegerField(),
                        ),
                        0,
                    )
                )
                .order_by("-computed_total_points")[:10]
            )

        # -------------------------------
        # WEEKLY
        # -------------------------------
        elif period == "weekly":
            current_week = now.isocalendar().week

            return (
                qs.annotate(
                    weekly_points=Coalesce(
                        Sum(
                            "leaderboard__points",
                            filter=Q(
                                leaderboard__week=current_week,
                                leaderboard__game_id=game_id,
                                leaderboard__entry_type="reward",   # optional: keep if you use entry_type
                            ),
                            output_field=IntegerField(),
                        ),
                        0,
                    )
                )
                .order_by("-weekly_points")[:10]
            )

        # -------------------------------
        # MONTHLY
        # -------------------------------
        elif period == "monthly":
            current_month = now.month

            return (
                qs.annotate(
                    monthly_points=Coalesce(
                        Sum(
                            "leaderboard__points",
                            filter=Q(
                                leaderboard__month=current_month,
                                leaderboard__game_id=game_id,
                                leaderboard__entry_type="reward",   # optional
                            ),
                            output_field=IntegerField(),
                        ),
                        0,
                    )
                )
                .order_by("-monthly_points")[:10]
            )

        return User.objects.none()



    
# -----------------------------
# Winner ViewSet
# -----------------------------

class WinnerViewSet(viewsets.ModelViewSet):
    queryset = Winner.objects.all()
    serializer_class = WinnerSerializer

    def get_queryset(self):
        qs = Winner.objects.select_related("user", "game").all()
        game = self.request.query_params.get("game")

        if game:
            if game.isdigit():
                qs = qs.filter(game_id=int(game))
            else:
                qs = qs.filter(game__name__iexact=game)

        return qs.order_by("-created_at")

    @action(detail=True, methods=['post'])
    def mark_paid(self, request, pk=None):
        winner = self.get_object()
        winner.reward_status = 'Paid'
        winner.save()
        return Response({"message": f"{winner.user.username}'s reward marked as paid"})


# -----------------------------
# RewardHistory ViewSet
# -----------------------------

@permission_classes([AllowAny])
class RewardHistoryViewSet(viewsets.ModelViewSet):
    queryset = RewardHistory.objects.all()
    serializer_class = RewardHistorySerializer

    def get_queryset(self):
        qs = RewardHistory.objects.select_related("user").all().order_by("-created_at")

        # ----------------------------
        # FILTER BY USER
        # ----------------------------
        user_id = self.request.query_params.get("user")
        if user_id and user_id.isdigit():
            qs = qs.filter(user_id=int(user_id))

        # ----------------------------
        # FILTER BY GAME (multi-tenant)
        # ----------------------------
        game_param = self.request.query_params.get("game")
        if game_param:
            raw = game_param.strip().lower()
            game_name = GAME_ALIASES.get(raw, game_param)

            if game_name.isdigit():
                # If numeric → filter using game_id
                qs = qs.filter(game_id=int(game_name))
            else:
                # Filter using game name
                qs = qs.filter(game__name__iexact=game_name)

        return qs


@permission_classes([AllowAny])
class SubscriptionViewSet(viewsets.ViewSet):
    """
    Handles Paystack payment initialization and verification for subscriptions.
    """

    # ----------------------------------------------------------------------
    #  PAYMENT INITIALIZATION
    # ----------------------------------------------------------------------
    @action(detail=False, methods=["post"])
    def initialize_payment(self, request):
        """
        Prepare Paystack payment and include game name inside metadata.
        """
        try:
            user_id = request.data.get("user_id")
            amount = request.data.get("amount")
            plan = request.data.get("plan", "daily")
            game = (request.data.get("game") or "").lower()  # game name from frontend

            if not user_id or not amount:
                return Response({"error": "Missing user_id or amount"}, status=400)

            try:
                amount = int(amount)
            except ValueError:
                return Response({"error": "Invalid amount format"}, status=400)

            user = User.objects.filter(id=user_id).first()
            if not user:
                return Response({"error": "User not found"}, status=404)

            if not settings.PAYSTACK_SECRET_KEY:
                return Response(
                    {"error": "Paystack key not configured"},
                    status=500
                )

            paystack_amount = amount * 100  # naira → kobo
            callback_url = f"{settings.BACKEND_URL.rstrip('/')}/subscriptions/verify_payment/"

            payload = {
                "email": user.email or "test@vasnet.com",
                "amount": paystack_amount,
                "callback_url": callback_url,
                "metadata": {
                    "user_id": user.id,
                    "plan": plan,
                    "amount": amount,
                    "game": game,  # ensure game sent
                },
            }

            headers = {
                "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
                "Content-Type": "application/json",
            }

            print("🚀 Sending to Paystack:", payload)

            response = requests.post(
                "https://api.paystack.co/transaction/initialize",
                json=payload,
                headers=headers,
                timeout=10
            )

            print("🔹 Paystack response:", response.text)

            data = response.json()

            if response.status_code != 200 or not data.get("status"):
                return Response(
                    {"error": "Paystack initialization failed", "details": data},
                    status=400
                )

            return Response(data, status=200)

        except Exception as e:
            import traceback
            print("🔥 Initialize payment error:", e)
            traceback.print_exc()
            return Response({"error": str(e)}, status=500)

    # ----------------------------------------------------------------------
    #  LIST SUBSCRIPTIONS (ADMIN)
    # ----------------------------------------------------------------------
    def list(self, request):
        """
        Admin: GET /api/subscriptions/?user_id=&game=
        """
        user_id = request.query_params.get("user_id")
        game_param = request.query_params.get("game")

        qs = Subscription.objects.select_related("user").all().order_by("-created_at")

        if user_id:
            qs = qs.filter(user_id=user_id)

        if game_param:
            raw = game_param.strip().lower()

            if str(raw).isdigit():
                qs = qs.filter(user__current_game_id=int(raw))
            else:
                qs = qs.filter(user__current_game__name__iexact=raw)

        serializer = SubscriptionAdminSerializer(qs, many=True)
        return Response(serializer.data, status=200)

    # ----------------------------------------------------------------------
    #  CANCEL SUBSCRIPTION
    # ----------------------------------------------------------------------
    @action(detail=False, methods=["post"])
    def cancel(self, request):
        user_id = request.data.get("user_id")
        if not user_id:
            return Response({"error": "user_id is required"}, status=400)

        subscription = Subscription.objects.filter(user_id=user_id, is_active=True).first()
        if not subscription:
            return Response({"message": "No active subscription found"}, status=200)

        subscription.is_active = False
        subscription.is_cancelled = True
        subscription.expires_at = timezone.now()
        subscription.save(update_fields=['is_active', 'is_cancelled', 'expires_at'])

        return Response({"message": "Subscription cancelled successfully"}, status=200)


    # ----------------------------------------------------------------------
    #  NORMALIZE GAME NAME
    # ----------------------------------------------------------------------
    def normalize_game(self, name: str) -> str:
        """
        Converts:
            'SkillUp Naija' → 'skillup'
            'GOAL FEST'    → 'goalfest'
            'NaijaIQ'      → 'naijaiq'
        """
        if not name:
            return ""
        name = name.lower().strip()
        name = re.sub(r"[^a-z0-9]", "", name)
        return name


    # ----------------------------------------------------------------------
    #  VERIFY PAYSTACK PAYMENT
    # ----------------------------------------------------------------------
    @action(detail=False, methods=["get"])
    def verify_payment(self, request):
        try:
            reference = request.query_params.get("reference")
            if not reference:
                return Response({"error": "Missing reference"}, status=400)

            headers = {
                "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
                "Content-Type": "application/json",
            }

            response = requests.get(
                f"https://api.paystack.co/transaction/verify/{reference}",
                headers=headers
            )
            data = response.json()

            if response.status_code != 200 or not data.get("status"):
                return Response(
                    {"error": "Verification failed", "details": data},
                    status=400
                )

            tx = data.get("data", {})
            metadata = tx.get("metadata", {}) or {}

            user_id = metadata.get("user_id")
            plan = metadata.get("plan", "daily")
            amount_kobo = int(tx.get("amount", 0))
            amount_naira = amount_kobo / 100

            # ----------------------------------------
            # Resolve game from metadata or user
            # ----------------------------------------
            game_obj = None

            game_id = metadata.get("game_id")
            if game_id:
                game_obj = Game.objects.filter(id=game_id).first()

            if not game_obj:
                raw_game = metadata.get("game")
                if raw_game:
                    norm = self.normalize_game(raw_game)
                    game_obj = (
                        Game.objects.filter(name__icontains=raw_game).first()
                        or Game.objects.filter(name__icontains=norm).first()
                    )

            if not game_obj:
                user_game_id = (
                    User.objects.filter(id=user_id)
                    .values_list("current_game", flat=True)
                    .first()
                )
                game_obj = Game.objects.filter(id=user_game_id).first()

            if not game_obj:
                return Response({"error": "Game not found"}, status=400)

            # ----------------------------------------
            # Determine the frontend URL
            # ----------------------------------------
            normalized = self.normalize_game(game_obj.name)
            frontend = settings.FRONTEND_URLS.get(normalized)

            if not frontend:
                frontend = game_obj.domain

            if not frontend:
                frontend = "https://goalfest.ng"

            # ----------------------------------------
            # USER LOOKUP
            # ----------------------------------------
            user = User.objects.filter(id=user_id).first()
            if not user:
                return redirect(f"{frontend}/subscription/verify-success?status=failed")

            # ----------------------------------------
            # CANCELLATION CHECK
            # User is actively paying via Paystack = intentional resubscription
            # Reset cancelled flag if they previously cancelled
            # (Fix 2 — handled by deactivate_and_clear_cancelled below)
            # ----------------------------------------
            last_sub = Subscription.objects.filter(user=user).order_by('-created_at').first()
            if last_sub and last_sub.is_cancelled:
                print(f"PAYSTACK: {user.phone} resubscribing after cancellation — resetting cancelled flag")

            # ----------------------------------------
            # SUBSCRIPTION LOGIC
            # ----------------------------------------
            rp_added = int(amount_naira * 10)

            # Fix 4 — idempotency: if this reference was already processed
            # (by the webhook or a prior verify call), do not create again
            if reference and Subscription.objects.filter(payment_reference=reference).exists():
                existing = Subscription.objects.filter(payment_reference=reference).first()
                print(f"PAYSTACK VERIFY DUPLICATE: ref={reference}, sub_id={existing.id}")
                success_url = (
                    f"{frontend}/subscription/verify-success"
                    f"?status=success&amount={amount_naira}&rp={rp_added}&plan={plan}&duplicate=1"
                )
                return redirect(success_url)

            # Fix 2 — treat Paystack payment as (re)subscription: clear cancelled flags
            deactivate_and_clear_cancelled(user)

            now = timezone.now()
            if plan == "daily":
                expires_at = now + timedelta(hours=24)
            elif plan == "weekly":
                expires_at = now + timedelta(days=7)
            else:
                expires_at = now + timedelta(days=30)

            sub = Subscription.objects.create(
                user=user,
                plan_type=plan,
                amount=int(amount_naira),
                is_active=True,
                is_cancelled=False,  # ← always False on fresh Paystack payment
                expires_at=expires_at,
                channel='Paystack',
                payment_reference=reference or None,
            )
            print(f"PAYSTACK SUB CREATED: id={sub.id}, active={sub.is_active}, expires={sub.expires_at}")

            user.wallet_points += rp_added
            user.save(update_fields=["wallet_points"])

            Transaction.objects.create(
                user=user,
                score=rp_added,
                amount=amount_naira,
                difficulty=f"Subscription Top-up ({plan.title()})",
                created_at=timezone.now(),
            )

            RewardHistory.objects.create(
                user=user,
                description=f"Paystack top-up ({plan.title()} plan - ₦{amount_naira:,.0f})",
                points_earned=rp_added,
                points_spent=0,
                balance_after=user.wallet_points,
            )

            # ----------------------------------------
            # SUCCESS REDIRECT
            # ----------------------------------------
            success_url = (
                f"{frontend}/subscription/verify-success"
                f"?status=success&amount={amount_naira}&rp={rp_added}&plan={plan}"
            )
            return redirect(success_url)

        except Exception as e:
            print(f"PAYSTACK VERIFY ERROR: {e}")
            import traceback
            traceback.print_exc()
            return redirect("https://goalfest.ng/subscription/verify-success?status=failed")
            
        
        
@csrf_exempt
def paystack_webhook(request):
    """
    Fix 4 — full Paystack webhook implementation.
    On charge.success, creates the Subscription and credits the wallet using
    reference/amount/metadata, idempotent on the payment reference so a
    duplicate event (or the browser verify_payment callback) never
    double-creates.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        record_webhook_event('Paystack', {"_raw": request.body.decode('utf-8', errors='replace')[:2000]}, outcome='invalid_json')
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    event_row = record_webhook_event('Paystack', payload)

    signature = request.headers.get("X-Paystack-Signature")
    secret = (settings.PAYSTACK_SECRET_KEY or '').encode()
    if not secret:
        finish_webhook_event(event_row, 'missing_secret')
        return JsonResponse({"status": "ignored"}, status=200)
    computed = hmac.new(secret, request.body, hashlib.sha512).hexdigest()
    if not hmac.compare_digest(computed, str(signature or '')):
        finish_webhook_event(event_row, 'invalid_signature')
        return JsonResponse({"status": "ignored"}, status=200)

    event_type = payload.get("event")
    data = payload.get("data", {}) or {}

    if event_type != "charge.success":
        finish_webhook_event(event_row, f'ignored_{event_type or "unknown"}')
        return JsonResponse({"status": "ignored"}, status=200)

    reference = data.get("reference")
    if not reference:
        finish_webhook_event(event_row, 'missing_reference')
        return JsonResponse({"status": "ignored", "reason": "missing reference"}, status=200)

    # Idempotency — a Subscription with this reference must only ever exist once
    if Subscription.objects.filter(payment_reference=reference).exists():
        finish_webhook_event(event_row, 'duplicate_ignored')
        return JsonResponse({"status": "duplicate_ignored"}, status=200)

    amount_naira = int(data.get("amount", 0)) / 100
    metadata = data.get("metadata", {}) or {}
    if not isinstance(metadata, dict):
        metadata = {}

    user_id = metadata.get("user_id")
    plan = metadata.get("plan") or "daily"
    game_meta = metadata.get("game") or ""

    user = User.objects.filter(id=user_id).first() if user_id else None

    # Fall back to the email Paystack charged, then the user's current game
    if not user:
        email = data.get("customer", {}).get("email")
        user = User.objects.filter(email__iexact=email).first() if email else None
    if not user:
        finish_webhook_event(event_row, 'user_not_found')
        return JsonResponse({"status": "ignored", "reason": "user not found"}, status=200)

    game_obj = None
    if game_meta:
        norm = re.sub(r"[^a-z0-9]", "", str(game_meta).lower().strip())
        alias = GAME_ALIASES.get(norm, game_meta)
        game_obj = (
            Game.objects.filter(name__iexact=game_meta).first()
            or Game.objects.filter(name__iexact=alias).first()
        )
    if not game_obj:
        game_obj = user.current_game or Game.objects.first()

    if not game_obj:
        finish_webhook_event(event_row, 'game_not_found')
        return JsonResponse({"status": "ignored", "reason": "game not found"}, status=200)

    if plan not in ("daily", "weekly", "monthly"):
        plan = "daily"

    rp_added = int(amount_naira * 10)
    now = timezone.now()
    if plan == "daily":
        expires_at = now + timedelta(hours=24)
    elif plan == "weekly":
        expires_at = now + timedelta(days=7)
    else:
        expires_at = now + timedelta(days=30)

    # Fix 2 — successful payment is a (re)subscription: clear cancelled flags
    deactivate_and_clear_cancelled(user)

    Subscription.objects.create(
        user=user,
        plan_type=plan,
        amount=int(amount_naira),
        is_active=True,
        is_cancelled=False,
        expires_at=expires_at,
        channel='Paystack',
        payment_reference=reference,
    )

    # Credit wallet
    user.wallet_points += rp_added
    user.save(update_fields=["wallet_points"])

    Transaction.objects.create(
        user=user,
        game=game_obj.name.lower().replace(' ', ''),
        amount=amount_naira,
        score=rp_added,
        difficulty=f"Paystack Subscription Top-up ({plan.title()})",
        created_at=now,
        metadata={"paystack_reference": reference},
    )

    RewardHistory.objects.create(
        user=user,
        description=f"Paystack top-up ({plan.title()} plan - ₦{amount_naira:,.0f})",
        points_earned=rp_added,
        points_spent=0,
        balance_after=user.wallet_points,
    )

    finish_webhook_event(event_row, 'success')
    return JsonResponse({"status": "success"}, status=200)


@csrf_exempt
def bbc_datasync_webhook(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    # Fix 5 — audit every delivery before any validation
    event_row = record_webhook_event('BBC', payload)

    # 1. Verify successful charge
    if payload.get("resultCode") != "0" or payload.get("result") != "Success":
        print(f"BBC NON-SUCCESS: resultCode={payload.get('resultCode')}, result={payload.get('result')}, operationId={payload.get('operationId')}, phone={payload.get('callingParty')}")
        finish_webhook_event(event_row, 'non_success')
        return JsonResponse({"status": "ignored", "reason": "Charge not successful"}, status=200)

    # 2. Extract Data
    bbc_phone = payload.get("callingParty")
    raw_plan_id = payload.get("appliedPlan", "")

    if not bbc_phone or not raw_plan_id:
        finish_webhook_event(event_row, 'missing_params')
        return JsonResponse({"status": "ignored", "reason": "Missing required parameters"}, status=200)
    
    
    # ── Unsubscription operationIds ──
    UNSUBSCRIBE_OPERATION_IDS = {
        'ACI', 'SCI', 'GCI', 'ACE', 'SCE', 'GCE', 'BCE', 
        'PCI', 'PCE', 'RD', 'YD', 'GD', 'PD', 'SAC', 'BCI'
    }

    operation_id = payload.get('operationId', '')

    if operation_id in UNSUBSCRIBE_OPERATION_IDS:
        normalized_phone = normalize_bbc_phone(payload.get('callingParty', ''))
        print(f"BBC UNSUBSCRIPTION: phone={normalized_phone}, operationId={operation_id}, plan={raw_plan_id}")

        # Resolve plan info here since plan_data not yet defined
        base_id = raw_plan_id.split('_')[0]
        unsub_plan_info = BBC_PLAN_MAP.get(base_id)

        if unsub_plan_info:
            unsub_game_name = unsub_plan_info["game"]
            unsub_game_slug = unsub_plan_info["game_slug"]
            game_obj = Game.objects.filter(name__iexact=unsub_game_name).first()

            if game_obj:
                user = User.objects.filter(
                    phone=normalized_phone,
                    current_game=game_obj
                ).first()

                if user:
                    Subscription.objects.filter(
                        user=user, is_active=True
                    ).update(is_cancelled=True, is_active=False)

                    from ads.models import AdsClick
                    AdsClick.objects.filter(
                        phone_number=normalized_phone,
                        game=unsub_game_slug
                    ).update(unsubscribed=True, date_unsubscribed=timezone.now())

                    print(f"BBC UNSUBSCRIPTION PROCESSED: {normalized_phone} → {unsub_game_name}")
                    
                    # Record unsubscription event
                    from core.models import UnsubscriptionEvent
                    UnsubscriptionEvent.objects.get_or_create(
                        phone=normalized_phone,
                        game=game_obj,
                        unsubscribed_at__date=timezone.now().date(),
                        defaults={
                            'game_slug': unsub_game_slug,
                            'operation_id': operation_id,
                            'source': 'BBC',
                            'unsubscribed_at': timezone.now(),
                        }
                    )
                    
                else:
                    print(f"BBC UNSUBSCRIPTION: User not found for {normalized_phone} ({unsub_game_name})")
            else:
                print(f"BBC UNSUBSCRIPTION: Game not found for {base_id}")
        else:
            print(f"BBC UNSUBSCRIPTION: Unknown plan {raw_plan_id}")

        finish_webhook_event(event_row, 'unsubscription_processed')
        return JsonResponse({"status": "unsubscription_processed"}, status=200)


    # 3. Parse plan_id — handle fallback charge suffixes
    # Normal:   23410220000051598
    # Fallback: 23410220000051598_R_F_6_H (R/F=Renewal/First, P=Partial, 6=hours, H=Hours)
    base_plan_id = raw_plan_id
    fallback_hours = None
    is_fallback = False

    if '_' in raw_plan_id:
        parts = raw_plan_id.split('_')
        base_plan_id = parts[0]
        is_fallback = True
        # Extract the hours value — numeric part before 'H'
        for part in parts[1:]:
            if part.isdigit():
                fallback_hours = part
                break

    plan_data = BBC_PLAN_MAP.get(base_plan_id)
    print(f"BBC FULL PAYLOAD: {payload}")
    print(f"BBC WEBHOOK: phone={bbc_phone}, plan_id={raw_plan_id}, base={base_plan_id}, fallback_hours={fallback_hours}, plan_data={plan_data}")

    if not plan_data:
        # Fix 6 — unknown appliedPlan is data, not an error. A 400 may make
        # BBC stop retrying; store the raw event and return 200 so the map
        # can be updated from real payloads later.
        print(f"BBC UNKNOWN PLAN: appliedPlan={raw_plan_id}, phone={bbc_phone}")
        finish_webhook_event(event_row, 'unknown_plan')
        return JsonResponse({"status": "ignored", "reason": "Unknown appliedPlan ID"}, status=200)

    game_name = plan_data["game"]
    game_slug = plan_data["game_slug"]
    plan_type = plan_data["plan"]

    # ── Determine actual charged amount ──
    # NOTE: MTN applies a free first-day trial for NaijaIQ and MathSolve.
    # operationId == 'SN' ("Subscriber New Activation") is the trial/signup
    # event — no money has moved yet. Every other operationId in the
    # renewal/modification category (YR, PN, GR, RR, etc.) only occurs to a
    # subscriber who is already past that first activation, i.e. a real
    # charge has happened. This does NOT apply to games without the trial
    # policy — only naijaiq/mathsolve get the free-trial treatment.
    FREE_TRIAL_GAMES = {"naijaiq", "mathsolve"}
    is_free_trial_event = (operation_id == "SN") and (game_slug in FREE_TRIAL_GAMES)

    if is_free_trial_event:
        amount_naira = 0
        print(f"BBC FREE TRIAL: {bbc_phone} → {game_slug} Day-1 signup (SN), recording ₦0")
    else:
        # Read chargeAmount directly from BBC payload — most accurate source
        # Falls back to plan map + fallback suffix detection if not present
        charge_amount_raw = payload.get("chargeAmount")
        if charge_amount_raw:
            try:
                amount_naira = int(float(charge_amount_raw))
                if is_fallback:
                    print(f"BBC FALLBACK: {fallback_hours}hrs → ₦{amount_naira} (plan={plan_type}, from chargeAmount)")
            except (ValueError, TypeError):
                amount_naira = plan_data["amount"]
        elif is_fallback and fallback_hours:
            plan_fallback_map = FALLBACK_DURATION_MAP.get(plan_type, {})
            amount_naira = plan_fallback_map.get(fallback_hours, plan_data["amount"])
            print(f"BBC FALLBACK: {fallback_hours}hrs → ₦{amount_naira} (plan={plan_type})")
        else:
            amount_naira = plan_data["amount"]

    rp_added = int(amount_naira * 10)

    # 4. Normalize phone and find game
    normalized_phone = normalize_bbc_phone(bbc_phone)
    game_obj = Game.objects.filter(name__iexact=game_name).first()

    # 5. IDEMPOTENCY CHECK — sequenceNo only (Fix 1)
    sequence_no = str(payload.get("sequenceNo", ""))

    if sequence_no and Transaction.objects.filter(
        metadata__bbc_sequence_no=sequence_no
    ).exists():
        print(f"BBC DUPLICATE IGNORED: sequenceNo={sequence_no} already processed")
        finish_webhook_event(event_row, 'duplicate_ignored')
        return JsonResponse({"status": "duplicate_ignored"}, status=200)

    # 6. Find or create user
    user = User.objects.filter(phone=normalized_phone, current_game=game_obj).first()

    if not user:
        unique_username = f"{normalized_phone}_{game_name.lower().replace(' ', '')}"
        user = User.objects.create(
            username=unique_username,
            phone=normalized_phone,
            email=f"{normalized_phone}@mtn.ng",
            current_game=game_obj,
            wallet_points=300
        )
        Transaction.objects.create(
            user=user,
            score=300,
            difficulty="Automated MTN Signup Bonus",
            created_at=timezone.now(),
        )

    # 7. Fix 1 — the active-subscription guard is REMOVED. A successful charge
    # (renewal, early renewal, or fallback partial charge) must always be
    # recorded. Fix 2 — a charge for a previously cancelled user is a
    # resubscription: deactivate old rows and clear is_cancelled.
    deactivate_and_clear_cancelled(user)

    now = timezone.now()
    validity_days = int(payload.get("validityDays", 1))
    validity_type = payload.get("validityType", "DD")

    if validity_type == "HH":
        expires_at = now + timedelta(hours=validity_days)
    else:
        expires_at = now + (
            timedelta(days=1)  if plan_type == "daily" else
            timedelta(days=7)  if plan_type == "weekly" else
            timedelta(days=30)
        )

    Subscription.objects.create(
        user=user,
        plan_type=plan_type,
        amount=amount_naira,
        is_active=True,
        is_cancelled=False,
        expires_at=expires_at,
        operation_id=operation_id,
        bearer_id=payload.get("bearerId", ""),
        ren_flag=payload.get("renFlag", ""),
        channel='BBC',
    )

    # 9. Credit wallet
    user.wallet_points += rp_added
    user.save(update_fields=["wallet_points"])

    Transaction.objects.create(
        user=user,
        game=game_slug,
        amount=amount_naira,
        score=rp_added,
        difficulty=f"BBC Airtime Top-up ({plan_type.title()})",
        created_at=timezone.now(),
        metadata={"bbc_sequence_no": sequence_no}
    )

    RewardHistory.objects.create(
        user=user,
        description=f"MTN Airtime top-up ({plan_type.title()} plan - ₦{amount_naira})",
        points_earned=rp_added,
        points_spent=0,
        balance_after=user.wallet_points,
    )
    
    
    # ── Fire postback for BBC renewals if user came from a tracked click ──
    try:
        from ads.models import AdsClick
        from ads.views import fire_postback

        # Match by phone + game (same user, same game)
        ads_click = AdsClick.objects.filter(
            phone_number__in=[normalized_phone, bbc_phone],
            game=plan_data['game_slug'],
        ).order_by('-date_created').first()

        if ads_click:
            if not ads_click.converted:
                # First time conversion via BBC
                ads_click.converted          = True
                ads_click.converted_at       = timezone.now()
                ads_click.phone_number       = normalized_phone
                ads_click.amount_played      = amount_naira
                ads_click.amount_paid        = amount_naira
                ads_click.number_of_renewals = 0
                ads_click.is_new_user        = True
                ads_click.game_type          = f"{plan_data['game_slug'].upper()} {plan_type.upper()} AUTO"
                ads_click.last_updated       = timezone.now()
                ads_click.save(update_fields=[
                    'converted', 'converted_at', 'phone_number',
                    'amount_played', 'amount_paid', 'number_of_renewals',
                    'is_new_user', 'game_type', 'last_updated'
                ])
                fire_postback(ads_click)
                print(f"BBC POSTBACK FIRED: click_id={ads_click.click_id}, new user")
            else:
                    # Renewal — update existing record, don't fire postback
                    ads_click.number_of_renewals += 1
                    ads_click.amount_paid += amount_naira  # running total of actual charges
                    # ads_click.amount_played = amount_naira  # latest charged amount
                    ads_click.is_new_user = False
                    ads_click.last_updated = timezone.now()
                    ads_click.save(update_fields=[
                        'number_of_renewals', 'amount_paid', 'amount_played',
                        'is_new_user', 'last_updated'
                    ])
                    print(f"BBC RENEWAL RECORDED: click_id={ads_click.click_id}, renewals={ads_click.number_of_renewals}, amount_played=₦{amount_naira}, amount_paid=₦{ads_click.amount_paid}")
        else:
            print(f"BBC POSTBACK: No tracked click found for {normalized_phone} ({plan_data['game_slug']}/{plan_type})")

    except Exception as e:
        print(f"BBC POSTBACK ERROR: {str(e)}")
        import traceback
        traceback.print_exc()

    sub_type = "NEW" if operation_id == "SN" else "RENEWAL"
    bearer = payload.get("bearerId", "")
    print(f"BBC SUCCESS: {normalized_phone} → {game_name} ({plan_type}), +{rp_added}pts, operationId={operation_id} ({sub_type}), bearer={bearer}")
    finish_webhook_event(event_row, 'success')
    return JsonResponse({"status": "success"}, status=200)


@csrf_exempt
def bbc_mo_sms_webhook(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    # Fix 5 — audit every MO SMS delivery
    event_row = record_webhook_event('SMS', payload)

    bbc_phone = payload.get("senderAddress", payload.get("callingParty", ""))
    message = payload.get("message", payload.get("keyword", "")).strip().upper()
    
    normalized_phone = normalize_bbc_phone(bbc_phone)

    # FLOW 1: UNSUBSCRIPTION (STOP)
    if message == "STOP":
        users = User.objects.filter(phone=normalized_phone)
        for user in users:
            Subscription.objects.filter(
                user=user, is_active=True
            ).update(is_active=False, is_cancelled=True)
        print(f"USSD CANCELLATION: {normalized_phone} cancelled via *305#")
        finish_webhook_event(event_row, 'stop')
        return JsonResponse({"status": "unsubscribed"}, status=200)

    # FLOW 2: SUBSCRIPTION KEYWORDS
    elif message in BBC_KEYWORD_MAP:
        plan_details = BBC_KEYWORD_MAP[message]
        
        sp_id = "vasnet_sub"
        raw_password = os.getenv('BBC_SP_PASSWORD', '')
        timestamp = datetime.utcnow().strftime('%Y%m%d%H%M%S')
        sp_password = generate_bbc_auth_hash(sp_id, raw_password, timestamp)

        headers = {
            "Content-Type": "application/json",
            "spId": sp_id,
            "spPassword": sp_password,
            "timeStamp": timestamp
        }

        subscription_payload = {
            "msisdn": bbc_phone,
            "serviceId": plan_details["serviceId"],
            "productId": plan_details["productId"],
            "amount": plan_details["amount"],
            "channelId": 2, 
            "transactionId": f"VASNET_{uuid.uuid4().hex[:16]}"
        }

        try:
            response = requests.post(
                "https://agt.broadbased.net/downstream/app/json/vas/initiateSubscription",
                json=subscription_payload,
                headers=headers,
                timeout=15  # slightly longer
            )
            
            if response.status_code == 200:
                return JsonResponse({"status": "subscription initiated"}, status=200)
            else:
                print(f"BBC Initiation Failed: {response.text}")
                return JsonResponse({"status": "failed to initiate", "detail": response.text}, status=200)
                
        except requests.exceptions.Timeout:
            print(f"BBC API Timeout: agt.broadbased.net took too long to respond")
            return JsonResponse({"status": "timeout", "detail": "BBC server did not respond in time"}, status=200)

        except requests.exceptions.RequestException as e:
            print(f"BBC API Request Error: {e}")
            return JsonResponse({"error": "Network error calling BBC"}, status=200)

    # FLOW 3: WRONG KEYWORD FALLBACK HANDLER
    else:
        print(f"Handling wrong keyword: '{message}' from MSISDN: {bbc_phone}")
        
        sp_id = "vasnet_sms"
        raw_password = os.getenv('BBC_SP_PASSWORD', '')
        timestamp = datetime.utcnow().strftime('%Y%m%d%H%M%S')
        sp_password = generate_bbc_auth_hash(sp_id, raw_password, timestamp)

        # 1. Get a valid serviceCode. 
        first_keyword = next(iter(BBC_KEYWORD_MAP))
        service_code = BBC_KEYWORD_MAP[first_keyword]["serviceId"]

        # 2. MATCH THE DOCUMENTATION STRUCTURE EXACTLY
        sms_payload = {
            "network": "MTN",
            "msisdn": bbc_phone,
            "serviceCode": "13999",
            "message": "Invalid keyword. For MathSolve: Send MSD/MSW/MSM to 13999, For NaijaIQ: Send NJD/NJW/NJM to 13999, For SkillUp Naija: Send SND/SNW/SNM to 13999, for GoalFest: Send GFD/GFW/GFM to 13999.",
            "keyword": message,
            "messageId": f"VASNET_ERR_{uuid.uuid4().hex[:16]}",
        }
        
        # 3. Headers stay as is (BBC needs these for Auth)
        headers = {
            "Content-Type": "application/json",
            "spId": sp_id,
            "spPassword": sp_password,
            "timeStamp": timestamp
        }

        try:
            sms_response = requests.post(
                "https://agt.broadbased.net/downstream/app/json/sms/sendSmsRequest",
                json=sms_payload,
                headers=headers,
                timeout=10
            )
            print(f"BBC Response: {sms_response.status_code} | {sms_response.text}") 
        except requests.exceptions.RequestException as e:
            print(f"Failed to transmit: {e}")

        return JsonResponse({"status": "wrong keyword handled"}, status=200)



# ==========================================
# EVINA WEB BILLING INTEGRATION
# ==========================================

@csrf_exempt
def evina_datasync_webhook(request):
    """
    Catches the background payment confirmation from Evina.
    Only processes payloads where activation == '1' (successful charge).
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body)
        print(f"EVINA DATASYNC PAYLOAD: {payload}")
        print(f"EVINA DATASYNC HEADERS: method={request.method}, {dict(request.headers)}")

        # Fix 5 — audit every delivery before any validation
        event_row = record_webhook_event('Evina', payload)
        
        msisdn      = payload.get('msisdn', '')
        activation  = str(payload.get('activation', '0'))
        description = payload.get('description', '')
        product_id  = str(payload.get('productID', ''))
        trx_id      = payload.get('trxId', '')

        # Look up trfsrc from AdsClick record
        from ads.models import AdsClick as AdsClickModel
        ads_click_record = AdsClickModel.objects.filter(evina_trx_id=trx_id).first()
        trfsrc_used = ads_click_record.source if ads_click_record else 'vasnet'

        if activation != '1':
            print(f"EVINA IGNORED: activation={activation}, description={description}, trxId={trx_id}, trfsrc={trfsrc_used}")
            finish_webhook_event(event_row, f'non_success_{activation}')
            return JsonResponse({"status": "ignored", "reason": description}, status=200)

        # Resolve game and plan from productID
        plan_info = BBC_PLAN_MAP.get(product_id)
        if not plan_info:
            print(f"EVINA: Unknown productID: {product_id}")
            finish_webhook_event(event_row, 'unknown_product')
            return JsonResponse({"status": "unknown_product"}, status=200)

        game_name    = plan_info["game"]
        game_slug_db = plan_info["game_slug"]
        plan_type    = plan_info["plan"]

        # Normalize phone
        normalized_phone = normalize_bbc_phone(msisdn)
        game_obj = Game.objects.filter(name__iexact=game_name).first()

        if not game_obj:
            print(f"EVINA: Game not found in DB: {game_name}")
            finish_webhook_event(event_row, 'game_not_found')
            return JsonResponse({"status": "received"}, status=200)

        # Idempotency check by trxId
        if Transaction.objects.filter(metadata__evina_trx_id=trx_id).exists():
            print(f"EVINA DUPLICATE IGNORED: trxId={trx_id}")
            finish_webhook_event(event_row, 'duplicate_ignored')
            return JsonResponse({"status": "duplicate_ignored"}, status=200)

        # Find or create user
        unique_username = f"{normalized_phone}_{game_slug_db}"
        user, created = User.objects.get_or_create(
            phone=normalized_phone,
            current_game=game_obj,
            defaults={
                'username': unique_username,
                'email': f"{normalized_phone}@{game_slug_db}.ng",
                'wallet_points': 300,
            }
        )

        # ── Free-trial detection ──
        # Same proxy used in the mFilterIt handlers: Evina's payload has no field
        # distinguishing trial vs real charge either, so "does this user already
        # have ANY Subscription for this game" identifies their very first-ever
        # subscribe event — what MTN's free trial applies to for naijaiq/mathsolve.
        FREE_TRIAL_GAMES = {"naijaiq", "mathsolve"}
        is_first_ever_for_game = not Subscription.objects.filter(user=user).exists()
        is_free_trial_event = is_first_ever_for_game and (game_slug_db in FREE_TRIAL_GAMES)

        if is_free_trial_event:
            amount_naira = 0
            print(f"EVINA FREE TRIAL: {normalized_phone} → {game_slug_db} Day-1 signup, recording ₦0")
        else:
            amount_naira = plan_info["amount"]

        rp_added = amount_naira * 10
        now = timezone.now()

        if created:
            Transaction.objects.create(
                user=user,
                score=300,
                difficulty="Evina MTN Signup Bonus",
                created_at=now,
            )
            RewardHistory.objects.create(
                user=user,
                description="Welcome bonus on Evina registration",
                points_earned=300,
                points_spent=0,
                balance_after=user.wallet_points,
            )

        # ── BBC duplicate check ──
        # Fix 3 — check whether BBC actually recorded the charge (by looking
        # for a BBC WebhookEvent with outcome='success' for this phone in the
        # last 48h AND an active subscription), not just a time window.
        now = timezone.now()
        already_bbc = bbc_recorded_charge(user, now, window_hours=48)

        billing_recorded = False

        if already_bbc:
            print(f"EVINA SKIPPED (BBC ALREADY RECORDED): {normalized_phone} → {game_slug_db}")
            # Still record a zero-value channel marker so gateway/channel
            # breakdown charts correctly attribute this conversion to Evina
            # (the gateway the user actually checked out through), without
            # duplicating wallet points or the Subscription/revenue row —
            # BBC already owns those for this conversion.
            Transaction.objects.create(
                user=user,
                score=0,
                amount=0,
                difficulty=f"Evina MTN Top-up ({plan_type.title()})",
                created_at=now,
                metadata={"evina_trx_id": trx_id, "deferred_to_bbc": True},
            )
        else:
            # Fix 2 — treat new charge as (re)subscription: clear cancelled flag
            deactivate_and_clear_cancelled(user)

            expires_at = now + (
                timedelta(hours=24) if plan_type == "daily" else
                timedelta(days=7)   if plan_type == "weekly" else
                timedelta(days=30)
            )

            Subscription.objects.create(
                user=user,
                plan_type=plan_type,
                amount=amount_naira,
                is_active=True,
                is_cancelled=False,
                expires_at=expires_at,
                channel='Evina',
            )

            # Credit wallet
            user.wallet_points += rp_added
            user.save(update_fields=["wallet_points"])

            Transaction.objects.create(
                user=user,
                score=rp_added,
                amount=amount_naira,
                difficulty=f"Evina MTN Top-up ({plan_type.title()})",
                created_at=now,
                metadata={"evina_trx_id": trx_id},
            )

            RewardHistory.objects.create(
                user=user,
                description=f"Evina MTN top-up ({plan_type.title()} plan - ₦{amount_naira})",
                points_earned=rp_added,
                points_spent=0,
                balance_after=user.wallet_points,
            )

            billing_recorded = True

        # ── Fire postback if this conversion came from a tracked click ──
        # Runs regardless of billing_recorded — publishers get credited whether
        # it's a free trial, a real charge, or a charge BBC already recorded.
        # amount_naira is the correctly-determined real figure (0 for trial), so
        # ads-table revenue stays accurate either way.
        try:
            # Match by phone + game (one record per user per game)
            ads_click = AdsClick.objects.filter(
                phone_number__in=[normalized_phone, msisdn],
                game=game_slug_db,
            ).order_by('-date_created').first()

            # Fallback: match by evina_trx_id (first conversion, phone not yet known)
            if not ads_click:
                ads_click = AdsClick.objects.filter(
                    evina_trx_id=trx_id,
                ).first()

            # Second fallback: match by game/plan where phone is empty
            if not ads_click:
                ads_click = AdsClick.objects.filter(
                    phone_number__isnull=True,
                    converted=False,
                    game=game_slug_db,
                    plan=plan_type,
                ).order_by('-date_created').first()

            if ads_click:
                now = timezone.now()

                if not ads_click.converted:
                    # First time conversion — new user
                    ads_click.converted          = True
                    ads_click.converted_at       = now
                    ads_click.phone_number       = normalized_phone
                    ads_click.amount_played      = amount_naira
                    ads_click.amount_paid        = amount_naira
                    ads_click.number_of_renewals = 0
                    ads_click.is_new_user        = True
                    ads_click.game_type          = f"{game_slug_db.upper()} {plan_type.upper()} AUTO"
                    ads_click.last_updated       = now
                    ads_click.save(update_fields=[
                        'converted', 'converted_at', 'phone_number',
                        'amount_played', 'amount_paid', 'number_of_renewals',
                        'is_new_user', 'game_type', 'last_updated'
                    ])
                    fire_postback(ads_click)
                    print(f"EVINA POSTBACK FIRED: click_id={ads_click.click_id}, game={game_slug_db}, new user, renewals={ads_click.number_of_renewals}, amount_paid={ads_click.amount_paid}")
                else:
                    # Existing user — update renewals but don't fire postback
                    ads_click.number_of_renewals += 1
                    ads_click.amount_paid += amount_naira  # running total of actual charges
                    # ads_click.amount_played = amount_naira  # latest charged amount
                    ads_click.is_new_user = False
                    ads_click.last_updated = timezone.now()
                    ads_click.save(update_fields=[
                        'number_of_renewals', 'amount_paid', 'amount_played',
                        'is_new_user', 'last_updated'
                    ])
                    print(f"EVINA POSTBACK SKIPPED: {normalized_phone} is existing user, renewals={ads_click.number_of_renewals}, amount_played=₦{amount_naira}, amount_paid=₦{ads_click.amount_paid}")
            else:
                print(f"EVINA POSTBACK: No tracked click found for {normalized_phone} ({game_slug_db}/{plan_type})")

        except Exception as e:
            print(f"EVINA POSTBACK ERROR: {str(e)}")
            import traceback
            traceback.print_exc()

        print(f"EVINA SUCCESS: {normalized_phone} → {game_name} ({plan_type}), +{rp_added}pts, trfsrc={trfsrc_used}")
        finish_webhook_event(event_row, 'success')
        return JsonResponse({"status": "success"}, status=200)

    except Exception as e:
        print(f"EVINA DATASYNC ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        return JsonResponse({"status": "received"}, status=200)


@csrf_exempt
def evina_success_redirect(request, game_slug):
    """
    Catches the Evina success redirect, authenticates the user, 
    and sends them to the correct game's domain.
    """
    if request.method == "GET":
        msisdn = request.META.get('HTTP_MSISDN') or request.META.get('HTTP_X_MSISDN')
        
        if not msisdn:
            # If header is missing, we still need to know which error page to send them to!
            fallback_error_domains = {
                'naijaiq': 'https://naijaiq.ng',
                'skillup': 'https://skillupnaija.ng',
                'goalfest': 'https://goalfest.ng',
                'mathsolve': 'https://mathsolve.ng'
            }
            error_base = fallback_error_domains.get(game_slug, 'https://naijaiq.ng')
            return redirect(f'{error_base}/evina-error.html')

        # Clean the number
        if msisdn.startswith('0'):
            msisdn = '234' + msisdn[1:]
        elif not msisdn.startswith('234'):
            msisdn = '234' + msisdn

        # Find or create user
        # 1. Grab the actual game object using the alias map
        game_name_in_db = GAME_ALIASES.get(game_slug, game_slug)
        game_obj = Game.objects.filter(name__iexact=game_name_in_db).first()

        # 2. Make the username globally unique by attaching the game slug (e.g., "2348012345678_mathsolve")
        unique_username = f"{msisdn}_{game_slug}"

        # 3. Find or create user strictly for THIS game
        user, created = User.objects.get_or_create(
            phone=msisdn,
            current_game=game_obj,
            defaults={
                'username': unique_username, 
                'wallet_points': 0
            }
        )

        # Generate Token
        refresh = RefreshToken.for_user(user)
        access_token = str(refresh.access_token)

        # MAP THE DOMAINS
        game_domains = {
            'naijaiq':      'https://naijaiq.ng',
            'skillup':      'https://skillupnaija.ng',
            'skillupnaija': 'https://skillupnaija.ng',
            'goalfest':     'https://goalfest.ng',
            'mathsolve':    'https://mathsolve.ng',
            'solvemath':    'https://mathsolve.ng',
        }

        # Look up the domain based on the URL parameter. Default to NaijaIQ if not found.
        base_url = game_domains.get(game_slug, 'https://naijaiq.ng')
        
        # Build the final URL and send them on their way!
        frontend_game_url = f"{base_url}/index.html?evina_token={access_token}&user_id={user.id}"
        
        return redirect(frontend_game_url)

    return JsonResponse({"error": "Method not allowed"}, status=405)


# ==========================================
# EVINA CHECKOUT ENTRY POINT (Campaign Gateway)
# ==========================================

# Your universal traffic source identifier assigned by Evina/MTN
# Confirm the exact string with Evina — this is what they registered for VASNET
EVINA_TRFSRC = "vasnet"

# Per-game, per-plan Evina checkout URLs (as given by MTN after integration)
EVINA_CAMPAIGN_MAP = {
    "goalfest": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/937/goalfest-17c27",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/938/goalfest-17c27-1776",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/939/goalfest-17c27-1777",
    },
    "skillup": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/940/skillup-naija-5c049",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/941/skillup-naija-5c049-1779",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/942/skillup-naija-5c049-1780",
    },
    "naijaiq": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/943/naijaiq-192fc",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/944/naijaiq-192fc-1782",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/945/naijaiq-192fc-1783",
    },
    "mathsolve": {
        "daily":   "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/970/solve-math-8fecb",
        "weekly":  "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/971/solve-math-8fecb-1812",
        "monthly": "http://checkout.mtn-ng.dcbprotect.com/v3/lp/mtn-ng/972/solve-math-8fecb-1813",
    },
}


@api_view(['GET'])
@permission_classes([AllowAny])
def evina_goto(request, game_slug, plan):
    """
    Public entry point for all Evina/DCBProtect campaigns.

    Generates a unique trxId per click, appends mandatory trfsrc,
    then redirects the user to the correct Evina checkout page.

    This URL is what gets shared in ads, SMS, WhatsApp, social media etc.
    Example: https://api.vasnet.ng/evina/goto/goalfest/daily/
             https://api.vasnet.ng/evina/goto/skillup/weekly/

    Optional ?source= override for per-channel tracking:
    Example: https://api.vasnet.ng/evina/goto/goalfest/daily/?source=whatsapp
    """
    game_slug = game_slug.lower().strip()
    plan = plan.lower().strip()

    game_plans = EVINA_CAMPAIGN_MAP.get(game_slug)
    if not game_plans:
        return JsonResponse({"error": f"Invalid game: {game_slug}"}, status=400)

    base_checkout_url = game_plans.get(plan)
    if not base_checkout_url:
        return JsonResponse({"error": f"Invalid plan '{plan}' for game '{game_slug}'. Use: daily, weekly, monthly"}, status=400)

    # Unique transaction ID for this specific click
    trx_id = str(uuid.uuid4())

    # Universal trfsrc — override only if explicitly passed (e.g. for per-channel tracking)
    trfsrc = request.GET.get('source', EVINA_TRFSRC)

    evina_url = f"{base_checkout_url}?trxId={trx_id}&trfsrc={trfsrc}"

    print(f"EVINA GOTO: game={game_slug}, plan={plan}, trxId={trx_id}, trfsrc={trfsrc}")
    print(f"Redirecting to: {evina_url}")

    return redirect(evina_url)
    



@api_view(['GET'])
@permission_classes([AllowAny])
def mtn_direct_login(request):
    msisdn = (
        request.headers.get('X-MSISDN') or
        request.headers.get('x-msisdn') or
        request.META.get('HTTP_X_MSISDN') or
        request.META.get('HTTP_MSISDN') or
        request.GET.get('msisdn')
    )

    game_slug = request.GET.get('game', 'skillup').strip().lower()

    print(f"--- AUTO-LOGIN --- Game: {game_slug} | MSISDN: {msisdn}")
    print(f"Headers: {dict(request.headers)}")

    # No MSISDN detected — return a clear failure so frontend shows register form
    if not msisdn:
        return Response(
            {"error": "No MSISDN detected", "show_register": True},
            status=status.HTTP_200_OK  # 200 so frontend can read the body
        )

    normalized_phone = normalize_bbc_phone(msisdn)
    game_name_in_db = GAME_ALIASES.get(game_slug, game_slug)
    game_obj = Game.objects.filter(name__iexact=game_name_in_db).first()

    if not game_obj:
        return Response({"error": f"Invalid game: {game_slug}"}, status=400)

    unique_username = f"{normalized_phone}_{game_slug}"
    user, created = User.objects.get_or_create(
        phone=normalized_phone,
        current_game=game_obj,
        defaults={
            'username': unique_username,
            'email': f"{normalized_phone}@{game_slug}.ng",
            'wallet_points': 300
        }
    )
    
    # Log signup bonus for brand new users
    if created:
        Transaction.objects.create(
            user=user,
            score=300,
            difficulty="Automated MTN Signup Bonus",
            created_at=timezone.now(),
        )
        RewardHistory.objects.create(
            user=user,
            description="Welcome bonus on first MTN auto-login",
            points_earned=300,
            points_spent=0,
            balance_after=user.wallet_points,
        )

    # Sweep any pending BBC payment
    pending_record = PendingBBCPayment.objects.filter(
        phone=normalized_phone, game=game_obj
    ).first()
    if pending_record:
        user.wallet_points += pending_record.wallet_points
        user.save(update_fields=['wallet_points'])
        Transaction.objects.create(
            user=user,
            score=pending_record.wallet_points,
            difficulty="Claimed Pending BBC Top-up",
            created_at=timezone.now(),
        )
        pending_record.delete()

    refresh = RefreshToken.for_user(user)
    access_token = str(refresh.access_token)

    # ✅ Return JSON instead of redirect — frontend handles navigation
    return Response({
        "access": access_token,
        "user_id": user.id,
        "game": game_slug,
        "created": created,
    }, status=status.HTTP_200_OK)
    

@api_view(['GET'])
@permission_classes([AllowAny])
def mtn_service_entry(request, game_slug):
    msisdn = (
        request.GET.get('msisdn') or
        request.GET.get('phone') or
        request.GET.get('subscriber') or
        request.GET.get('callingParty') or
        request.GET.get('msisdn_no')
    )

    game_slug = (game_slug or '').strip().lower()

    print(f"--- MTN SERVICE ENTRY --- Game: {game_slug} | MSISDN: {msisdn}")
    print(f"All params: {dict(request.GET)}")

    game_domains = {
        'naijaiq':   'https://naijaiq.ng',
        'skillup':   'https://skillupnaija.ng',
        'goalfest':  'https://goalfest.ng',
        'mathsolve': 'https://mathsolve.ng',
    }
    base_url = game_domains.get(game_slug, 'https://naijaiq.ng')

    if not msisdn:
        print(f"WARNING: No MSISDN found in params for {game_slug}")
        # ✅ Mathsolve has no /register page — fall back to root
        if game_slug == 'mathsolve':
            return redirect(f"{base_url}/?no_msisdn=1")
        return redirect(f"{base_url}/{game_slug}/register?no_msisdn=1")

    normalized_phone = normalize_bbc_phone(msisdn)
    game_name_in_db = GAME_ALIASES.get(game_slug, game_slug)
    game_obj = Game.objects.filter(name__iexact=game_name_in_db).first()

    if not game_obj:
        print(f"WARNING: Invalid game identifier: {game_slug}")
        if game_slug == 'mathsolve':
            return redirect(f"{base_url}/?no_msisdn=1")
        return redirect(f"{base_url}/{game_slug}/register?no_msisdn=1")

    unique_username = f"{normalized_phone}_{game_slug}"
    user, created = User.objects.get_or_create(
        phone=normalized_phone,
        current_game=game_obj,
        defaults={
            'username': unique_username,
            'email': f"{normalized_phone}@{game_slug}.ng",
            'wallet_points': 300
        }
    )

    if created:
        Transaction.objects.create(
            user=user,
            score=300,
            difficulty="Automated MTN Signup Bonus",
            created_at=timezone.now(),
        )
        RewardHistory.objects.create(
            user=user,
            description="Welcome bonus via MTN service URL",
            points_earned=300,
            points_spent=0,
            balance_after=user.wallet_points,
        )

    pending_record = PendingBBCPayment.objects.filter(
        phone=normalized_phone, game=game_obj
    ).first()
    if pending_record:
        user.wallet_points += pending_record.wallet_points
        user.save(update_fields=['wallet_points'])
        Transaction.objects.create(
            user=user,
            score=pending_record.wallet_points,
            difficulty="Claimed Pending BBC Top-up",
            created_at=timezone.now(),
        )
        pending_record.delete()

    refresh = RefreshToken.for_user(user)
    access_token = str(refresh.access_token)

    # ✅ Mathsolve redirects to root, not /{game_slug}/categories
    if game_slug == 'mathsolve':
        return redirect(
            f"{base_url}/?token={access_token}&user_id={user.id}"
        )

    return redirect(
        f"{base_url}/{game_slug}/categories?token={access_token}&user_id={user.id}"
    )
    


@api_view(['GET'])
@permission_classes([AllowAny])
def mathsolve_entry(request):
    msisdn = (
        request.headers.get('X-MSISDN') or
        request.META.get('HTTP_X_MSISDN') or
        request.META.get('HTTP_MSISDN') or
        request.GET.get('msisdn')
    )

    if not msisdn:
        # Non-MTN visitor — send them to the app normally
        return redirect('https://mathsolve.ng?no_msisdn=1')

    normalized_phone = normalize_bbc_phone(msisdn)
    game_obj = Game.objects.filter(name__iexact="Math Solve").first()

    if not game_obj:
        return redirect('https://mathsolve.ng?no_msisdn=1')

    user, created = User.objects.get_or_create(
        phone=normalized_phone,
        current_game=game_obj,
        defaults={
            'username': f"{normalized_phone}_mathsolve",
            'email': f"{normalized_phone}@mathsolve.ng",
        }
    )

    if created:
        Transaction.objects.create(
            user=user,
            score=0,
            difficulty="Automated MTN Signup",
            created_at=timezone.now(),
        )

    refresh = RefreshToken.for_user(user)
    access_token = str(refresh.access_token)

    return redirect(
        f"https://mathsolve.ng?token={access_token}&user_id={user.id}"
    )
    
    
    
# ==========================================
# SCIENLAB CONFIGURATION
# ==========================================

SCIENLAB_CAMPAIGN_MAP = {
    "goalfest":  {"campaign_id": "6a202ed7eab92829ecdd6104", "service_id": "234102200008650", "game": "GoalFest"},
    "skillup":   {"campaign_id": "6a202ee9eab92829ecdd6126", "service_id": "234102200008635", "game": "SkillUp Naija"},
    "naijaiq":   {"campaign_id": "6a202efbeab92829ecdd6148", "service_id": "234102200008631", "game": "NaijaIQ"},
    "mathsolve": {"campaign_id": "6a202f09eab92829ecdd617e", "service_id": "234102200008629", "game": "Math Solve"},
}

SCIENLAB_GAME_DOMAINS = {
    "goalfest":  "https://goalfest.ng",
    "skillup":   "https://skillupnaija.ng",
    "naijaiq":   "https://naijaiq.ng",
    "mathsolve": "https://mathsolve.ng",
}

# ==========================================
# SCIENLAB TOKEN HELPER
# ==========================================

_scienlab_token_cache = {"token": None, "expires_at": None}

def get_scienlab_token():
    """
    Fetches a Scienlab access token, caching it until it expires.
    """
    now = datetime.utcnow()

    # Return cached token if still valid
    if (
        _scienlab_token_cache["token"] and
        _scienlab_token_cache["expires_at"] and
        now < _scienlab_token_cache["expires_at"]
    ):
        return _scienlab_token_cache["token"]

    try:
        response = requests.post(
            settings.SCIENLAB_TOKEN_URL,
            json={
                "username": settings.SCIENLAB_USERNAME,
                "password": settings.SCIENLAB_PASSWORD,
            },
            timeout=10
        )
        data = response.json()
        print(f"SCIENLAB TOKEN RESPONSE: {data}")

        token = data.get("token") or data.get("access_token") or data.get("data", {}).get("token")

        if not token:
            print(f"SCIENLAB: Could not extract token from response: {data}")
            return None

        # Cache for 50 minutes (tokens typically last 60)
        _scienlab_token_cache["token"] = token
        _scienlab_token_cache["expires_at"] = now + timedelta(minutes=50)

        return token

    except Exception as e:
        print(f"SCIENLAB TOKEN ERROR: {e}")
        return None


# ==========================================
# SCIENLAB CHECKOUT REDIRECT HELPER
# ==========================================

def get_scienlab_landing_url(game_slug, traffic_source="Organic"):
    config = SCIENLAB_CAMPAIGN_MAP.get(game_slug.lower())
    if not config:
        return None

    unique_trx_id = f"VAS_{int(datetime.utcnow().timestamp())}_{uuid.uuid4().hex[:8]}"
    campaign_id = config["campaign_id"]

    return (
        f"http://ngm.scienlabs.com/mtnng/{campaign_id}"
        f"?traffic_source={traffic_source}&transaction_id={unique_trx_id}"
    )


# ==========================================
# SCIENLAB DATASYNC WEBHOOK
# ==========================================

@csrf_exempt
def scienlab_datasync_webhook(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        # Log everything first — helps debug until we confirm their exact payload
        print(f"=== SCIENLAB WEBHOOK ===")
        print(f"Headers: {dict(request.headers)}")
        raw_body = request.body.decode('utf-8')
        print(f"Body: {raw_body}")
        print(f"========================")

        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError:
            print(f"SCIENLAB NON-JSON BODY: {raw_body}")
            record_webhook_event('Scienlab', {"_raw": raw_body[:2000]}, outcome='invalid_json')
            return JsonResponse({"status": "received"}, status=200)

        # Fix 5 — audit every delivery before any validation
        event_row = record_webhook_event('Scienlab', payload)

        # ── Extract fields (adjust keys once first real payload is seen) ──
        # Common patterns across telco APIs:
        msisdn = (
            payload.get("msisdn") or
            payload.get("phoneNumber") or
            payload.get("callingParty") or
            payload.get("subscriber") or
            payload.get("phone")
        )
        status_val = (
            payload.get("status") or
            payload.get("resultCode") or
            payload.get("result") or
            payload.get("subscriptionStatus")
        )
        service_id = (
            payload.get("serviceId") or
            payload.get("service_id") or
            payload.get("serviceID")
        )
        plan_type_raw = (
            payload.get("plan") or
            payload.get("planType") or
            payload.get("subscriptionType") or
            payload.get("productType") or
            "daily"
        )

        print(f"SCIENLAB EXTRACTED: msisdn={msisdn}, status={status_val}, service_id={service_id}, plan={plan_type_raw}")

        # ── Only process successful subscriptions ──
        success_values = ["success", "active", "0", "00", "successful", "1"]
        if str(status_val).lower() not in success_values:
            print(f"SCIENLAB: Ignoring non-success status: {status_val}")
            finish_webhook_event(event_row, f'non_success_{status_val}')
            return JsonResponse({"status": "ignored"}, status=200)

        if not msisdn:
            print("SCIENLAB: No MSISDN in payload")
            finish_webhook_event(event_row, 'missing_msisdn')
            return JsonResponse({"status": "received"}, status=200)

        # ── Normalize plan type ──
        plan_type_raw = str(plan_type_raw).lower()
        if "week" in plan_type_raw or "bi" in plan_type_raw:
            plan_type = "weekly"
        elif "month" in plan_type_raw:
            plan_type = "monthly"
        else:
            plan_type = "daily"

        # ── Resolve game from service_id ──
        game_slug = None
        game_name = None
        for slug, config in SCIENLAB_CAMPAIGN_MAP.items():
            if str(config["service_id"]) == str(service_id):
                game_slug = slug
                game_name = config["game"]
                break

        if not game_name:
            print(f"SCIENLAB: Unknown service_id: {service_id}")
            finish_webhook_event(event_row, 'unknown_service_id')
            return JsonResponse({"status": "received"}, status=200)

        # ── Normalize phone ──
        normalized_phone = normalize_bbc_phone(msisdn)
        game_obj = Game.objects.filter(name__iexact=game_name).first()

        if not game_obj:
            print(f"SCIENLAB: Game not found: {game_name}")
            finish_webhook_event(event_row, 'game_not_found')
            return JsonResponse({"status": "received"}, status=200)

        # ── Idempotency check ──
        five_minutes_ago = timezone.now() - timedelta(minutes=5)
        recent_sub = Subscription.objects.filter(
            user__phone=normalized_phone,
            user__current_game=game_obj,
            plan_type=plan_type,
            created_at__gte=five_minutes_ago
        ).first()

        if recent_sub:
            print(f"SCIENLAB DUPLICATE IGNORED: {normalized_phone} already has {plan_type} sub for {game_name}")
            finish_webhook_event(event_row, 'duplicate_ignored')
            return JsonResponse({"status": "duplicate_ignored"}, status=200)

        # ── Find or create user ──
        user = User.objects.filter(phone=normalized_phone, current_game=game_obj).first()

        if not user:
            unique_username = f"{normalized_phone}_{game_slug}"
            user = User.objects.create(
                username=unique_username,
                phone=normalized_phone,
                email=f"{normalized_phone}@{game_slug}.vasnet.ng",
                current_game=game_obj,
                wallet_points=300
            )
            Transaction.objects.create(
                user=user,
                score=300,
                difficulty="Scienlab MTN Signup Bonus",
                created_at=timezone.now(),
            )
            RewardHistory.objects.create(
                user=user,
                description="Welcome bonus on Scienlab registration",
                points_earned=300,
                points_spent=0,
                balance_after=user.wallet_points,
            )

        # Fix 2 — treat new charge as (re)subscription: clear cancelled flag
        deactivate_and_clear_cancelled(user)

        # ── Create subscription ──
        amount_map = {"daily": 100, "weekly": 200, "monthly": 500}
        amount_naira = amount_map.get(plan_type, 100)
        rp_added = amount_naira * 10

        now = timezone.now()
        if plan_type == "daily":
            expires_at = now + timedelta(hours=24)
        elif plan_type == "weekly":
            expires_at = now + timedelta(days=7)
        else:
            expires_at = now + timedelta(days=30)

        Subscription.objects.create(
            user=user,
            plan_type=plan_type,
            amount=amount_naira,
            is_active=True,
            is_cancelled=False,
            expires_at=expires_at,
            channel='Scienlab',
        )

        user.wallet_points += rp_added
        user.save(update_fields=["wallet_points"])

        Transaction.objects.create(
            user=user,
            score=rp_added,
            amount=amount_naira,
            difficulty=f"Scienlab MTN Top-up ({plan_type.title()})",
            created_at=timezone.now(),
        )

        RewardHistory.objects.create(
            user=user,
            description=f"Scienlab MTN top-up ({plan_type.title()} plan - ₦{amount_naira})",
            points_earned=rp_added,
            points_spent=0,
            balance_after=user.wallet_points,
        )

        print(f"SCIENLAB SUCCESS: {normalized_phone} subscribed to {game_name} ({plan_type})")
        finish_webhook_event(event_row, 'success')
        return JsonResponse({"status": "success"}, status=200)

    except Exception as e:
        print(f"SCIENLAB WEBHOOK ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        return JsonResponse({"status": "received"}, status=200)
    
    
@api_view(['GET'])
@permission_classes([AllowAny])
def scienlab_success_redirect(request, game_slug):
    """
    Scienlab redirects here after successful subscription.
    MSISDN is injected by MTN's network when user is on mobile data.
    We find or create the user and auto-login them directly into the game.
    """
    msisdn = (
        request.GET.get('msisdn') or
        request.GET.get('callingParty') or
        request.GET.get('subscriber') or
        request.META.get('HTTP_X_MSISDN') or
        request.META.get('HTTP_MSISDN')
    )

    print(f"SCIENLAB REDIRECT: game={game_slug}, msisdn={msisdn}")
    print(f"SCIENLAB REDIRECT PARAMS: {dict(request.GET)}")
    print(f"SCIENLAB REDIRECT HEADERS: {dict(request.headers)}")

    game_domains = {
        'goalfest':  'https://goalfest.ng',
        'skillup':   'https://skillupnaija.ng',
        'naijaiq':   'https://naijaiq.ng',
        'mathsolve': 'https://mathsolve.ng',
    }
    base_url = game_domains.get(game_slug, 'https://skillupnaija.ng')

    if not msisdn:
        # No MSISDN — user may be on WiFi or PC, send to register page
        print(f"SCIENLAB REDIRECT: No MSISDN for {game_slug}, redirecting to register")
        return redirect(f"{base_url}/{game_slug}/register?no_msisdn=1")

    normalized_phone = normalize_bbc_phone(msisdn)
    game_name_in_db = GAME_ALIASES.get(game_slug, game_slug)
    game_obj = Game.objects.filter(name__iexact=game_name_in_db).first()

    if not game_obj:
        return redirect(f"{base_url}/{game_slug}/register")

    # Find or create user — don't wait for datasync webhook, it may not have fired yet
    unique_username = f"{normalized_phone}_{game_slug}"
    user, created = User.objects.get_or_create(
        phone=normalized_phone,
        current_game=game_obj,
        defaults={
            'username': unique_username,
            'email': f"{normalized_phone}@{game_slug}.ng",
            'wallet_points': 300,
        }
    )

    if created:
        Transaction.objects.create(
            user=user,
            score=300,
            difficulty="Scienlab Auto-Login Signup Bonus",
            created_at=timezone.now(),
        )
        RewardHistory.objects.create(
            user=user,
            description="Welcome bonus on Scienlab auto-login",
            points_earned=300,
            points_spent=0,
            balance_after=user.wallet_points,
        )

    # Generate JWT and redirect straight into the game
    refresh = RefreshToken.for_user(user)
    access_token = str(refresh.access_token)

    print(f"SCIENLAB AUTO-LOGIN: {normalized_phone} → {game_slug}, user_id={user.id}, created={created}")

    return redirect(
        f"{base_url}/{game_slug}/register"
        f"?token={access_token}&user_id={user.id}&fresh=true"
    )


@api_view(['GET'])
@permission_classes([AllowAny])
def scienlab_goto(request, game_slug):
    """
    Public shareable entry point for Scienlab campaigns.
    Generates a unique transaction_id per click and redirects to Scienlab.
    This is the URL that gets shared in ads, SMS, WhatsApp, social media etc.
    """
    config = SCIENLAB_CAMPAIGN_MAP.get(game_slug.lower())

    if not config:
        return JsonResponse({"error": "Invalid game"}, status=400)

    # Detect traffic source from referrer or query param
    traffic_source = request.GET.get('source', 'Organic')

    # Generate unique transaction ID for this specific click
    unique_trx_id = f"VAS_{int(datetime.utcnow().timestamp())}_{uuid.uuid4().hex[:8]}"

    campaign_id = config["campaign_id"]

    scienlab_url = (
        f"http://ngm.scienlabs.com/mtnng/{campaign_id}"
        f"?traffic_source={traffic_source}&transaction_id={unique_trx_id}"
    )

    print(f"SCIENLAB GOTO: game={game_slug}, trx={unique_trx_id}, source={traffic_source}")

    return redirect(scienlab_url)


# ==========================================
# mFILTERIT INTEGRATION
# ==========================================

@csrf_exempt
def mfilterit_datasync(request, game_slug):
    """
    Receives background payment confirmation from mFilterIt.
    Payload structure is identical to Evina datasync.
    """
    if request.method not in ["POST", "GET"]:
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        # Handle both GET and POST — mFilterIt switched to GET requests from July 24th
        if request.method == "GET":
            payload = request.GET.dict()
        else:
            try:
                payload = json.loads(request.body)
            except Exception:
                payload = request.POST.dict()

        print(f"MFILTERIT DATASYNC PAYLOAD ({request.method}): {payload}")

        # Fix 5 — audit every delivery before any validation
        event_row = record_webhook_event('mFilterIt', payload)

        msisdn      = payload.get('msisdn', '')
        activation  = str(payload.get('activation', '0'))
        description = payload.get('description', '')
        product_id  = str(payload.get('productID', ''))
        trx_id      = payload.get('trxId', '')

        # ── Look up trfsrc from AdsClick record ──
        from ads.models import AdsClick
        # For mFilterIt, trfsrc comes directly from the payload
        trfsrc_used = payload.get('trfsrc', msisdn) or 'vasnet'

        # Only process successful activations
        if activation != '1':
            print(f"MFILTERIT IGNORED: activation={activation}, description={description}, trxId={trx_id}, trfsrc={trfsrc_used}")
            finish_webhook_event(event_row, f'non_success_{activation}')
            return JsonResponse({"status": "ignored", "reason": description}, status=200)

        # Resolve game and plan from productID
        plan_info = BBC_PLAN_MAP.get(product_id)
        if not plan_info:
            print(f"MFILTERIT: Unknown productID: {product_id}")
            finish_webhook_event(event_row, 'unknown_product')
            return JsonResponse({"status": "unknown_product"}, status=200)

        game_name    = plan_info["game"]
        game_slug_db = plan_info["game_slug"]
        plan_type    = plan_info["plan"]

        # Normalize phone
        normalized_phone = normalize_bbc_phone(msisdn)
        game_obj = Game.objects.filter(name__iexact=game_name).first()

        if not game_obj:
            print(f"MFILTERIT: Game not found in DB: {game_name}")
            return JsonResponse({"status": "received"}, status=200)

        # Idempotency check by trxId — same event delivered twice
        if Transaction.objects.filter(metadata__mfilterit_trx_id=trx_id).exists():
            print(f"MFILTERIT DUPLICATE IGNORED: trxId={trx_id}")
            return JsonResponse({"status": "duplicate_ignored"}, status=200)

        # Find or create user
        unique_username = f"{normalized_phone}_{game_slug_db}"
        user, created = User.objects.get_or_create(
            phone=normalized_phone,
            current_game=game_obj,
            defaults={
                'username': unique_username,
                'email': f"{normalized_phone}@{game_slug_db}.ng",
                'wallet_points': 300,
            }
        )

        # ── Free-trial detection ──
        # Same proxy as mfilterit_success: no field in this payload distinguishes
        # trial vs real charge, but "does this user already have ANY Subscription
        # for this game" reliably identifies their very first-ever subscribe event
        # — which is what MTN's free trial applies to for naijaiq/mathsolve.
        FREE_TRIAL_GAMES = {"naijaiq", "mathsolve"}
        is_first_ever_for_game = not Subscription.objects.filter(user=user).exists()
        is_free_trial_event = is_first_ever_for_game and (game_slug_db in FREE_TRIAL_GAMES)

        if is_free_trial_event:
            amount_naira = 0
            print(f"MFILTERIT DATASYNC FREE TRIAL: {normalized_phone} → {game_slug_db} Day-1 signup, recording ₦0")
        else:
            amount_naira = plan_info["amount"]

        rp_added = amount_naira * 10
        now = timezone.now()

        # Check if already processed via mfilterit_success in the last 2 hours
        two_hours_ago = now - timedelta(hours=2)
        already_processed = Transaction.objects.filter(
            user=user,
            difficulty__icontains="mFilterIt MTN Top-up",
            created_at__gte=two_hours_ago
        ).exists()

        if already_processed:
            print(f"MFILTERIT DATASYNC: Already processed via success redirect for {normalized_phone}")
            finish_webhook_event(event_row, 'duplicate_ignored')
            return JsonResponse({"status": "duplicate_ignored"}, status=200)

        # Fix 3 — cross-channel guard: check whether BBC actually recorded the
        # charge (by WebhookEvent lookup), not just a time window.
        recent_bbc_charge = bbc_recorded_charge(user, now, window_hours=48)

        billing_recorded = False

        if created:
            Transaction.objects.create(
                user=user,
                score=300,
                difficulty="mFilterIt MTN Signup Bonus",
                created_at=now,
            )
            RewardHistory.objects.create(
                user=user,
                description="Welcome bonus on mFilterIt registration",
                points_earned=300,
                points_spent=0,
                balance_after=user.wallet_points,
            )

        if recent_bbc_charge:
            print(f"MFILTERIT DATASYNC SKIPPED (BBC ALREADY RECORDED): {normalized_phone} → {game_slug_db}")
            # Zero-value channel marker — see comment in evina_datasync_webhook
            Transaction.objects.create(
                user=user,
                score=0,
                amount=0,
                difficulty=f"mFilterIt MTN Top-up ({plan_type.title()})",
                created_at=now,
                metadata={"mfilterit_trx_id": trx_id, "deferred_to_bbc": True},
            )
        else:
            # Fix 2 — treat new charge as (re)subscription: clear cancelled flag
            deactivate_and_clear_cancelled(user)

            expires_at = now + (
                timedelta(hours=24) if plan_type == "daily" else
                timedelta(days=7)   if plan_type == "weekly" else
                timedelta(days=30)
            )

            Subscription.objects.create(
                user=user,
                plan_type=plan_type,
                amount=amount_naira,
                is_active=True,
                is_cancelled=False,
                expires_at=expires_at,
                channel='mFilterIt',
            )

            # Credit wallet
            user.wallet_points += rp_added
            user.save(update_fields=["wallet_points"])

            Transaction.objects.create(
                user=user,
                score=rp_added,
                amount=amount_naira,
                difficulty=f"mFilterIt MTN Top-up ({plan_type.title()})",
                created_at=now,
                metadata={"mfilterit_trx_id": trx_id},
            )

            RewardHistory.objects.create(
                user=user,
                description=f"mFilterIt MTN top-up ({plan_type.title()} plan - ₦{amount_naira})",
                points_earned=rp_added,
                points_spent=0,
                balance_after=user.wallet_points,
            )

            billing_recorded = True

        # ── Fire postback if this conversion came from a tracked click ──
        # Runs regardless of billing_recorded — publishers get credited for the
        # conversion whether it's a free trial, a real charge, or a charge BBC
        # already recorded. amount_naira here is the correctly-determined real
        # figure (0 for trial), so ads-table revenue stays accurate either way.
        try:
            # Match by phone + game (one record per user per game)
            ads_click = AdsClick.objects.filter(
                phone_number__in=[normalized_phone, msisdn],
                game=game_slug_db,
            ).order_by('-date_created').first()

            # Fallback: match by game/plan where phone is empty (first conversion, no MSISDN at click time)
            if not ads_click:
                ads_click = AdsClick.objects.filter(
                    phone_number__isnull=True,
                    converted=False,
                    game=game_slug_db,
                    plan=plan_type,
                ).order_by('-date_created').first()

            if ads_click:
                now_ts = timezone.now()
                if not ads_click.converted:
                    # First time conversion — new user
                    ads_click.converted          = True
                    ads_click.converted_at       = now_ts
                    ads_click.phone_number       = normalized_phone
                    ads_click.amount_played      = amount_naira
                    ads_click.amount_paid        = amount_naira
                    ads_click.number_of_renewals = 0
                    ads_click.is_new_user        = True
                    ads_click.game_type          = f"{game_slug_db.upper()} {plan_type.upper()} AUTO"
                    ads_click.last_updated       = now_ts
                    ads_click.save(update_fields=[
                        'converted', 'converted_at', 'phone_number',
                        'amount_played', 'amount_paid', 'number_of_renewals',
                        'is_new_user', 'game_type', 'last_updated'
                    ])
                    from ads.views import fire_postback
                    fire_postback(ads_click)
                    print(f"MFILTERIT POSTBACK FIRED: click_id={ads_click.click_id}, game={game_slug_db}, new user, renewals=1, amount_paid={amount_naira}")
                else:
                    # Existing user — update renewals but don't fire postback
                    ads_click.number_of_renewals += 1
                    ads_click.amount_paid += amount_naira  # running total of actual charges
                    # ads_click.amount_played = amount_naira  # latest charged amount
                    ads_click.is_new_user = False
                    ads_click.last_updated = timezone.now()
                    ads_click.save(update_fields=[
                        'number_of_renewals', 'amount_paid', 'amount_played',
                        'is_new_user', 'last_updated'
                    ])
                    print(f"MFILTERIT POSTBACK SKIPPED: {normalized_phone} is existing user, renewals={ads_click.number_of_renewals}, amount_played=₦{amount_naira}, amount_paid=₦{ads_click.amount_paid}")
            else:
                print(f"MFILTERIT POSTBACK: No tracked click found for {normalized_phone} ({game_slug_db}/{plan_type})")

        except Exception as e:
            print(f"MFILTERIT POSTBACK ERROR: {str(e)}")
            import traceback
            traceback.print_exc()

        print(f"MFILTERIT SUCCESS: {normalized_phone} → {game_name} ({plan_type}), +{rp_added}pts, trfsrc={trfsrc_used}")
        finish_webhook_event(event_row, 'success')
        return JsonResponse({"status": "success"}, status=200)

    except Exception as e:
        print(f"MFILTERIT DATASYNC ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        return JsonResponse({"status": "received"}, status=200)


@csrf_exempt
def mfilterit_success(request, game_slug):
    """
    mFilterIt redirects here after successful subscription.
    mFilterIt calls this server-side via axios with full subscription details.
    We handle: auto-login, wallet crediting, subscription creation, and postback firing.
    """
    from ads.models import AdsClick
    from ads.views import fire_postback

    game_slug = game_slug.lower().strip()

    game_domains = {
        'goalfest':  'https://goalfest.ng',
        'skillup':   'https://skillupnaija.ng',
        'naijaiq':   'https://naijaiq.ng',
        'mathsolve': 'https://mathsolve.ng',
    }
    base_url = game_domains.get(game_slug, 'https://naijaiq.ng')

    # Read MSISDN from query param (mFilterIt passes as param, not header)
    msisdn = (
        request.GET.get('msisdn') or
        request.META.get('HTTP_MSISDN') or
        request.META.get('HTTP_X_MSISDN') or
        request.headers.get('X-MSISDN') or
        request.headers.get('MSISDN')
    )

    print(f"MFILTERIT SUCCESS: game={game_slug}, msisdn={msisdn}")
    print(f"MFILTERIT SUCCESS METHOD: {request.method}, content_type={request.content_type}")
    print(f"MFILTERIT SUCCESS HEADERS: {dict(request.headers)}")
    print(f"MFILTERIT SUCCESS PARAMS: {dict(request.GET)}")
    # ── TEMP DEBUG: capture raw body too — docstring claims axios sends a
    # POST body with "full subscription details", but the code below only
    # ever reads request.GET. Logging this to check if we're dropping data. ──
    try:
        raw_body = request.body.decode('utf-8', errors='replace') if request.body else ''
    except Exception as e:
        raw_body = f"<unreadable: {e}>"
    print(f"MFILTERIT SUCCESS RAW BODY: {raw_body}")
    print(f"MFILTERIT SUCCESS POST DICT: {dict(request.POST)}")

    # ── Read payload params FIRST before creating any user ──
    sdp_success = request.GET.get('sdp_success', 'false')
    product_id  = request.GET.get('subscriptionDescription', '')
    source      = request.GET.get('trfsrc', 'vasnet')

    # ── Override game_slug from actual product ID BEFORE get_or_create ──
    # mFilterIt routes all games to MathSolve success URL — fix it here
    if product_id and BBC_PLAN_MAP.get(product_id):
        actual_plan_info = BBC_PLAN_MAP.get(product_id)
        actual_game_slug = actual_plan_info["game_slug"]
        if actual_game_slug != game_slug:
            print(f"MFILTERIT SUCCESS GAME OVERRIDE: URL={game_slug} → actual={actual_game_slug} (productID={product_id})")
            game_slug = actual_game_slug
            base_url = game_domains.get(game_slug, base_url)

    # Fix 5 — audit every delivery before processing
    event_row = record_webhook_event('mFilterIt', {**request.GET.dict(), '_method': request.method})

    if not msisdn:
        print(f"MFILTERIT SUCCESS: No MSISDN detected for {game_slug}, redirecting to register")
        finish_webhook_event(event_row, 'skipped_no_msisdn')
        return redirect(f"{base_url}/{game_slug}/register?no_msisdn=1")

    # Normalize phone
    normalized_phone = normalize_bbc_phone(msisdn)

    # ── Resolve correct game object after override ──
    game_name_in_db = GAME_ALIASES.get(game_slug, game_slug)
    game_obj = Game.objects.filter(name__iexact=game_name_in_db).first()

    if not game_obj:
        finish_webhook_event(event_row, 'skipped_unknown_game')
        return redirect(f"{base_url}/{game_slug}/register")

    # ── Now get_or_create under the CORRECT game ──
    unique_username = f"{normalized_phone}_{game_slug}"
    user, created = User.objects.get_or_create(
        phone=normalized_phone,
        current_game=game_obj,
        defaults={
            'username': unique_username,
            'email': f"{normalized_phone}@{game_slug}.ng",
            'wallet_points': 300,
        }
    )

    if created:
        Transaction.objects.create(
            user=user,
            score=300,
            difficulty="mFilterIt Auto-Login Signup Bonus",
            created_at=timezone.now(),
        )
        RewardHistory.objects.create(
            user=user,
            description="Welcome bonus on mFilterIt auto-login",
            points_earned=300,
            points_spent=0,
            balance_after=user.wallet_points,
        )

    # ── Process subscription ──
    try:
        if sdp_success == 'true' and product_id:
            plan_info = BBC_PLAN_MAP.get(product_id)

            if plan_info:
                plan_type = plan_info["plan"]
                now       = timezone.now()

                # ── Free-trial detection ──
                # mFilterIt's payload has no field telling us trial vs real charge
                # (unlike BBC's operationId). But since each User row is scoped to
                # one game (unique on phone+current_game), "does this user already
                # have ANY Subscription for this game" is a reliable proxy for
                # "is this their very first-ever subscribe event" — which is exactly
                # what MTN's free trial applies to for naijaiq/mathsolve. This
                # mirrors BBC's operationId=='SN' logic so free trials get recorded
                # as ₦0 no matter which channel's webhook happens to arrive first.
                FREE_TRIAL_GAMES = {"naijaiq", "mathsolve"}
                is_first_ever_for_game = not Subscription.objects.filter(user=user).exists()
                is_free_trial_event = is_first_ever_for_game and (game_slug in FREE_TRIAL_GAMES)

                if is_free_trial_event:
                    amount_naira = 0
                    print(f"MFILTERIT FREE TRIAL: {normalized_phone} → {game_slug} Day-1 signup, recording ₦0")
                else:
                    amount_naira = plan_info["amount"]

                rp_added = amount_naira * 10

                # Idempotency — avoid double crediting from mFilterIt itself, same day
                already_processed = Transaction.objects.filter(
                    user=user,
                    difficulty__icontains="mFilterIt MTN Top-up",
                    created_at__date=now.date()
                ).exists()

                # Fix 3 — cross-channel guard: check whether BBC actually recorded
                # the charge (by WebhookEvent lookup), not just a time window.
                recent_bbc_charge = bbc_recorded_charge(user, now, window_hours=48)

                billing_recorded = False

                if already_processed:
                    print(f"MFILTERIT SUCCESS DUPLICATE: {normalized_phone} already processed today")
                elif recent_bbc_charge:
                    print(f"MFILTERIT SUCCESS SKIPPED (BBC ALREADY RECORDED): {normalized_phone} → {game_slug}")
                    # Zero-value channel marker — see comment in evina_datasync_webhook
                    Transaction.objects.create(
                        user=user,
                        score=0,
                        amount=0,
                        difficulty=f"mFilterIt MTN Top-up ({plan_type.title()})",
                        created_at=now,
                        metadata={"mfilterit_product_id": product_id, "deferred_to_bbc": True},
                    )
                else:
                    # Fix 2 — treat new charge as (re)subscription: clear cancelled flag
                    deactivate_and_clear_cancelled(user)

                    expires_at = now + (
                        timedelta(hours=24) if plan_type == "daily" else
                        timedelta(days=7)   if plan_type == "weekly" else
                        timedelta(days=30)
                    )

                    Subscription.objects.create(
                        user=user,
                        plan_type=plan_type,
                        amount=amount_naira,
                        is_active=True,
                        is_cancelled=False,
                        expires_at=expires_at,
                        channel='mFilterIt',
                    )

                    # Credit wallet
                    user.wallet_points += rp_added
                    user.save(update_fields=["wallet_points"])

                    Transaction.objects.create(
                        user=user,
                        score=rp_added,
                        amount=amount_naira,
                        difficulty=f"mFilterIt MTN Top-up ({plan_type.title()})",
                        created_at=now,
                        metadata={"mfilterit_product_id": product_id}
                    )

                    RewardHistory.objects.create(
                        user=user,
                        description=f"mFilterIt MTN top-up ({plan_type.title()} plan - ₦{amount_naira})",
                        points_earned=rp_added,
                        points_spent=0,
                        balance_after=user.wallet_points,
                    )

                    billing_recorded = True
                    print(f"MFILTERIT SUCCESS PROCESSED: {normalized_phone} → {game_slug} ({plan_type}), +{rp_added}pts")

                # ── Fire postback — independent of the billing/dedup outcome above.
                # Publishers get credited for the conversion whether it's a free
                # trial day or a real charge, and regardless of which channel ended
                # up recording the revenue. Traffic-control suppression inside
                # fire_postback() is unaffected. ──
                ads_click = AdsClick.objects.filter(
                    phone_number__in=[normalized_phone, msisdn],
                    game=game_slug,
                ).order_by('-date_created').first()

                if not ads_click:
                    ads_click = AdsClick.objects.filter(
                        phone_number__isnull=True,
                        converted=False,
                        game=game_slug,
                        plan=plan_type,
                    ).order_by('-date_created').first()

                if ads_click:
                    if not ads_click.converted:
                        ads_click.converted          = True
                        ads_click.converted_at       = now
                        ads_click.phone_number       = normalized_phone
                        ads_click.amount_played      = amount_naira
                        ads_click.amount_paid        = amount_naira
                        ads_click.number_of_renewals = 0
                        ads_click.is_new_user        = True
                        ads_click.game_type          = f"{game_slug.upper()} {plan_type.upper()} AUTO"
                        ads_click.last_updated       = now
                        ads_click.save(update_fields=[
                            'converted', 'converted_at', 'phone_number',
                            'amount_played', 'amount_paid', 'number_of_renewals',
                            'is_new_user', 'game_type', 'last_updated'
                        ])
                        fire_postback(ads_click)
                        print(f"MFILTERIT SUCCESS POSTBACK FIRED: {normalized_phone} → {game_slug}")
                    elif billing_recorded:
                        ads_click.number_of_renewals += 1
                        ads_click.amount_paid += amount_naira
                        ads_click.is_new_user  = False
                        ads_click.last_updated = now
                        ads_click.save(update_fields=[
                            'number_of_renewals', 'amount_paid',
                            'is_new_user', 'last_updated'
                        ])
                        print(f"MFILTERIT SUCCESS RENEWAL: {normalized_phone} → {game_slug}, renewals={ads_click.number_of_renewals}")
                    else:
                        print(f"MFILTERIT SUCCESS: conversion already tracked, no new billing recorded for {normalized_phone}")
                else:
                    print(f"MFILTERIT SUCCESS: No AdsClick found for {normalized_phone} ({game_slug})")
            else:
                print(f"MFILTERIT SUCCESS: Unknown productID: {product_id}")
        else:
            print(f"MFILTERIT SUCCESS: sdp_success={sdp_success}, skipping billing")

    except Exception as e:
        print(f"MFILTERIT SUCCESS BILLING ERROR: {str(e)}")
        import traceback
        traceback.print_exc()

    # Generate JWT and redirect into game
    refresh = RefreshToken.for_user(user)
    access_token = str(refresh.access_token)

    frontend_url = f"{base_url}/{game_slug}/register?token={access_token}&user_id={user.id}&fresh=true"

    print(f"MFILTERIT AUTO-LOGIN: {normalized_phone} → {game_slug}, user_id={user.id}, created={created}")
    finish_webhook_event(event_row, 'success')
    return redirect(frontend_url)


@csrf_exempt
def mfilterit_failure(request, game_slug):
    """
    mFilterIt redirects here when subscription or payment fails.
    Sends user to a friendly error page on the game frontend.
    """
    game_slug = game_slug.lower().strip()

    game_domains = {
        'goalfest':  'https://goalfest.ng',
        'skillup':   'https://skillupnaija.ng',
        'naijaiq':   'https://naijaiq.ng',
        'mathsolve': 'https://mathsolve.ng',
    }
    base_url = game_domains.get(game_slug, 'https://naijaiq.ng')

    # Log whatever mFilterIt sends on failure for debugging
    print(f"MFILTERIT FAILURE: game={game_slug}")
    print(f"MFILTERIT FAILURE PARAMS: {dict(request.GET)}")
    print(f"MFILTERIT FAILURE HEADERS: {dict(request.headers)}")

    return redirect(f"{base_url}/mfilterit-error.html")


MFILTERIT_CAMPAIGN_MAP = {
    "goalfest": {
        "daily":   "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008650/23410220000051627",
        "weekly":  "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008650/23410220000051628",
        "monthly": "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008650/23410220000051629",
    },
    "mathsolve": {
        "daily":   "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008629/23410220000051582",
        "weekly":  "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008629/23410220000051583",
        "monthly": "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008629/23410220000051584",
    },
    "naijaiq": {
        "daily":   "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008631/23410220000051589",
        "weekly":  "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008631/23410220000051590",
        "monthly": "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008631/23410220000051591",
    },
    "skillup": {
        "daily":   "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008635/23410220000051598",
        "weekly":  "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008635/23410220000051599",
        "monthly": "http://mtn-nigeria-prod.mfilterit.org/sid/234102200008635/23410220000051600",
    },
}

MFILTERIT_TRFSRC = "vasnet"


@api_view(['GET'])
@permission_classes([AllowAny])
def mfilterit_goto(request, game_slug, plan):
    """
    Public entry point for all mFilterIt campaigns.
    Appends trfsrc per click and redirects to mFilterIt checkout.
    This is the URL shared in ads, SMS, WhatsApp, social media etc.
    Example: https://vasnetapi.pythonanywhere.com/api/mfilterit/goto/goalfest/daily/
    """
    import uuid
    from ads.models import AdsClick

    game_slug = game_slug.lower().strip()
    plan = plan.lower().strip()

    game_plans = MFILTERIT_CAMPAIGN_MAP.get(game_slug)
    if not game_plans:
        return JsonResponse({"error": f"Invalid game: {game_slug}"}, status=400)

    base_checkout_url = game_plans.get(plan)
    if not base_checkout_url:
        return JsonResponse({"error": f"Invalid plan '{plan}' for game '{game_slug}'. Use: daily, weekly, monthly"}, status=400)

    # Use publisher source as trfsrc, fallback to vasnet for direct visits
    raw_source = request.GET.get('source', '').upper()
    trfsrc = raw_source if raw_source and raw_source != 'UNKNOWN' else MFILTERIT_TRFSRC
    mfilterit_url = f"{base_checkout_url}?trfsrc={trfsrc}"

    # ── Record the click ──
    click_id = request.GET.get('click_id', '')
    if not click_id:
        click_id = f"AUTO_{uuid.uuid4().hex[:12]}"

    try:
        ads_click, created = AdsClick.objects.get_or_create(
            click_id=click_id,
            defaults={
                'source':    trfsrc if trfsrc not in ['UNKNOWN', 'vasnet'] else 'UNKNOWN',
                'game':      game_slug,
                'plan':      plan,
                'game_type': f"{game_slug.upper()} {plan.upper()} AUTO",
            }
        )
        if created:
            print(f"MFILTERIT CLICK RECORDED: click_id={click_id}, source={trfsrc}, game={game_slug}")
        else:
            print(f"MFILTERIT CLICK DUPLICATE: click_id={click_id}")
    except Exception as e:
        print(f"MFILTERIT CLICK ERROR: {str(e)}")

    print(f"MFILTERIT GOTO: game={game_slug}, plan={plan}, trfsrc={trfsrc}")
    print(f"Redirecting to: {mfilterit_url}")

    return redirect(mfilterit_url)