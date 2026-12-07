# vasnet_backend/urls
from django.contrib import admin
from django.urls import path, include
from rest_framework_simplejwt.views import TokenVerifyView
from core.api_admin_kpis import AdminKPIsView


urlpatterns = [
    # path('admin/', admin.site.urls),  # replaced by django-admin/ below (via core/urls.py)
    path('django-admin/', admin.site.urls),
    path('api/', include('core.urls')),
    path("api/admin-kpis/", AdminKPIsView.as_view(), name="admin-kpis"),
    path("api/token/verify/", TokenVerifyView.as_view(), name="token_verify"),
    path('api/', include('ads.urls')),
]

handler404 = "core.errors.custom_404"
handler500 = "core.errors.custom_500"
