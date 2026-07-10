from django.urls import path

from . import views

app_name = "chat"

urlpatterns = [
    path("", views.index, name="index"),
    path("ask/", views.ask_view, name="ask"),
    path("feedback/", views.feedback_view, name="feedback"),
    path("upload/", views.upload_doc, name="upload"),
    path("conversations/<int:pk>/", views.conversation_detail, name="conversation"),
    path("conversations/<int:pk>/rename/", views.conversation_rename, name="conversation_rename"),
    path("conversations/<int:pk>/delete/", views.conversation_delete, name="conversation_delete"),
    path("accounts/login/", views.login_view, name="login"),
    path("accounts/signup/", views.signup_view, name="signup"),
    path("accounts/logout/", views.logout_view, name="logout"),
]
