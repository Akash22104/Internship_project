import json
import re
from pathlib import Path

from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from config import DATA_DIR, GROQ_API_KEY, VECTOR_DOMAINS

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


def login_view(request):
    if request.user.is_authenticated:
        return redirect("chat:index")

    form = AuthenticationForm(request, data=request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        auth_login(request, form.get_user())
        return redirect("chat:index")

    return render(request, "chat/login.html", {"form": form})


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("chat:index")

    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        auth_login(request, form.save())
        return redirect("chat:index")

    return render(request, "chat/signup.html", {"form": form})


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
def conversation_delete(request, pk):
    conversation = get_object_or_404(Conversation, pk=pk, user=request.user)
    conversation.delete()
    return JsonResponse({"ok": True})


@login_required
@require_POST
def conversation_rename(request, pk):
    conversation = get_object_or_404(Conversation, pk=pk, user=request.user)
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    title = (payload.get("title") or "").strip()[:120]
    if not title:
        return JsonResponse({"error": "Title must not be empty."}, status=400)

    conversation.title = title
    conversation.save(update_fields=["title"])
    return JsonResponse({"ok": True, "title": conversation.title})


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


@login_required
@require_POST
def upload_doc(request):
    """Staff-only: index an uploaded document into a domain's vector store, live."""
    if not request.user.is_staff:
        return JsonResponse({"error": "Only staff accounts can upload documents."}, status=403)

    from ingestion.upload import SUPPORTED_EXTENSIONS, index_file  # lazy: pulls in chroma/embeddings

    domain = request.POST.get("domain", "")
    if domain not in VECTOR_DOMAINS:
        return JsonResponse({"error": f"domain must be one of: {', '.join(VECTOR_DOMAINS)}"}, status=400)

    upload = request.FILES.get("file")
    if not upload:
        return JsonResponse({"error": "No file provided."}, status=400)

    suffix = Path(upload.name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        return JsonResponse(
            {"error": f"Unsupported file type '{suffix}'. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"},
            status=400,
        )

    safe_name = re.sub(r"[^\w.\- ]", "_", Path(upload.name).name)
    dest_dir = DATA_DIR / domain / "uploads"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / safe_name
    with open(dest, "wb") as f:
        for chunk in upload.chunks():
            f.write(chunk)

    try:
        chunks_added = index_file(domain, dest)
    except ValueError as exc:
        dest.unlink(missing_ok=True)
        return JsonResponse({"error": str(exc)}, status=400)

    # Rebuild that agent's BM25 index so the new document is keyword-searchable immediately.
    from agents.orchestrator import AGENT_REGISTRY

    refresh = getattr(AGENT_REGISTRY[domain][0], "refresh", None)
    if refresh:
        refresh()

    return JsonResponse({"ok": True, "source": safe_name, "chunks_added": chunks_added})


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
