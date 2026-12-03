from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
from datetime import timedelta
from django.contrib.auth.hashers import make_password, check_password
from django.conf import settings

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
    phone = models.CharField(max_length=15, unique=False, null=True, blank=True)

    wallet_points = models.PositiveIntegerField(default=300)
    total_points = models.PositiveIntegerField(default=0)
    current_game = models.ForeignKey(
        'core.Game', on_delete=models.SET_NULL, null=True, blank=True, related_name="users"
    )
    is_admin = models.BooleanField(default=False)

    bank_name = models.CharField(max_length=100, blank=True, null=True)
    account_number = models.CharField(max_length=20, blank=True, null=True)
    account_name = models.CharField(max_length=100, blank=True, null=True)

    def has_active_subscription(self):
        # 1. Get the latest subscription regardless of the is_active flag
        latest_sub = Subscription.objects.filter(user=self).order_by('-created_at').first()
        
        if not latest_sub or not latest_sub.expires_at:
            return False
        
        # 2. Check if the expiration date is in the future
        is_valid = latest_sub.expires_at > timezone.now()
        
        # 3. Log the check so you can see it in PythonAnywhere server logs
        print(f"DEBUG SUBSCRIPTION: User={self.username}, Expires={latest_sub.expires_at}, Valid={is_valid}")
        
        return is_valid

    def __str__(self):
        return self.username or self.phone

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["phone", "current_game"], name="unique_phone_per_game"),
        ]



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
    ENTRY_TYPES = (
        ("reward", "Reward Points"),    
        ("topup", "Wallet Topup Coins"), 
    )
    
    game = models.ForeignKey(Game, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    points = models.IntegerField(default=0)
    week = models.IntegerField()
    month = models.IntegerField()
    entry_type = models.CharField(max_length=20, choices=ENTRY_TYPES, default="reward")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('game', 'user', 'week', 'month', 'entry_type')
        
    def save(self, *args, **kwargs):
        if not self.pk:  # Only on first create
            created = self.created_at or timezone.now()
            self.week = created.isocalendar().week
            self.month = created.month

        super().save(*args, **kwargs)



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
    description = models.CharField(max_length=255) 
    points_earned = models.IntegerField(default=0)
    points_spent = models.IntegerField(default=0)
    balance_after = models.IntegerField(default=0) 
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
        ('monthly', 'Monthly'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    plan_type = models.CharField(max_length=10, choices=PLAN_CHOICES)
    amount = models.PositiveIntegerField()
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_cancelled = models.BooleanField(default=False)
    operation_id = models.CharField(max_length=10, blank=True, null=True)
    bearer_id    = models.CharField(max_length=50, blank=True, null=True)
    ren_flag     = models.CharField(max_length=1, blank=True, null=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Channel that recorded this subscription (BBC, Evina, mFilterIt,
    # Scienlab, Paystack, SMS) — used by analytics lifecycle/gateway splits.
    channel      = models.CharField(max_length=20, blank=True, default='')
    # Paystack payment reference — used for webhook/callback idempotency.
    payment_reference = models.CharField(max_length=100, blank=True, null=True, unique=True)

    def __str__(self):
        return f"{self.user.username} - {self.plan_type} ({'Active' if self.is_active else 'Inactive'})"

# -----------------------------
# 10.  Admin User
# -----------------------------

class AdminUser(models.Model):
    STATUS_CHOICES = (
        ("active", "Active"),
        ("inactive", "Inactive"),
    )

    full_name = models.CharField(max_length=200)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, blank=True)
    password = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")

    date_created = models.DateTimeField(default=timezone.now)

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

    def __str__(self):
        return self.full_name
    


class ContactMessage(models.Model):
    game = models.ForeignKey(
        "Game",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="messages"
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="contact_messages"
    )
    name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)
    source = models.CharField(max_length=50, default="contact_form")

    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name or self.email or 'Anonymous'} — {self.created_at:%Y-%m-%d %H:%M}"


# -----------------------------
# 11. Pending BBC Payment
# -----------------------------
class PendingBBCPayment(models.Model):
    phone = models.CharField(max_length=15)
    game = models.ForeignKey(Game, on_delete=models.CASCADE)
    wallet_points = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # A phone number should only have one pending record per game
        unique_together = ('phone', 'game')

    def __str__(self):
        return f"{self.phone} - {self.game.name} - {self.wallet_points} pts pending"
    

# -----------------------------
# 12. Unsubscription
# -----------------------------        
class UnsubscriptionEvent(models.Model):
    phone = models.CharField(max_length=20)
    game = models.ForeignKey(Game, on_delete=models.SET_NULL, null=True)
    game_slug = models.CharField(max_length=50, blank=True)
    operation_id = models.CharField(max_length=10, blank=True)
    source = models.CharField(max_length=20, default='BBC')
    unsubscribed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-unsubscribed_at']
        unique_together = ('phone', 'game', 'unsubscribed_at')

    def __str__(self):
        return f"{self.phone} → {self.game_slug} ({self.unsubscribed_at.date()})"






# -----------------------------
# 13. WebhookEvent (raw-event audit)
# -----------------------------
class WebhookEvent(models.Model):
    """
    Raw record of every webhook delivery, written BEFORE any validation,
    so dropped/unknown events can be reconciled against MTN's report.
    """
    CHANNELS = (
        ('BBC', 'BBC (MTN datasync)'),
        ('SMS', 'BBC MO SMS'),
        ('Evina', 'Evina'),
        ('mFilterIt', 'mFilterIt'),
        ('Scienlab', 'Scienlab'),
        ('Paystack', 'Paystack'),
    )

    channel = models.CharField(max_length=20, choices=CHANNELS)
    payload = models.JSONField()
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=50, blank=True, default='received')

    class Meta:
        ordering = ['-received_at']
        indexes = [
            models.Index(fields=['channel', 'outcome']),
        ]

    def __str__(self):
        return f"{self.channel} @ {self.received_at} -> {self.outcome}"
