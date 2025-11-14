from rest_framework import serializers
from .models import *


class GameSerializer(serializers.ModelSerializer):
    class Meta:
        model = Game
        fields = ['id', 'name', 'domain', 'description', 'logo']


class CategorySerializer(serializers.ModelSerializer):
    game = GameSerializer(read_only=True)

    class Meta:
        model = Category
        fields = ['id', 'name', 'description', 'game']


class QuestionSerializer(serializers.ModelSerializer):
    category = serializers.StringRelatedField()

    class Meta:
        model = Question
        fields = ['id', 'text', 'optionA', 'optionB', 'optionC', 'correct_option', 'difficulty', 'points', 'category']


class TransactionSerializer(serializers.ModelSerializer):
    user = serializers.StringRelatedField()

    class Meta:
        model = Transaction
        fields = ['id', 'user', 'amount', 'points_added', 'type', 'status', 'created_at']


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "phone",
            "wallet_points",
            "total_points",
            "bank_name",
            "account_number",
            "account_name",
        ]



# class LeaderboardSerializer(serializers.ModelSerializer):
#     user = serializers.StringRelatedField()
#     game = serializers.StringRelatedField()

#     class Meta:
#         model = Leaderboard
#         fields = ['id', 'user', 'game', 'points', 'week', 'month', 'created_at']
        


class WinnerSerializer(serializers.ModelSerializer):
    user = serializers.StringRelatedField()
    game = serializers.StringRelatedField()

    class Meta:
        model = Winner
        fields = ['id', 'user', 'game', 'points', 'reward_type',
                  'reward_status', 'payout_ref', 'created_at']



class RewardHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = RewardHistory
        fields = [
            "id",
            "description",
            "points_earned",
            "points_spent",
            "balance_after",
            "created_at"
        ]

