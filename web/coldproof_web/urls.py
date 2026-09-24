from django.urls import include, path

urlpatterns = [
    path("account/", include("accounts.urls")),
    path("", include("portal.urls")),
]

handler403 = "portal.errors.forbidden"
handler404 = "portal.errors.not_found"
handler500 = "portal.errors.server_error"
