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
    path('', include(router.urls)),
    path('signup/', views.signup, name='signup'),
    path('login/', views.login, name='login'),
    path("admin-kpis/", AdminKPIsView.as_view(), name="admin-kpis"),
    path("admin-login/", AdminLoginView.as_view(), name="admin-login"),
    path('api/token/verify/', TokenVerifyView.as_view(), name='token_verify'),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
