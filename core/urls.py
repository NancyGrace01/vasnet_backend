# core/urls.py
from django.contrib import admin
from django.urls import path, include
from rest_framework import routers
from rest_framework_simplejwt.views import TokenVerifyView
from .views import *
from django.conf import settings
from django.conf.urls.static import static
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)
from . import views
# from .api_admin import AdminLoginView
from .api_admin_kpis import AdminKPIsView
from .api_admin_analytics import *



router = routers.DefaultRouter()
router.register(r'games', GameViewSet)
router.register(r'categories', CategoryViewSet)
router.register(r'questions', QuestionViewSet)
router.register(r'users', UserViewSet, basename='user')
router.register(r'transactions', TransactionViewSet)
router.register(r'leaderboard', LeaderboardViewSet, basename='leaderboard')
router.register(r'winners', WinnerViewSet)
router.register(r'reward-history', RewardHistoryViewSet, basename='reward-history')
router.register(r'subscriptions', SubscriptionViewSet, basename='subscription')
router.register(r"admin-users", AdminUserViewSet)
router.register(r"messages", ContactMessageViewSet, basename="messages")



urlpatterns = [
    path('django-admin/', admin.site.urls),
    path('', include(router.urls)),
    path('signup/', views.signup, name='signup'),
    path('login/', views.login, name='login'),
    path("admin-kpis/", AdminKPIsView.as_view(), name="admin-kpis"),
    path("admin-login/", AdminLoginView.as_view(), name="admin-login"),
    path('admin-analytics/', AnalyticsKPIsView.as_view()),
    path('admin-publisher-performance/', PublisherPerformanceView.as_view()),
    path('admin-retention/', RetentionCohortView.as_view()),
    path('admin-lifecycle/', SubscriptionLifecycleView.as_view()),
    path('admin-unsubscriptions/', UnsubscriptionListView.as_view()),
    path('api/token/verify/', TokenVerifyView.as_view(), name='token_verify'),
    path("paystack/webhook/", paystack_webhook),
        
    path("bbc/datasync/", views.bbc_datasync_webhook, name="bbc_datasync"),
    path("bbc/mosms/", views.bbc_mo_sms_webhook, name="bbc_mosms"),
    
    path('evina/datasync/', views.evina_datasync_webhook, name='evina_datasync'),
    path('evina/success/<str:game_slug>/', views.evina_success_redirect, name='evina_success'),
    path('evina/goto/<str:game_slug>/<str:plan>/', views.evina_goto, name='evina_goto'),
    path('api/v1/mtn-login/', views.mtn_direct_login, name='mtn_direct_login'),
    path('mtn/entry/<str:game_slug>/', views.mtn_service_entry, name='mtn_service_entry'),
    
    path('api/v1/mathsolve-entry/', views.mathsolve_entry, name='mathsolve_entry'),
    
    path('scienlab/datasync/', views.scienlab_datasync_webhook, name='scienlab_datasync'),
    path('scienlab/success/<str:game_slug>/', views.scienlab_success_redirect, name='scienlab_success'),
    path('scienlab/goto/<str:game_slug>/', views.scienlab_goto, name='scienlab_goto'),
    
    path('mfilterit/datasync/<str:game_slug>/', views.mfilterit_datasync, name='mfilterit_datasync'),
    path('mfilterit/success/<str:game_slug>/',  views.mfilterit_success,  name='mfilterit_success'),
    path('mfilterit/failure/<str:game_slug>/',  views.mfilterit_failure,  name='mfilterit_failure'),
    path('mfilterit/goto/<str:game_slug>/<str:plan>/', views.mfilterit_goto, name='mfilterit_goto'),
    
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
