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
    plan = serializers.SerializerMethodField()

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
            "plan",
            "created_at",
        ]

    def get_plan(self, obj):
        if obj.metadata and isinstance(obj.metadata, dict):
            return obj.metadata.get("plan", "-")
        return "-"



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
            "date_joined",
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
            "date_created": {"read_only": True},
        }

    def create(self, validated_data):
        password = validated_data.pop("password", None)
        # ensure date_created is set if model does not supply default
        if "date_created" not in validated_data or not validated_data.get("date_created"):
            validated_data["date_created"] = timezone.now()

        user = AdminUser(**validated_data)
        if password:
            user.set_password(password)
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)

        # Prevent accidental clearing of date_created; if missing, ensure it's set
        if not getattr(instance, "date_created", None):
            instance.date_created = timezone.now()

        for k, v in validated_data.items():
            # don't overwrite date_created from payload (it's read_only)
            if k == "date_created":
                continue
            setattr(instance, k, v)

        if password:
            instance.set_password(password)
        instance.save()
        return instance

    
    
# class ContactMessageSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = ContactMessage
#         fields = "__all__"


class SubscriptionAdminSerializer(serializers.ModelSerializer):
    user_username = serializers.CharField(source="user.username", read_only=True)
    user_email = serializers.CharField(source="user.email", read_only=True)
    created_at = serializers.DateTimeField(format=None, read_only=True) 
    expires_at = serializers.DateTimeField(format=None, read_only=True)

    class Meta:
        model = Subscription
        fields = [
            "id",
            "user_username",
            "user_email",
            "amount",
            "plan_type",
            "created_at",
            "expires_at",
            "is_active",
        ]

class ContactMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactMessage
        fields = [
            "id",
            "game",
            "user",
            "name",
            "email",
            "message",
            "created_at",
            "is_read",
            "source",
            "ip_address",
            "user_agent",
        ]


class LeaderboardUserSerializer(serializers.ModelSerializer):
    weekly_points = serializers.IntegerField(read_only=True)
    monthly_points = serializers.IntegerField(read_only=True)
    recent_points = serializers.IntegerField(read_only=True)
    total_points = serializers.IntegerField(
        source="computed_total_points",
        read_only=True
    )

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "weekly_points",
            "monthly_points",
            "total_points",
            "recent_points",
        ]

