"""
URL configuration for BackEnd project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenRefreshView
from user.views import CustomTokenObtainPairView

from .health import health

urlpatterns = [
    path("", health, name="root-health"),
    path("health/", health, name="health"),
    path("health", health),
    path("admin/", admin.site.urls),
    path("api/auth/login/", CustomTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/user/", include("user.urls")),
    path("api/medicines/", include("medicines.urls")),
    path("api/purchases/", include("purchases.urls")),
    path("api/suppliers/", include("suppliers.urls")),
    path("api/invoices/", include("invoices.urls")),
    path("api/cashouts/", include("cashouts.urls")),
    path("api/billing/", include("tenants.urls")),
    path("api/sales-approvals/", include("sales_approvals.urls")),
    path("api/apex/", include("apex.urls")),
    path("api/tenants/", include("tenants.apex_urls")),
]
