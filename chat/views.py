import json

from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from config import GROQ_API_KEY

from .models import Conversation, Message

HISTORY_TURNS = 6  # how many prior Q/A turns feed the follow-up condenser


@login_required
@require_GET
def index(request):
    conversations = request.user.conversations.all()[:50]
    return render(
        request,
        "chat/index.html",
        {"groq_key_missing": not GROQ_API_KEY, "conversations": conversations},
    )


def auth_view(request):
    """One page for both login and signup (the `mode` field picks which form was submitted)."""
    if request.user.is_authenticated:
        return redirect("chat:index")

    mode = request.POST.get("mode", "login")
    login_form = AuthenticationForm(request)
    signup_form = UserCreationForm()

    if request.method == "POST":
        if mode == "signup":
            signup_form = UserCreationForm(request.POST)
            if signup_form.is_valid():
                auth_login(request, signup_form.save())
                return redirect("chat:index")
        else:
            login_form = AuthenticationForm(request, data=request.POST)
            if login_form.is_valid():
                auth_login(request, login_form.get_user())
                return redirect("chat:index")

    return render(
        request,
        "chat/login.html",
        {"login_form": login_form, "signup_form": signup_form, "mode": mode},
    )


@require_POST
def logout_view(request):
    auth_logout(request)
    return redirect("chat:login")


@login_required
@require_GET
def conversation_detail(request, pk):
    conversation = get_object_or_404(Conversation, pk=pk, user=request.user)
    return JsonResponse(
        {
            "id": conversation.id,
            "title": conversation.title,
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "route": m.route,
                    "chunks": m.retrieved_chunks,
                    "feedback": m.feedback,
                }
                for m in conversation.messages.all()
            ],
        }
    )


@login_required
@require_POST
def feedback_view(request):
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    value = payload.get("value")
    if value not in (1, -1, None):
        return JsonResponse({"error": "value must be 1, -1, or null."}, status=400)

    message = get_object_or_404(
        Message, pk=payload.get("message_id"), conversation__user=request.user, role="assistant"
    )
    message.feedback = value
    message.save(update_fields=["feedback"])
    return JsonResponse({"ok": True, "feedback": message.feedback})


def _build_history(conversation) -> list[dict]:
    """Reconstruct [{question, answer}, ...] turns from a conversation's stored messages."""
    turns, pending_question = [], None
    for m in conversation.messages.all():
        if m.role == "user":
            pending_question = m.content
        elif m.role == "assistant" and pending_question is not None:
            turns.append({"question": pending_question, "answer": m.content})
            pending_question = None
    return turns[-HISTORY_TURNS:]


@login_required
@require_POST
def ask_view(request):
    if not GROQ_API_KEY:
        return JsonResponse({"error": "GROQ_API_KEY is not set on the server."}, status=503)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    question = (payload.get("question") or "").strip()
    if not question:
        return JsonResponse({"error": "Question must not be empty."}, status=400)

    conversation = None
    if payload.get("conversation_id"):
        conversation = get_object_or_404(Conversation, pk=payload["conversation_id"], user=request.user)

    from agents.orchestrator import ask_stream  # imported lazily so a missing key never crashes the app on load

    user = request.user

    def event_stream():
        nonlocal conversation
        if conversation is None:
            conversation = Conversation.objects.create(user=user, title=question[:120])
        history = _build_history(conversation)
        Message.objects.create(conversation=conversation, role="user", content=question)

        final_answer, route, chunks = "", [], []
        try:
            for event in ask_stream(question, history=history):
                if event["type"] == "routing":
                    route = event["route"]
                elif event["type"] == "chunks":
                    chunks = event["chunks"]
                elif event["type"] == "done":
                    final_answer = event["final_answer"]
                yield json.dumps(event) + "\n"
        except Exception as exc:  # surface the error to the client instead of a dropped connection
            yield json.dumps({"type": "error", "error": str(exc)}) + "\n"
            return

        assistant_msg = Message.objects.create(
            conversation=conversation,
            role="assistant",
            content=final_answer,
            route=route,
            retrieved_chunks=chunks,
        )
        conversation.save(update_fields=["updated_at"])  # bump ordering
        yield json.dumps(
            {
                "type": "saved",
                "conversation_id": conversation.id,
                "message_id": assistant_msg.id,
                "title": conversation.title,
            }
        ) + "\n"

    response = StreamingHttpResponse(event_stream(), content_type="application/x-ndjson")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"  # disable proxy buffering (nginx & friends)
    return response
# end of views.py
