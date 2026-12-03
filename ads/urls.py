from django.urls import path
from . import views

urlpatterns = [
    path('postback/click/<str:game_slug>/<str:plan>/', views.postback_click, name='postback_click'),
]