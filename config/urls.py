from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from accounts.views import SignUpView

from .views import home

urlpatterns = [
    path("", home, name="home"),
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(template_name="registration/login.html",
                                                    redirect_authenticated_user=True), name="login"),
    path("signup/", SignUpView.as_view(), name="signup"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/", include("accounts.urls")),
    path("infrastructure/", include("infrastructure.urls")),
    path("consumption/", include("consumption.urls")),
    path("quality-leaks/", include("quality_leaks.urls")),
    path("sustainability/", include("sustainability.urls")),
]
