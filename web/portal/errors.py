from django.contrib.auth.decorators import login_not_required
from django.shortcuts import render


@login_not_required
def forbidden(request, exception=None):
    return render(request, "portal/error.html", {"code": 403, "title": "Not permitted",
                  "text": "Your role does not include this page."}, status=403)


@login_not_required
def not_found(request, exception=None):
    return render(request, "portal/error.html", {"code": 404, "title": "Not found",
                  "text": "There is nothing at this address."}, status=404)


@login_not_required
def server_error(request):
    return render(request, "portal/error.html", {"code": 500, "title": "Something went wrong",
                  "text": "The error has been logged. Try again, and tell your administrator "
                          "if it keeps happening."}, status=500)
