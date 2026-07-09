from django.urls import path

from . import views

app_name = "chat"

urlpatterns = [
    path("", views.index, name="index"),
    path("ask/", views.ask_view, name="ask"),
    path("feedback/", views.feedback_view, name="feedback"),
    path("conversations/<int:pk>/", views.conversation_detail, name="conversation"),
    path("accounts/login/", views.auth_view, name="login"),
    path("accounts/logout/", views.logout_view, name="logout"),
]
