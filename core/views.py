import os, random
import requests
from django.conf import settings
from rest_framework import viewsets, permissions, generics, status
from rest_framework.decorators import action, api_view
from rest_framework.response import Response
from core.models import *
from django.db.models import Sum, Q, F, Value
from .serializers import *
from rest_framework.permissions import AllowAny
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from django.contrib.auth import get_user_model
from datetime import timedelta
from .utils import handle_exception
from django.db import IntegrityError
from django.shortcuts import redirect
from django.db.models.functions import Coalesce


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
        category_id = self.request.query_params.get("category")
        difficulty = self.request.query_params.get("difficulty")

        queryset = Question.objects.all()
        if category_id:
         queryset = queryset.filter(category_id=category_id)
        if difficulty:
         queryset = queryset.filter(difficulty__iexact=difficulty)

         # ✅ Randomize order
        queryset = list(queryset)
        random.shuffle(queryset)

        return queryset




# -----------------------------
# User ViewSet
# -----------------------------

class UserViewSet(viewsets.ModelViewSet):
    """
    Handles user management, wallet operations, reward tracking,
    and leaderboard functionality for Vasnet games.
    """

    serializer_class = UserSerializer

    def get_queryset(self):
        """
        Supports ?period=weekly or ?period=monthly for leaderboard filtering.
        Defaults to all-time leaderboard sorted by total_points.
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
        amount = request.data.get("amount")

        try:
            amount = int(amount)
        except (ValueError, TypeError):
            return Response({"error": "Invalid amount"}, status=status.HTTP_400_BAD_REQUEST)

        if amount <= 0:
            return Response({"error": "Amount must be greater than zero"}, status=status.HTTP_400_BAD_REQUEST)

        if user.wallet_points < amount:
            return Response({"error": "Insufficient wallet balance"}, status=status.HTTP_400_BAD_REQUEST)

        user.wallet_points -= amount
        user.save()

        Transaction.objects.create(
            user=user,
            score=-amount,  # Negative for deduction
            category=None,
            difficulty="Coin Deduction",
            created_at=timezone.now(),
        )

        self.log_reward(user, "Question Attempt Deduction", points_spent=amount)

        return Response({
            "message": f"{amount} coins deducted successfully.",
            "wallet_points": user.wallet_points
        }, status=status.HTTP_200_OK)

    # 🏆 Update leaderboard (reward points, not wallet)
    @action(detail=True, methods=['post'])
    def update_rewards(self, request, pk=None):
        """
        Add reward points to leaderboard after gameplay.
        Example: {"points_gained": 50}
        """
        user = self.get_object()
        points_gained = request.data.get("points_gained", 0)

        try:
            points_gained = int(points_gained)
        except (ValueError, TypeError):
            return Response({"error": "Invalid points value"}, status=status.HTTP_400_BAD_REQUEST)

        user.total_points += points_gained
        user.save()

        Transaction.objects.create(
            user=user,
            score=points_gained,
            category=None,
            difficulty="Game Reward",
            created_at=timezone.now(),
        )

        self.log_reward(user, f"Game Reward (+{points_gained} pts)", points_earned=points_gained)

        return Response({
            "message": "Reward points updated successfully.",
            "total_points": user.total_points
        }, status=status.HTTP_200_OK)
        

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

class TransactionViewSet(viewsets.ModelViewSet):
    queryset = Transaction.objects.all()
    serializer_class = TransactionSerializer
    
# -----------------------------
# Leaderboard ViewSet
# -----------------------------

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

        # 🧩 Base queryset: all active users
        qs = User.objects.filter(is_active=True)

        # 🏆 All-Time Leaderboard (uses User.total_points)
        if not period or period == "all":
            qs = qs.order_by("-total_points")

        # 🕒 Weekly Leaderboard
        elif period == "weekly":
            leaderboard_entries = Leaderboard.objects.filter(
                week=current_week
            )
            if game_name:
                leaderboard_entries = leaderboard_entries.filter(game__name__icontains=game_name)

            # Aggregate total weekly points per user
            user_points = (
                leaderboard_entries
                .values("user")
                .annotate(total_points=Sum("points"))
                .order_by("-total_points")
            )

            user_ids = [u["user"] for u in user_points]
            preserved_order = {uid: i for i, uid in enumerate(user_ids)}

            qs = qs.filter(id__in=user_ids).annotate(
                weekly_points=Sum("leaderboard__points", filter=Q(leaderboard__week=current_week))
            ).order_by("-weekly_points")

        # 📆 Monthly Leaderboard
        elif period == "monthly":
            leaderboard_entries = Leaderboard.objects.filter(
                month=current_month
            )
            if game_name:
                leaderboard_entries = leaderboard_entries.filter(game__name__icontains=game_name)

            user_points = (
                leaderboard_entries
                .values("user")
                .annotate(total_points=Sum("points"))
                .order_by("-total_points")
            )

            user_ids = [u["user"] for u in user_points]
            preserved_order = {uid: i for i, uid in enumerate(user_ids)}

            qs = qs.filter(id__in=user_ids).annotate(
                monthly_points=Sum("leaderboard__points", filter=Q(leaderboard__month=current_month))
            ).order_by("-monthly_points")

        return qs[:10]



    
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
            amount = request.data.get("amount")
            plan = request.data.get("plan", "daily")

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

            paystack_amount = amount * 100
            callback_url = f"{settings.BACKEND_URL.rstrip('/')}/api/subscriptions/verify_payment/"



            payload = {
                "email": user.email or "testuser@vasnet.com",
                "amount": paystack_amount,
                "callback_url": callback_url,
                "metadata": {
                    "user_id": user.id,
                    "plan": plan,
                    "amount": amount,
                },
            }

            headers = {
                "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
                "Content-Type": "application/json",
            }

            print("🚀 Sending to Paystack:", payload)
            response = requests.post("https://api.paystack.co/transaction/initialize", json=payload, headers=headers)
            print("🔹 Paystack response:", response.text)

            data = response.json()
            if response.status_code != 200 or not data.get("status"):
                return Response(
                    {"error": "Paystack initialization failed", "details": data},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            return Response(data, status=status.HTTP_200_OK)

        # except Exception as e:
        #     print("🔥 Initialize payment error:", e)
        #     return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        
        except Exception as e:
            import traceback
            print("🔥 Initialize payment error:", e)
            traceback.print_exc()  # ✅ this prints the full error trace in your backend console/logs
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)



    @action(detail=False, methods=["get"])
    def verify_payment(self, request):
        try:
            reference = request.query_params.get("reference")
            if not reference:
                return Response({"error": "Missing reference"}, status=status.HTTP_400_BAD_REQUEST)

            headers = {
                "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
                "Content-Type": "application/json",
            }

            # Verify payment with Paystack
            response = requests.get(f"https://api.paystack.co/transaction/verify/{reference}", headers=headers)
            data = response.json()

            if response.status_code != 200 or not data.get("status"):
                return Response({"error": "Verification failed", "details": data}, status=status.HTTP_400_BAD_REQUEST)

            transaction_data = data.get("data", {})
            metadata = transaction_data.get("metadata", {})

            user_id = metadata.get("user_id")
            plan = metadata.get("plan", "daily")
            amount_kobo = int(transaction_data.get("amount", 0))
            amount_naira = amount_kobo / 100  # kobo → ₦

            user = User.objects.filter(id=user_id).first()
            if not user:
                return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

            rp_added = int(amount_naira * 10)

            # Update wallet
            user.wallet_points += rp_added
            user.save()

            # Log transaction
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

            # ✅ Redirect back to frontend success page
            success_url = f"{settings.FRONTEND_URL.rstrip('/')}/subscription/verify-success?status=success&amount={amount_naira}&rp={rp_added}"
            return redirect(success_url)

        except Exception as e:
            print("🔥 Verify payment error:", e)
            error_url = f"{settings.FRONTEND_URL.rstrip('/')}/subscription/verify-success?status=failed"
            return redirect(error_url)


