from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('core.urls')),
]

handler404 = "core.errors.custom_404"
handler500 = "core.errors.custom_500"
