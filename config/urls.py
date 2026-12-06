from django.contrib.auth import views as auth_views
from django.urls import include, path

from inventory.admin import site
from inventory.views import dashboard

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", site.urls),
    path("account/", dashboard, name="dashboard"),
    path("account/", include("inventory.urls")),
    path("", include("inventory.public_urls")),
]
