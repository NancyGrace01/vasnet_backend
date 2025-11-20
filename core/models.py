from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
from datetime import timedelta

# -----------------------------
# 1.  Game (Naija IQ, SkillUp Naija, GoalFest)
# -----------------------------
class Game(models.Model):
    name = models.CharField(max_length=100, unique=True)
    domain = models.URLField()
    logo = models.ImageField(upload_to='logos/', blank=True, null=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


# -----------------------------
# 2.  Custom User
# -----------------------------
class User(AbstractUser):
    phone = models.CharField(max_length=15, unique=True)
    wallet_points = models.PositiveIntegerField(default=300)
    total_points = models.PositiveIntegerField(default=0)
    current_game = models.ForeignKey(
        Game, on_delete=models.SET_NULL, null=True, blank=True, related_name="users",)
    is_admin = models.BooleanField(default=False)
    
    bank_name = models.CharField(max_length=100, blank=True, null=True)
    account_number = models.CharField(max_length=20, blank=True, null=True)
    account_name = models.CharField(max_length=100, blank=True, null=True)
    
    def has_active_subscription(self):
        sub = Subscription.objects.filter(user=self, is_active=True).first()
        return bool(sub and sub.expires_at and sub.expires_at > timezone.now())



    def __str__(self):
        return self.username or self.phone


# -----------------------------
# 3.  Category
# -----------------------------
class Category(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)

    class Meta:
        unique_together = ('game', 'name')

    def __str__(self):
        return f"{self.game.name} - {self.name}"


# -----------------------------
# 4.  Question
# -----------------------------
class Question(models.Model):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField()
    optionA = models.CharField(max_length=255)
    optionB = models.CharField(max_length=255)
    optionC = models.CharField(max_length=255)
    correct_option = models.CharField(max_length=1, choices=[
        ('A', 'A'), ('B', 'B'), ('C', 'C')])
    difficulty = models.CharField(max_length=20, choices=[
        ('Easy', 'Easy'),
        ('Medium', 'Medium'),
        ('Hard', 'Hard'),
    ])
    points = models.IntegerField(default=5)

    def __str__(self):
        return f"{self.category.name}: {self.text[:50]}"


# -----------------------------
# 5.  Transaction
# -----------------------------
class Transaction(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="transactions")
    game = models.CharField(max_length=50, null=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True)
    difficulty = models.CharField(max_length=100, null=True, blank=True)

    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # <-- NEW
    score = models.IntegerField(default=0)
    metadata = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} - ₦{self.amount} ({self.difficulty})"



# -----------------------------
# 6.  Leaderboard
# -----------------------------
class Leaderboard(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    points = models.IntegerField(default=0)
    week = models.IntegerField()
    month = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('game', 'user', 'week', 'month')

    def __str__(self):
        return f"{self.user.username} - {self.game.name} ({self.points} pts)"
    
# -----------------------------
# 7.  Winner
# -----------------------------
    
class Winner(models.Model):
    REWARD_TYPES = [
        ('Weekly', 'Weekly'),
        ('Monthly', 'Monthly'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    game = models.ForeignKey(Game, on_delete=models.CASCADE)
    points = models.IntegerField()
    reward_type = models.CharField(max_length=20, choices=REWARD_TYPES)
    reward_status = models.CharField(max_length=20, default='Pending')  # Pending / Paid
    payout_ref = models.CharField(max_length=100, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} - {self.reward_type} ({self.points} pts)"


# -----------------------------
# 8.  RewardHistory
# -----------------------------


class RewardHistory(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reward_history")
    description = models.CharField(max_length=255)  # e.g. "Correct answer bonus", "Signup bonus", etc.
    points_earned = models.IntegerField(default=0)
    points_spent = models.IntegerField(default=0)
    balance_after = models.IntegerField(default=0)  # user.wallet_points after transaction
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} - {self.description} ({self.created_at.date()})"


# -----------------------------
# 9.  Subscription
# -----------------------------

class Subscription(models.Model):
    PLAN_CHOICES = [
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    plan_type = models.CharField(max_length=10, choices=PLAN_CHOICES)
    amount = models.PositiveIntegerField()
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.user.username} - {self.plan_type} ({'Active' if self.is_active else 'Inactive'})"

# -----------------------------
# 10.  System Settings
# -----------------------------

class SystemSettings(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="settings")
    game_name = models.CharField(max_length=255, blank=True)
    domain = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)

    maintenance_mode = models.BooleanField(default=False)

    points_easy = models.IntegerField(default=0)
    points_medium = models.IntegerField(default=0)
    points_hard = models.IntegerField(default=0)

    enable_easy = models.BooleanField(default=True)
    enable_medium = models.BooleanField(default=True)
    enable_hard = models.BooleanField(default=True)

    game_logo = models.ImageField(upload_to="logos/", blank=True, null=True)
    banner_image = models.ImageField(upload_to="banners/", blank=True, null=True)

    wallet_conversion_rate = models.FloatField(default=1.0)
    min_withdrawal = models.IntegerField(default=0)

    welcome_message = models.TextField(blank=True)
    rules_and_terms = models.TextField(blank=True)

    allow_signups = models.BooleanField(default=True)
    debug_mode = models.BooleanField(default=False)
