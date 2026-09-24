from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("sign-in/", views.login_view, name="login"),
    path("sign-out/", views.logout_view, name="logout"),
    path("second-factor/", views.mfa_verify, name="mfa_verify"),
    path("second-factor/set-up/", views.mfa_enrol, name="mfa_enrol"),
    path("password/", views.password_change, name="password_change"),
    path("privacy/", views.privacy_notice, name="privacy_notice"),
    path("privacy/confirm/", views.privacy_confirm, name="privacy_confirm"),
    path("my-information/", views.my_information, name="my_information"),
]
