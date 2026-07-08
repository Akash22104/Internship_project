from django.urls import path

from . import views

app_name = "chat"

urlpatterns = [
    path("", views.index, name="index"),
    path("ask/", views.ask_view, name="ask"),
    path("reset/", views.reset_view, name="reset"),
]
