from rest_framework import serializers
from .models import *

class GameSerializer(serializers.ModelSerializer):
    class Meta:
        model = Game
        fields = ['id', 'name', 'domain', 'description', 'logo']


class CategorySerializer(serializers.ModelSerializer):
    game_id = serializers.PrimaryKeyRelatedField(
        queryset=Game.objects.all(),
        source="game",
        write_only=True
    )
    game = GameSerializer(read_only=True)

    class Meta:
        model = Category
        fields = ['id', 'name', 'description', 'game', 'game_id']


class QuestionSerializer(serializers.ModelSerializer):
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(),
        source="category",
        write_only=True
    )
    category = CategorySerializer(read_only=True)

    class Meta:
        model = Question
        fields = [
            'id', 'text', 'optionA', 'optionB', 'optionC',
            'correct_option', 'difficulty', 'points',
            'category', 'category_id'
        ]



class TransactionSerializer(serializers.ModelSerializer):
    user_username = serializers.CharField(source="user.username", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Transaction
        fields = [
            "id",
            "user_username",
            "game",
            "category_name",
            "difficulty",
            "amount",
            "score",
            "created_at",
        ]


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
        
class AdminUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdminUser
        fields = [
            "id", "full_name", "email", "phone",
            "status", "date_created", "password"
        ]
        extra_kwargs = {
            "password": {"write_only": True},
        }

    def create(self, validated_data):
        password = validated_data.pop("password", None)
        user = AdminUser(**validated_data)
        if password:
            user.set_password(password)
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        if password:
            instance.set_password(password)
        instance.save()
        return instance

