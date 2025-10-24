from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
from datetime import timedelta

# -----------------------------
# 1.  Game (Naija IQ, SkillUp, GoalFest)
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
        Game, on_delete=models.SET_NULL, null=True, blank=True)
    is_admin = models.BooleanField(default=False)

    def __str__(self):
        return self.username or self.phone


# -----------------------------
# 3.  Category
# -----------------------------
class Category(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    class Meta:
        unique_together = ('game', 'name')

    def __str__(self):
        return f"{self.game.name} - {self.name}"


# -----------------------------
# 4.  Question
# -----------------------------
class Question(models.Model):
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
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
    TRANSACTION_TYPES = [
        ('Topup', 'Topup'),
        ('Bonus', 'Bonus'),
        ('Deduction', 'Deduction'),
        ('Reward', 'Reward'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    amount = models.FloatField(default=0.0)
    points_added = models.IntegerField(default=0)
    type = models.CharField(max_length=20, choices=TRANSACTION_TYPES)
    status = models.CharField(max_length=20, default='Success')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} - {self.type} ({self.points_added}pts)"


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

# class Winner(models.Model):
#     user = models.ForeignKey(User, on_delete=models.CASCADE)
#     game = models.ForeignKey(Game, on_delete=models.CASCADE)
#     reward_type = models.CharField(max_length=20, default='Weekly')
#     points = models.IntegerField()
#     date_awarded = models.DateTimeField(auto_now_add=True)

#     def __str__(self):
#         return f"{self.user.username} - {self.reward_type} Winner"
    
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

