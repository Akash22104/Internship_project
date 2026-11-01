from django.urls import path

from . import views

app_name = "chat"

urlpatterns = [
    path("", views.index, name="index"),
    path("ask/", views.ask_view, name="ask"),
    path("feedback/", views.feedback_view, name="feedback"),
    path("tickets/confirm/", views.ticket_confirm, name="ticket_confirm"),
    path("tickets/", views.ticket_list, name="ticket_list"),
    path("tickets/<int:pk>/", views.ticket_update, name="ticket_update"),
    path("tickets/<int:pk>/actions/", views.ticket_action_propose, name="ticket_action_propose"),
    path("ticket-actions/<int:pk>/decision/", views.ticket_action_decide, name="ticket_action_decide"),
    path("upload/", views.upload_doc, name="upload"),
    path("add-text/", views.add_text_doc, name="add_text"),
    path("knowledge-jobs/<int:pk>/", views.knowledge_job_status, name="knowledge_job_status"),
    path("analytics/", views.analytics_view, name="analytics"),
    path("kb/<str:domain>/", views.kb_list, name="kb_list"),
    path("kb-delete/", views.kb_delete, name="kb_delete"),
    path("conversations/<int:pk>/", views.conversation_detail, name="conversation"),
    path("conversations/<int:pk>/rename/", views.conversation_rename, name="conversation_rename"),
    path("conversations/<int:pk>/delete/", views.conversation_delete, name="conversation_delete"),
    path("accounts/login/", views.login_view, name="login"),
    path("accounts/face-login/", views.face_login_view, name="face_login"),
    path("accounts/face-enroll/", views.face_enroll_view, name="face_enroll"),
    path("accounts/face-setup/", views.face_setup_view, name="face_setup"),
    path("accounts/face-profile/delete/", views.face_profile_delete, name="face_profile_delete"),
    path("accounts/signup/", views.signup_view, name="signup"),
    path("accounts/logout/", views.logout_view, name="logout"),
]
