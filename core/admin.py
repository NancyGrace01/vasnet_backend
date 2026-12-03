from django.contrib import admin, messages
from django.core.management import call_command
from .models import *

@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ('name', 'domain')
    search_fields = ('name',)

@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ('username', 'phone', 'wallet_points', 'total_points', 'current_game')
    search_fields = ('username', 'phone')

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'game')
    list_filter = ('game',)

@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ('text', 'category', 'difficulty', 'points')
    list_filter = ('category', 'difficulty')
    search_fields = ('text',)

@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ['user', 'score', 'difficulty', 'game', 'created_at']
    list_filter = ['difficulty', 'game']
    search_fields = ['user__username', 'game']
    


@admin.register(Leaderboard)
class LeaderboardAdmin(admin.ModelAdmin):
    list_display = ('user', 'game', 'points', 'week', 'month')
    actions = ['reset_leaderboards']

    def reset_leaderboards(self, request, queryset):
        call_command('reset_leaderboards')
        messages.success(request, "Leaderboards reset successfully!")
    reset_leaderboards.short_description = "Reset all leaderboards"
    
    

@admin.register(Winner)
class WinnerAdmin(admin.ModelAdmin):
    list_display = ('user', 'game', 'points', 'reward_type', 'reward_status', 'created_at')
    list_filter = ('reward_type', 'reward_status')
    actions = ['mark_as_paid', 'run_leaderboard_reset']

    def mark_as_paid(self, request, queryset):
        queryset.update(reward_status='Paid')
        messages.success(request, "Selected winners marked as Paid.")
    mark_as_paid.short_description = "Mark selected winners as Paid"

    def run_leaderboard_reset(self, request, queryset):
        call_command('reset_leaderboards')
        messages.success(request, "Leaderboard reset and winners archived.")
    run_leaderboard_reset.short_description = "Reset Leaderboard & Archive Winners"
    
    
@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "email", "created_at", "is_read", "source")
    list_filter = ("is_read", "created_at", "source")
    search_fields = ("name", "email", "message")
    readonly_fields = ("created_at", "ip_address", "user_agent")


@admin.register(PendingBBCPayment)
class PendingBBCPaymentAdmin(admin.ModelAdmin):
    list_display = ('phone', 'game', 'wallet_points', 'created_at')
    search_fields = ('phone',)
    list_filter = ('game',)


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'channel', 'outcome', 'received_at', 'processed_at')
    list_filter = ('channel', 'outcome')
    readonly_fields = ('received_at',)


