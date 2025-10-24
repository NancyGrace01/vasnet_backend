from django.urls import path, include
from rest_framework import routers
from .views import GameViewSet, CategoryViewSet, QuestionViewSet, UserViewSet, TransactionViewSet, LeaderboardViewSet, WinnerViewSet
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)
from .views import RegisterView


router = routers.DefaultRouter()
router.register(r'games', GameViewSet)
router.register(r'categories', CategoryViewSet)
router.register(r'questions', QuestionViewSet)
router.register(r'users', UserViewSet)
router.register(r'transactions', TransactionViewSet)
router.register(r'leaderboard', LeaderboardViewSet)
router.register(r'winners', WinnerViewSet)

urlpatterns = [
    path('', include(router.urls)),
    path('auth/register/', RegisterView.as_view(), name='register'),
    path('auth/login/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
]


