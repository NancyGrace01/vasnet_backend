from django.urls import path, include
from rest_framework import routers
from .views import *
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)
from . import views
from .api_admin import AdminLoginView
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



urlpatterns = [
    path('', include(router.urls)),
    path('signup/', views.signup, name='signup'),
    path('login/', views.login, name='login'),
    path("admin-login/", AdminLoginView.as_view(), name="admin-login"),
    path("admin-kpis/", AdminKPIsView.as_view(), name="admin-kpis"),
]