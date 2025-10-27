import os
import requests
from django.conf import settings
from rest_framework import viewsets, permissions, generics, status
from rest_framework.decorators import action, api_view
from rest_framework.response import Response
from .models import *
from .serializers import *
from rest_framework.permissions import AllowAny
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from django.contrib.auth import get_user_model
from datetime import timedelta
from .utils import handle_exception



PAYSTACK_SECRET_KEY = os.getenv('PAYSTACK_SECRET_KEY')

def send_payout(winner):
    """Trigger Paystack transfer"""
    headers = {
        "Authorization": f"Bearer {PAYSTACK_SECRET_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "source": "balance",
        "reason": f"{winner.reward_type} reward for {winner.user.username}",
        "amount": winner.points * 10,  # Example conversion: 10 NGN per point
        "recipient": "RCP_tbd"  # Replace with your verified recipient ID later
    }

    response = requests.post(
        "https://api.paystack.co/transfer", json=payload, headers=headers)

    if response.status_code == 200:
        data = response.json()
        winner.reward_status = 'Paid'
        winner.payout_ref = data.get('data', {}).get('reference', '')
        winner.save()
        return True
    return False



User = get_user_model()

@api_view(['POST'])
def signup(request):
    username = request.data.get('username')
    email = request.data.get('email')
    phone = request.data.get('phone')

    if not all([username, email, phone]):
        return Response({'error': 'All fields are required.'}, status=status.HTTP_400_BAD_REQUEST)

    if User.objects.filter(phone=phone).exists():
        return Response({'error': 'User with this phone number already exists.'}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.create(username=username, email=email, phone=phone)
    serializer = UserSerializer(user)
    return Response({'message': 'User created successfully.', 'user': serializer.data}, status=status.HTTP_201_CREATED)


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


# class QuestionViewSet(viewsets.ModelViewSet):
#     queryset = Question.objects.all()
#     serializer_class = QuestionSerializer
#     # permission_classes = [permissions.AllowAny]

#     def get_queryset(self):
#         category_name = self.request.query_params.get('category')
#         difficulty = self.request.query_params.get('difficulty')

#         qs = Question.objects.all()
#         if category_name:
#             qs = qs.filter(category__name__icontains=category_name)
#         if difficulty:
#             qs = qs.filter(difficulty__iexact=difficulty)
#         return qs

#     # Custom endpoint to answer a question
#     @action(detail=True, methods=['post'])
#     def answer(self, request, pk=None):
#         """Check answer, update score + wallet + leaderboard"""
#         question = self.get_object()
#         user_id = request.data.get('user_id')
#         selected_option = request.data.get('answer')

#         if not user_id or not selected_option:
#             return handle_exception("User not found", 404)

#         try:
#             user = User.objects.get(id=user_id)
#         except User.DoesNotExist:
#             return handle_exception("User not found", 404)

#         # Deduct points based on difficulty
#         cost_map = {'Easy': 50, 'Medium': 100, 'Hard': 150}
#         cost = cost_map.get(question.difficulty, 50)

#         if user.wallet_points < cost:
#             return Response({"error": "Insufficient wallet points"}, status=400)

#         user.wallet_points -= cost

#         # Check answer correctness
#         if selected_option == question.correct_option:
#             gain_map = {'Easy': 5, 'Medium': 10, 'Hard': 15}
#             gain = gain_map.get(question.difficulty, 5)
#             user.total_points += gain

#             # Update leaderboard
#             now = timezone.now()
#             week_num = now.isocalendar()[1]
#             month_num = now.month
#             lb, _ = Leaderboard.objects.get_or_create(
#                 user=user,
#                 game=question.category.game,
#                 week=week_num,
#                 month=month_num,
#                 defaults={'points': 0}
#             )
#             lb.points += gain
#             lb.save()

#             user.save()
#             return Response({"message": "Correct!", "points_awarded": gain, "wallet_balance": user.wallet_points})
#         else:
#             user.save()
#             return Response({"message": "Wrong answer!", "wallet_balance": user.wallet_points})


# -----------------------------
# User ViewSet
# -----------------------------

class UserViewSet(viewsets.ModelViewSet):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    # permission_classes = [permissions.IsAuthenticated]

    @action(detail=True, methods=['get'])
    def wallet(self, request, pk=None):
        user = self.get_object()
        return Response({"wallet_points": user.wallet_points})

# -----------------------------
# Transaction ViewSet
# -----------------------------

class TransactionViewSet(viewsets.ModelViewSet):
    queryset = Transaction.objects.all()
    serializer_class = TransactionSerializer
    # permission_classes = [permissions.IsAuthenticated]
    
# -----------------------------
# Leaderboard ViewSet
# -----------------------------
   
class LeaderboardViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Leaderboard.objects.all()
    serializer_class = LeaderboardSerializer
    # permission_classes = [permissions.AllowAny]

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
    # permission_classes = [permissions.AllowAny]

    @action(detail=True, methods=['post'])
    def mark_paid(self, request, pk=None):
        winner = self.get_object()
        winner.reward_status = 'Paid'
        winner.save()
        return Response({"message": f"{winner.user.username}'s reward marked as paid"})


