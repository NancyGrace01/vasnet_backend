import os, random
import requests
import urllib.parse
import pandas as pd
from django.conf import settings
from rest_framework import viewsets, permissions, generics, status, mixins
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from core.models import *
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
        serializer = UserSerializer(user)
        return Response(
            {'message': 'User created successfully.', 'user': serializer.data},
            status=status.HTTP_201_CREATED
        )

    except IntegrityError:
        # Now, any IntegrityError is unexpected because we removed global constraints.
        return Response(
            {'error': 'Kindly use a different username.'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )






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



# class LeaderboardViewSet(viewsets.ReadOnlyModelViewSet):
#     """
#     Leaderboard dynamically based on Leaderboard model.
#     Supports ?game= and ?period=weekly/monthly filters.
#     """
#     serializer_class = UserSerializer

#     def get_queryset(self):
#         game_name = self.request.query_params.get("game")
#         period = self.request.query_params.get("period")

#         now = timezone.now()
#         current_week = now.isocalendar()[1]
#         current_month = now.month

#         # Base queryset: only users for that game
#         qs = User.objects.filter(is_active=True)

#         if game_name:
#             qs = qs.filter(current_game__name__iexact=game_name)

#         # -------------------------------
#         # ALL-TIME LEADERBOARD
#         # -------------------------------
#         if not period or period == "all":
#             return qs.order_by("-computed_total_points")[:10]

#         # -------------------------------
#         # WEEKLY LEADERBOARD
#         # -------------------------------
#         elif period == "weekly":
#             return (
#                 qs.annotate(
#                     weekly_points=Sum(
#                         "leaderboard__points",
#                         filter=Q(leaderboard__week=current_week, leaderboard__game__name__iexact=game_name)
#                     )
#                 )
#                 .order_by("-weekly_points")
#             )[:10]

#         # -------------------------------
#         # MONTHLY LEADERBOARD
#         # -------------------------------
#         elif period == "monthly":
#             return (
#                 qs.annotate(
#                     monthly_points=Sum(
#                         "leaderboard__points",
#                         filter=Q(leaderboard__month=current_month, leaderboard__game__name__iexact=game_name)
#                     )
#                 )
#                 .order_by("-monthly_points")
#             )[:10]




    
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
        subscription.expires_at = timezone.now()
        subscription.save()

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

            # 1) metadata.game_id — not used but support it anyway
            game_id = metadata.get("game_id")
            if game_id:
                game_obj = Game.objects.filter(id=game_id).first()

            # 2) metadata.game (string)
            if not game_obj:
                raw_game = metadata.get("game")
                if raw_game:
                    norm = self.normalize_game(raw_game)
                    game_obj = (
                        Game.objects.filter(name__icontains=raw_game).first()
                        or Game.objects.filter(name__icontains=norm).first()
                    )

            # 3) fallback: user's current game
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
                frontend = game_obj.domain  # fallback to domain

            if not frontend:
                frontend = "https://goalfest.ng"  # last fallback

            # ----------------------------------------
            # USER + SUBSCRIPTION LOGIC
            # ----------------------------------------
            user = User.objects.filter(id=user_id).first()
            if not user:
                return redirect(f"{frontend}/subscription/verify-success?status=failed")

            rp_added = int(amount_naira * 10)

            Subscription.objects.filter(user=user, is_active=True).update(is_active=False)

            now = timezone.now()
            expires_at = now + (timedelta(hours=24) if plan == "daily" else timedelta(days=7))

            sub = Subscription.objects.create(
                user=user,
                plan_type=plan,
                amount=int(amount_naira),
                is_active=True,
                # created_at=now,   # optional — you can remove since auto_now_add=True
                expires_at=expires_at
            )
            print("🟢 Created subscription:", sub.id, sub.is_active, sub.created_at, sub.expires_at)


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

            # Leaderboard update
            from core.models import Leaderboard
            current_week = now.isocalendar()[1]
            current_month = now.month

            lb, created = Leaderboard.objects.get_or_create(
                user=user,
                game=user.current_game,
                week=current_week,
                month=current_month,
                defaults={"points": rp_added},
            )

            if not created:
                lb.points += rp_added
                lb.save()

            # ----------------------------------------
            # SUCCESS REDIRECT
            # ----------------------------------------
            success_url = (
                f"{frontend}/subscription/verify-success"
                f"?status=success&amount={amount_naira}&rp={rp_added}&plan={plan}"
            )

            return redirect(success_url)

        except Exception as e:
            print("🔥 Verify payment error:", e)
            return redirect("https://goalfest.ng/subscription/verify-success?status=failed")




    


