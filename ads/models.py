from django.db import models
from django.utils import timezone


class AdsClick(models.Model):
    """
    Records every click that comes through our postback entry URLs.
    One record per click — updated when conversion happens.
    """
    TELCO_CHOICES = [
        ('MTN', 'MTN'),
        ('GLO', 'GLO'),
        ('ST_GLO', 'ST_GLO'),
        ('YELLOW_DOT', 'YELLOW_DOT'),
        ('M_FILTER', 'M_FILTER'),
        ('UNKNOWN', 'UNKNOWN'),
    ]

    # Click tracking
    click_id        = models.CharField(max_length=255, unique=True, db_index=True)
    source          = models.CharField(max_length=100, db_index=True)  # e.g. TRCKSPB, GAMEOFADS
    game            = models.CharField(max_length=50)                   # e.g. goalfest, skillup
    plan            = models.CharField(max_length=20)                   # daily, weekly, monthly
    phone_number    = models.CharField(max_length=20, blank=True, null=True)
    telco_network   = models.CharField(max_length=20, choices=TELCO_CHOICES, default='MTN')

    # Conversion tracking
    converted       = models.BooleanField(default=False)
    converted_at    = models.DateTimeField(null=True, blank=True)
    amount_played   = models.DecimalField(max_digits=10, decimal_places=2, default=0.0)
    amount_paid     = models.DecimalField(max_digits=10, decimal_places=2, default=0.0)
    game_type       = models.CharField(max_length=100, blank=True, null=True)  # e.g. GOALFEST DAILY AUTO
    number_of_renewals = models.IntegerField(default=0)

    # Postback tracking
    postback_sent       = models.BooleanField(default=False)
    postback_response   = models.CharField(max_length=50, blank=True, null=True)  # OK, pass, failed

    # Traffic control (80/20)
    controlled      = models.BooleanField(default=False)  # True = postback suppressed
    is_new_user = models.BooleanField(default=True)

    # Unsubscription tracking
    unsubscribed        = models.BooleanField(default=False)
    date_unsubscribed   = models.DateTimeField(null=True, blank=True)
    
    evina_trx_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)

    # Timestamps
    date_created    = models.DateTimeField(auto_now_add=True)
    last_updated = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-date_created']
        verbose_name = 'Ads Click'
        verbose_name_plural = 'Ads Traffic'

    def __str__(self):
        return f"{self.click_id} | {self.source} | {self.game} | Converted: {self.converted}"


class PostbackSourceCounter(models.Model):
    """
    Tracks the rolling counter per source for 80/20 traffic control.
    Every source gets its own counter — resets after every 10 conversions.
    """
    source          = models.CharField(max_length=100, unique=True)
    counter         = models.IntegerField(default=0)  # increments per conversion
    last_updated    = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Postback Source Counter'
        verbose_name_plural = 'Postback Source Counters'

    def __str__(self):
        return f"{self.source} — counter: {self.counter}"
    