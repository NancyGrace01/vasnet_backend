import os, random
import requests
import urllib.parse
import pandas as pd
from django.conf import settings
from rest_framework import viewsets, permissions, generics, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from core.models import *
from django.db.models import Sum, Q, F, Value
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



# 🔄 GAME NAME ALIASES (frontend → actual name in DB)
GAME_ALIASES = {
    "skillup": "SkillUp Naija",
    "goalfest": "GoalFest",
    "naijaiq": "NaijaIQ",
}


User = get_user_model()

import re

@api_view(['POST'])
@permission_classes([AllowAny])
def signup(request):
    username = request.data.get('username')
    email = request.data.get('email')
    phone = request.data.get('phone')
    game_slug = request.data.get('game')
    game_key = game_slug.lower().strip()
    game_name = GAME_ALIASES.get(game_key, game_slug)


    # 🧩 Validate inputs
    if not all([username, email, phone, game_slug]):
        return Response({'error': 'All fields (including game) are required.'},
                        status=status.HTTP_400_BAD_REQUEST)

    # Nigerian Number Validation
    # Must match 08012345678 (11 digits, starts with 0)
    pattern = r"^0\d{10}$"   # e.g. 08012345678

    if not re.fullmatch(pattern, phone):
        return Response(
            {'error': "Invalid phone number. Use the '08012345678' format."},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Validate game
    from core.models import Game
    try:
        game = Game.objects.get(name__iexact=game_name)
    except Game.DoesNotExist:
        return Response({'error': f"Invalid game: {game_slug}"}, status=status.HTTP_400_BAD_REQUEST)

    # Check for duplicates within same game
    if User.objects.filter(phone=phone, current_game=game).exists():
        return Response(
            {'error': f'User with this phone already exists for {game.name}.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Create user
    try:
        user = User.objects.create(
            username=username,
            email=email,
            phone=phone,
            current_game=game
        )
        serializer = UserSerializer(user)
        return Response(
            {'message': 'User created successfully.', 'user': serializer.data},
            status=status.HTTP_201_CREATED
        )

    except IntegrityError:
        return Response({'error': 'A user with these details already exists.'},
                        status=status.HTTP_400_BAD_REQUEST)




@api_view(['POST'])
@permission_classes([AllowAny])
def login(request):
    phone = request.data.get('phone')
    game_slug = request.data.get('game')
    game_key = game_slug.lower().strip()
    game_name = GAME_ALIASES.get(game_key, game_slug)


    if not phone or not game_slug:
        return Response({'error': 'Phone number and game are required.'},
                        status=status.HTTP_400_BAD_REQUEST)

    from core.models import Game
    try:
        game = Game.objects.get(name__iexact=game_name)
    except Game.DoesNotExist:
        return Response({'error': f"Invalid game: {game_slug}"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        user = User.objects.get(phone=phone, current_game=game)
        serializer = UserSerializer(user)
        return Response({'message': 'Login successful.', 'user': serializer.data},
                        status=status.HTTP_200_OK)
    except User.DoesNotExist:
        return Response({'error': f'No user found for {game.name} with that phone number.'},
                        status=status.HTTP_404_NOT_FOUND)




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

        return Response({
            "success": True,
            "admin": AdminUserSerializer(user).data,
        })


    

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

            # 🔄 Map alias → actual DB name
            game_name = GAME_ALIASES.get(raw, game_param)

            # If user sends ?game=3 (ID)
            if game_name.isdigit():
                qs = qs.filter(category__game_id=int(game_name))
            else:
                # If user sends slug/name (goalfest, skillup, naijaiq)
                qs = qs.filter(category__game__name__iexact=game_name)

        # Return 10 random questions
        return qs.order_by("?")[:10]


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

                # Validate correct option matches real option
                if correct == "A" and not optionA:
                    raise ValueError("correct_option A selected but optionA is empty")
                if correct == "B" and not optionB:
                    raise ValueError("correct_option B selected but optionB is empty")
                if correct == "C" and not optionC:
                    raise ValueError("correct_option C selected but optionC is empty")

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


    # 🧩 Helper — logs all reward activities
    def log_reward(self, user, description, points_earned=0, points_spent=0):
        RewardHistory.objects.create(
            user=user,
            description=description,
            points_earned=points_earned,
            points_spent=points_spent,
            balance_after=user.wallet_points,
        )

    # 🪙 On registration, auto-credit 300 coins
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

    # 💰 View wallet balance
    @action(detail=True, methods=['get'])
    def wallet(self, request, pk=None):
        user = self.get_object()
        return Response({
            "wallet_points": user.wallet_points,
            "total_points": user.total_points,
        })

    # 💵 Add funds (₦ → Coins conversion)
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

        # 1️⃣ Enforce subscription validity before playing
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

        # 1️⃣ Subscription enforcement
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

        # 3️⃣ STRONG Idempotency (primary protection)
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
                # 🟩 A) Update Total Points
                # ------------------------------------
                user.refresh_from_db()  # Ensure latest value
                user.total_points = (user.total_points or 0) + points_gained
                user.save(update_fields=["total_points"])

                # ------------------------------------
                # 🟦 B) Weekly & Monthly Leaderboard
                # ------------------------------------
                now = timezone.now()
                current_week = now.isocalendar()[1]
                current_month = now.month

                leaderboard_entry, created = Leaderboard.objects.get_or_create(
                    user=user,
                    game=game_obj,
                    week=current_week,
                    month=current_month,
                    defaults={"points": 0}
                )

                leaderboard_entry.points += points_gained
                leaderboard_entry.save(update_fields=["points"])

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
    Leaderboard dynamically based on Leaderboard model.
    Supports ?game= and ?period=weekly/monthly filters.
    """
    serializer_class = UserSerializer

    def get_queryset(self):
        game_name = self.request.query_params.get("game")
        period = self.request.query_params.get("period")

        now = timezone.now()
        current_week = now.isocalendar()[1]
        current_month = now.month

        # Base queryset: only users for that game
        qs = User.objects.filter(is_active=True)

        if game_name:
            qs = qs.filter(current_game__iexact=game_name)

        # -------------------------------
        # 🏆 ALL-TIME LEADERBOARD
        # -------------------------------
        if not period or period == "all":
            return qs.order_by("-total_points")[:10]

        # -------------------------------
        # 🕒 WEEKLY LEADERBOARD
        # -------------------------------
        elif period == "weekly":
            return (
                qs.annotate(
                    weekly_points=Sum(
                        "leaderboard__points",
                        filter=Q(leaderboard__week=current_week, leaderboard__game__name__iexact=game_name)
                    )
                )
                .order_by("-weekly_points")
            )[:10]

        # -------------------------------
        # 📆 MONTHLY LEADERBOARD
        # -------------------------------
        elif period == "monthly":
            return (
                qs.annotate(
                    monthly_points=Sum(
                        "leaderboard__points",
                        filter=Q(leaderboard__month=current_month, leaderboard__game__name__iexact=game_name)
                    )
                )
                .order_by("-monthly_points")
            )[:10]




    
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

    @action(detail=False, methods=["post"])
    def initialize_payment(self, request):
        """
        Prepare Paystack payment and include game name inside metadata.
        """
        try:
            user_id = request.data.get("user_id")
            amount = request.data.get("amount")
            plan = request.data.get("plan", "daily")
            game = (request.data.get("game") or "").lower()  # NEW: accept game from frontend

            if not user_id or not amount:
                return Response({"error": "Missing user_id or amount"}, status=status.HTTP_400_BAD_REQUEST)

            try:
                amount = int(amount)
            except ValueError:
                return Response({"error": "Invalid amount format"}, status=status.HTTP_400_BAD_REQUEST)

            user = User.objects.filter(id=user_id).first()
            if not user:
                return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

            if not settings.PAYSTACK_SECRET_KEY:
                return Response({"error": "Paystack key not configured"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            paystack_amount = amount * 100  # naira -> kobo
            callback_url = f"{settings.BACKEND_URL.rstrip('/')}/subscriptions/verify_payment/"

            payload = {
                "email": user.email or "test@vasnet.com",
                "amount": paystack_amount,
                "callback_url": callback_url,
                "metadata": {
                    "user_id": user.id,
                    "plan": plan,
                    "amount": amount,
                    "game": game,  # NEW — ensure game sent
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
                return Response({"error": "Paystack initialization failed", "details": data}, status=status.HTTP_400_BAD_REQUEST)

            return Response(data, status=status.HTTP_200_OK)

        except Exception as e:
            import traceback
            print("🔥 Initialize payment error:", e)
            traceback.print_exc()
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


    def list(self, request):
        """
        GET /api/subscriptions/?user_id=...&game=...
        Admin filtering only. Safe for user flow.
        """
        user_id = request.query_params.get("user_id")
        game_param = request.query_params.get("game")

        qs = Subscription.objects.select_related("user").all().order_by("-created_at")

        # Filter by user
        if user_id:
            qs = qs.filter(user_id=user_id)

        # 🔥 MULTI-TENANT GAME FILTER (safe)
        if game_param:
            raw = game_param.strip().lower()

            # Map alias: skillup → SKILLUP NAIJA
            game_name = GAME_ALIASES.get(raw, game_param)

            if str(game_name).isdigit():
                qs = qs.filter(user__current_game_id=int(game_name))
            else:
                qs = qs.filter(user__current_game__name__iexact=game_name)

        # Prepare output
        data = [{
            "id": sub.id,
            "user": sub.user_id,
            "plan_type": sub.plan_type,
            "amount": sub.amount,
            "is_active": sub.is_active,
            "created_at": sub.created_at,
            "expires_at": sub.expires_at,
        } for sub in qs]

        return Response(data, status=status.HTTP_200_OK)


    @action(detail=False, methods=["post"])
    def cancel(self, request):
        """
        POST /api/subscriptions/cancel/  body: { "user_id": <id> }
        Cancels the active subscription for the user immediately.
        """
        user_id = request.data.get("user_id")
        if not user_id:
            return Response({"error": "user_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        subscription = Subscription.objects.filter(user_id=user_id, is_active=True).first()
        if not subscription:
            return Response({"message": "No active subscription found"}, status=status.HTTP_200_OK)

        subscription.is_active = False
        subscription.expires_at = timezone.now()
        subscription.save()

        return Response({"message": "Subscription cancelled successfully"}, status=status.HTTP_200_OK)


    @action(detail=False, methods=["get"])
    def verify_payment(self, request):
        """
        Paystack callback → verify → credit coins → activate subscription → redirect to the correct frontend.
        Only changed: the frontend selection / redirect logic is more robust and normalizes keys.
        """
        try:
            reference = request.query_params.get("reference")
            if not reference:
                return Response({"error": "Missing reference"}, status=status.HTTP_400_BAD_REQUEST)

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
                return Response({"error": "Verification failed", "details": data}, status=status.HTTP_400_BAD_REQUEST)

            tx = data.get("data", {}) or {}
            metadata = tx.get("metadata", {}) or {}

            user_id = metadata.get("user_id")
            plan = metadata.get("plan", "daily")
            amount_kobo = int(tx.get("amount", 0))
            amount_naira = amount_kobo / 100

            # Determine correct game (priority: metadata.game -> user's current_game -> fallback)
            raw_game = (metadata.get("game") or "").strip().lower()
            if raw_game:
                # resolve alias if exists
                resolved_game = GAME_ALIASES.get(raw_game, raw_game)
                game_name = str(resolved_game).strip().lower()
            else:
                # try from user's current_game
                game_name_val = User.objects.filter(id=user_id).values_list("current_game__name", flat=True).first()
                game_name = (game_name_val or "").strip().lower()

            # Build a normalized FRONTEND_URLS map (keys lowercased + stripped)
            frontend = None
            try:
                raw_frontend_map = getattr(settings, "FRONTEND_URLS", {}) or {}
                normalized_frontend_map = {}
                for k, v in raw_frontend_map.items():
                    if k is None:
                        continue
                    norm_key = str(k).strip().lower()
                    normalized_frontend_map[norm_key] = v

                    # also map known aliases to the same value when possible
                    # if the canonical name exists in aliases, map aliases -> same frontend
                    # (reverse GAME_ALIASES: canonical -> [aliases])
                # try direct lookup by normalized game_name
                if game_name and game_name in normalized_frontend_map:
                    frontend = normalized_frontend_map[game_name]
                else:
                    # try resolving via GAME_ALIASES: e.g., 'skillup' -> 'skillup naija' -> find that key
                    if game_name:
                        candidate = GAME_ALIASES.get(game_name)
                        if candidate:
                            candidate_key = str(candidate).strip().lower()
                            frontend = normalized_frontend_map.get(candidate_key)
                    # try a 'default' key if present in FRONTEND_URLS
                    if not frontend:
                        frontend = normalized_frontend_map.get("default") or raw_frontend_map.get("default")
            except Exception:
                frontend = None

            if not frontend:
                # final fallback
                frontend = "https://goalfest.ng"

            user = User.objects.filter(id=user_id).first()
            if not user:
                # failed user lookup — send user to frontend failure page
                failure_url = f"{frontend.rstrip('/')}/subscription/verify-success?status=failed"
                return redirect(failure_url)

            # Convert ₦ → coins
            rp_added = int(amount_naira * 10)

            # Deactivate old subscriptions
            Subscription.objects.filter(user=user, is_active=True).update(is_active=False)

            # Create new subscription
            now = timezone.now()
            expires_at = now + (timedelta(hours=24) if plan == "daily" else timedelta(days=7))

            Subscription.objects.create(
                user=user,
                plan_type=plan,
                amount=int(amount_naira),
                is_active=True,
                created_at=now,
                expires_at=expires_at
            )

            # Credit wallet
            user.wallet_points += rp_added
            user.save(update_fields=["wallet_points"])

            Transaction.objects.create(
                user=user,
                score=rp_added,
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

            # Final redirect to frontend
            params = {
                "status": "success",
                "amount": amount_naira,
                "rp": rp_added,
                "plan": plan
            }
            query = urllib.parse.urlencode(params)
            success_url = f"{frontend.rstrip('/')}/subscription/verify-success?{query}"

            return redirect(success_url)

        except Exception as e:
            print("🔥 Verify payment error:", e)
            # fallback redirect (avoid tuple errors)
            fallback = "https://goalfest.ng"
            return redirect(f"{fallback}/subscription/verify-success?status=failed")


    


