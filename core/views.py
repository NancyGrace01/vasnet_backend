import os
import requests
from django.conf import settings
from rest_framework import viewsets, permissions, generics, status
from rest_framework.decorators import action, api_view
from rest_framework.response import Response
from core.models import *
from django.db.models import Sum, Q
from .serializers import *
from rest_framework.permissions import AllowAny
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from django.contrib.auth import get_user_model
from datetime import timedelta
from .utils import handle_exception
from django.db import IntegrityError


# class SubscriptionViewSet(viewsets.ViewSet):

#     @action(detail=False, methods=["post"])
#     def initialize_payment(self, request):
#         """
#         Starts a Paystack payment session for wallet top-up or subscription.
#         Body: { "user_id": 15, "plan": "daily", "amount": 100 }
#         """
#         user_id = request.data.get("user_id")
#         plan = request.data.get("plan")
#         amount = int(request.data.get("amount", 0))

#         try:
#             user = User.objects.get(id=user_id)
#         except User.DoesNotExist:
#             return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

#         if amount <= 0:
#             return Response({"error": "Invalid amount"}, status=status.HTTP_400_BAD_REQUEST)

#         # Paystack expects amount in kobo
#         paystack_amount = amount * 100

#         headers = {
#             "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
#             "Content-Type": "application/json",
#         }
#         data = {
#             "email": user.email,
#             "amount": paystack_amount,
#             "callback_url": f"{settings.FRONTEND_URL}/subscription/verify",
#         }

#         r = requests.post("https://api.paystack.co/transaction/initialize", headers=headers, json=data)
#         response_data = r.json()

#         if r.status_code != 200:
#             return Response({"error": response_data}, status=status.HTTP_400_BAD_REQUEST)

#         # Save transaction record
#         Transaction.objects.create(
#             user=user,
#             score=0,
#             difficulty="Subscription Init",
#             category=None,
#             created_at=timezone.now(),
#         )

#         # Optionally create a pending subscription
#         Subscription.objects.create(
#             user=user,
#             plan_type=plan,
#             amount=amount,
#             is_active=False,
#         )

#         return Response(response_data, status=status.HTTP_200_OK)

#     @action(detail=False, methods=["get"])
#     def verify_payment(self, request):
#         """
#         Verify payment after Paystack redirects to callback.
#         Query param: reference=<ref>
#         """
#         reference = request.query_params.get("reference")

#         headers = {
#             "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
#         }

#         r = requests.get(f"https://api.paystack.co/transaction/verify/{reference}", headers=headers)
#         response_data = r.json()

#         if r.status_code != 200 or response_data["data"]["status"] != "success":
#             return Response({"error": "Payment verification failed"}, status=status.HTTP_400_BAD_REQUEST)

#         email = response_data["data"]["customer"]["email"]
#         amount = response_data["data"]["amount"] // 100  # convert from kobo

#         try:
#             user = User.objects.get(email=email)
#         except User.DoesNotExist:
#             return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

#         # Convert amount (₦) → RP (10:1 ratio)
#         rp_to_add = amount * 10
#         user.wallet_points += rp_to_add
#         user.save()

#         # Activate subscription
#         Subscription.objects.filter(user=user, is_active=False).update(
#             is_active=True,
#             expires_at=timezone.now() + timedelta(days=1 if "daily" in response_data["data"]["metadata"].get("plan", "") else 7)
#         )

#         Transaction.objects.create(
#             user=user,
#             score=rp_to_add,
#             category=None,
#             difficulty=f"Subscription Payment ₦{amount}",
#             created_at=timezone.now(),
#         )

#         return Response({
#             "message": "Payment verified successfully!",
#             "wallet_points": user.wallet_points,
#             "amount_paid": amount,
#             "rp_added": rp_to_add,
#         }, status=status.HTTP_200_OK)



# PAYSTACK_SECRET_KEY = os.getenv('PAYSTACK_SECRET_KEY')

# def send_payout(winner):
#     """Trigger Paystack transfer"""
#     headers = {
#         "Authorization": f"Bearer {PAYSTACK_SECRET_KEY}",
#         "Content-Type": "application/json",
#     }

#     payload = {
#         "source": "balance",
#         "reason": f"{winner.reward_type} reward for {winner.user.username}",
#         "amount": winner.points * 10,  # Example conversion: 10 NGN per point
#         "recipient": "RCP_tbd"  # Replace with your verified recipient ID later
#     }

#     response = requests.post(
#         "https://api.paystack.co/transfer", json=payload, headers=headers)

#     if response.status_code == 200:
#         data = response.json()
#         winner.reward_status = 'Paid'
#         winner.payout_ref = data.get('data', {}).get('reference', '')
#         winner.save()
#         return True
#     return False



User = get_user_model()

@api_view(['POST'])
def signup(request): 
    username = request.data.get('username')
    email = request.data.get('email')
    phone = request.data.get('phone')

    # 🧩 Validate inputs
    if not all([username, email, phone]):
        return Response({'error': 'All fields are required.'}, status=status.HTTP_400_BAD_REQUEST)

    # 🧩 Check for duplicates
    if User.objects.filter(phone=phone).exists():
        return Response({'error': 'User with this phone number already exists.'}, status=status.HTTP_400_BAD_REQUEST)

    if User.objects.filter(email=email).exists():
        return Response({'error': 'User with this email already exists.'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        user = User.objects.create(username=username, email=email, phone=phone)
        serializer = UserSerializer(user)
        return Response({'message': 'User created successfully.', 'user': serializer.data}, status=status.HTTP_201_CREATED)

    except IntegrityError:
        return Response({'error': 'A user with these details already exists.'}, status=status.HTTP_400_BAD_REQUEST)



@api_view(['POST'])
def login(request):
    phone = request.data.get('phone')

    if not phone:
        return Response({'error': 'Phone number is required.'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        user = User.objects.get(phone=phone)
        serializer = UserSerializer(user)
        return Response({'message': 'Login successful.', 'user': serializer.data}, status=status.HTTP_200_OK)
    except User.DoesNotExist:
        return Response({'error': 'No user found with that phone number.'}, status=status.HTTP_404_NOT_FOUND)



@api_view(['GET'])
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



# -----------------------------
# Game ViewSet
# -----------------------------
class GameViewSet(viewsets.ModelViewSet):
    queryset = Game.objects.all()
    serializer_class = GameSerializer


# -----------------------------
# Category ViewSet
# -----------------------------
class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    # permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        game_name = self.request.query_params.get('game')
        if game_name:
            return Category.objects.filter(game__name__icontains=game_name)
        return super().get_queryset()


# -----------------------------
# Question ViewSet
# -----------------------------

class QuestionViewSet(viewsets.ModelViewSet):
    queryset = Question.objects.all()
    serializer_class = QuestionSerializer

    def get_queryset(self):
        category_param = self.request.query_params.get("category")
        difficulty = self.request.query_params.get("difficulty")

        qs = Question.objects.all()

        # ✅ Defensive check for category (convert safely to int if possible)
        if category_param:
            try:
                category_id = int(category_param)
                qs = qs.filter(category__id=category_id)
            except (ValueError, TypeError):
                # if it's not a number, fallback to name-based filter
                qs = qs.filter(category__name__icontains=category_param)

        if difficulty:
            qs = qs.filter(difficulty__iexact=difficulty)

        return qs



# -----------------------------
# User ViewSet
# -----------------------------

class UserViewSet(viewsets.ModelViewSet):
    serializer_class = UserSerializer

    def get_queryset(self):
        """
        Supports ?period=weekly or ?period=monthly for leaderboard.
        Defaults to all-time leaderboard if no period provided.
        """
        period = self.request.query_params.get("period")
        now = timezone.now()
        queryset = User.objects.all()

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
            queryset = queryset.order_by("-wallet_points")

        return queryset

    # 🧩 Helper: log reward transactions
    def log_reward(self, user, description, points_earned=0, points_spent=0):
        RewardHistory.objects.create(
            user=user,
            description=description,
            points_earned=points_earned,
            points_spent=points_spent,
            balance_after=user.wallet_points,
        )

    # 🎁 Signup bonus: credit 300RP
    def perform_create(self, serializer):
        user = serializer.save()
        user.wallet_points = 300
        user.save()

        Transaction.objects.create(
            user=user,
            score=300,
            category=None,
            difficulty="Signup Bonus",
            created_at=timezone.now(),
        )
        self.log_reward(user, "Signup Bonus", points_earned=300)

    # 🪙 Get user's wallet balance
    @action(detail=True, methods=['get'])
    def wallet(self, request, pk=None):
        user = self.get_object()
        return Response({
            "wallet_points": user.wallet_points,
            "total_points": user.total_points
        })

    # 💳 Top-up wallet (₦1 = 10RP)
    @action(detail=True, methods=['post'])
    def topup(self, request, pk=None):
        user = self.get_object()
        amount = request.data.get("amount")

        try:
            amount = int(amount)
        except (ValueError, TypeError):
            return Response({"error": "Invalid amount"}, status=status.HTTP_400_BAD_REQUEST)

        if amount < 100:
            return Response({"error": "Minimum top-up is ₦100"}, status=status.HTTP_400_BAD_REQUEST)

        points_to_add = amount * 10
        user.wallet_points += points_to_add
        user.save()

        Transaction.objects.create(
            user=user,
            score=points_to_add,
            category=None,
            difficulty="Wallet Top-Up",
            created_at=timezone.now(),
        )
        self.log_reward(user, f"Wallet Top-up (₦{amount})", points_earned=points_to_add)

        return Response({
            "message": f"Wallet credited with {points_to_add} RP",
            "wallet_points": user.wallet_points
        })

    # 🔻 Deduct RP during gameplay
    @action(detail=True, methods=['post'])
    def deduct_wallet(self, request, pk=None):
        user = self.get_object()
        amount = request.data.get("amount")

        try:
            amount = int(amount)
        except (ValueError, TypeError):
            return Response({"error": "Invalid amount value"}, status=status.HTTP_400_BAD_REQUEST)

        if amount <= 0:
            return Response({"error": "Amount must be greater than zero"}, status=status.HTTP_400_BAD_REQUEST)

        if user.wallet_points < amount:
            return Response({"error": "Insufficient wallet balance"}, status=status.HTTP_400_BAD_REQUEST)

        user.wallet_points -= amount
        user.save()

        Transaction.objects.create(
            user=user,
            score=-amount,
            difficulty="RP Deduction",
            category=None,
            created_at=timezone.now(),
        )
        self.log_reward(user, "Question Attempt Deduction", points_spent=amount)

        return Response({
            "message": f"{amount} RP deducted successfully.",
            "wallet_points": user.wallet_points
        })

    # 🎯 Update wallet and total points after game
    @action(detail=True, methods=['post'])
    def update_wallet(self, request, pk=None):
        user = self.get_object()
        points_gained = request.data.get("points_gained", 0)
        rp_spent = request.data.get("rp_spent", 0)

        try:
            points_gained = int(points_gained)
            rp_spent = int(rp_spent)
        except (ValueError, TypeError):
            return Response({"error": "Invalid data provided"}, status=status.HTTP_400_BAD_REQUEST)

        # Only update earned points here. Do NOT deduct rp_spent again (deduct_wallet already did that per question)
        user.total_points += points_gained
        user.save()

        # Log final game transaction
        Transaction.objects.create(
            user=user,
            score=points_gained,
            category=None,
            difficulty=f"Game Completed ({rp_spent} RP spent)",
            created_at=timezone.now(),
        )

        # Log to reward history
        self.log_reward(
            user,
            f"Game Completed ({rp_spent} RP spent)",
            points_earned=points_gained,
            points_spent=rp_spent
        )

        return Response({
            "message": "Game results recorded successfully.",
            "points_gained": points_gained,
            "rp_spent": rp_spent,
            "wallet_points": user.wallet_points,
            "total_points": user.total_points
        })



# -----------------------------
# Transaction ViewSet
# -----------------------------

class TransactionViewSet(viewsets.ModelViewSet):
    queryset = Transaction.objects.all()
    serializer_class = TransactionSerializer
    
# -----------------------------
# Leaderboard ViewSet
# -----------------------------
   
class LeaderboardViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Leaderboard.objects.all()
    serializer_class = LeaderboardSerializer

    def get_queryset(self):
        """Filter leaderboard by game and time period"""
        qs = Leaderboard.objects.all()
        game = self.request.query_params.get('game')
        period = self.request.query_params.get('period')  # weekly or monthly

        if game:
            qs = qs.filter(game__name__icontains=game)

        now = timezone.now()
        if period == "weekly":
            week_num = now.isocalendar()[1]
            qs = qs.filter(week=week_num)
        elif period == "monthly":
            qs = qs.filter(month=now.month)

        return qs.order_by('-points')[:10]  # top 10 players
    
# -----------------------------
# Winner ViewSet
# -----------------------------

class WinnerViewSet(viewsets.ModelViewSet):
    queryset = Winner.objects.all()
    serializer_class = WinnerSerializer

    @action(detail=True, methods=['post'])
    def mark_paid(self, request, pk=None):
        winner = self.get_object()
        winner.reward_status = 'Paid'
        winner.save()
        return Response({"message": f"{winner.user.username}'s reward marked as paid"})


# -----------------------------
# RewardHistory ViewSet
# -----------------------------

class RewardHistoryViewSet(viewsets.ModelViewSet):
    queryset = RewardHistory.objects.all()
    serializer_class = RewardHistorySerializer

    def get_queryset(self):
        """
        Optionally filter by user ID (?user=<id>).
        """
        user_id = self.request.query_params.get("user")
        if user_id:
            return RewardHistory.objects.filter(user_id=user_id).order_by("-created_at")
        return RewardHistory.objects.all()
    


class SubscriptionViewSet(viewsets.ViewSet):
    """
    Handles Paystack payment initialization and verification for subscriptions.
    """

    @action(detail=False, methods=["post"])
    def initialize_payment(self, request):
        try:
            user_id = request.data.get("user_id")
            amount = int(request.data.get("amount"))
            plan = request.data.get("plan", "daily")

            if not user_id or not amount:
                return Response({"error": "Missing user_id or amount"}, status=status.HTTP_400_BAD_REQUEST)

            user = User.objects.filter(id=user_id).first()
            if not user:
                return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

            # Convert to kobo (Paystack expects amount in kobo)
            paystack_amount = amount * 100

            # Prepare payload
            headers = {
                "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
                "Content-Type": "application/json",
            }

            payload = {
                "email": user.email or "testuser@example.com",
                "amount": paystack_amount,
                "callback_url": f"{settings.FRONTEND_URL}/subscription/verify",
                "metadata": {
                    "user_id": user.id,
                    "plan": plan,
                    "amount": amount,
                },
            }

            # Send request to Paystack
            response = requests.post("https://api.paystack.co/transaction/initialize", json=payload, headers=headers)
            data = response.json()

            if response.status_code != 200 or not data.get("status"):
                return Response(
                    {"error": "Paystack initialization failed", "details": data},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            return Response(data, status=status.HTTP_200_OK)

        except Exception as e:
            print("🔥 Initialize payment error:", e)
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=["get"])
    def verify_payment(self, request):
        try:
            reference = request.query_params.get("reference")
            if not reference:
                return Response({"error": "Missing reference"}, status=status.HTTP_400_BAD_REQUEST)

            headers = {"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"}
            response = requests.get(f"https://api.paystack.co/transaction/verify/{reference}", headers=headers)
            data = response.json()

            if not data.get("status"):
                return Response({"error": "Verification failed", "details": data}, status=status.HTTP_400_BAD_REQUEST)

            metadata = data["data"]["metadata"]
            user_id = metadata.get("user_id")
            amount = metadata.get("amount")

            user = User.objects.filter(id=user_id).first()
            if not user:
                return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

            # Credit RP to wallet (₦1 = 10 RP)
            rp_added = amount * 10
            user.wallet_points += rp_added
            user.save()

            # Log transaction
            Transaction.objects.create(
                user=user,
                score=rp_added,
                difficulty="Subscription Top-up",
                category=None,
                created_at=timezone.now(),
            )

            RewardHistory.objects.create(
                user=user,
                description=f"Subscription Top-up (₦{amount})",
                points_earned=rp_added,
                balance_after=user.wallet_points,
            )

            return Response(
                {
                    "message": "Payment verified successfully!",
                    "wallet_points": user.wallet_points,
                    "amount_paid": amount,
                    "rp_added": rp_added,
                },
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            print("🔥 Verify payment error:", e)
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

