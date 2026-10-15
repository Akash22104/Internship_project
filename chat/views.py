import base64
import binascii
import json
import re
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from config import DATA_DIR, GROQ_API_KEY, MAX_EXTRACTED_TEXT_CHARS, VECTOR_DOMAINS

from .models import Conversation, FaceProfile, Message, Ticket

User = get_user_model()

HISTORY_TURNS = 6  # how many prior Q/A turns feed the follow-up condenser


def _staff_only(request):
    """Return a JSON permission error for privileged operational endpoints."""
    if request.user.is_staff:
        return None
    return JsonResponse({"error": "Staff access is required for this action."}, status=403)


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


def _face_capture(data_url):
    match = re.fullmatch(r"data:image/(jpeg|png);base64,([A-Za-z0-9+/=]+)", data_url or "")
    if not match:
        raise ValueError("Capture a JPEG or PNG image from the camera.")

    try:
        image_data = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("The camera image could not be read.") from exc
    if len(image_data) > 5 * 1024 * 1024:
        raise ValueError("The camera image must be smaller than 5 MB.")
    extension = "jpg" if match.group(1) == "jpeg" else "png"
    return ContentFile(image_data, name=f"face.{extension}")


def _face_is_valid(image_path):
    from deepface import DeepFace

    DeepFace.extract_faces(
        img_path=image_path,
        detector_backend="opencv",
        enforce_detection=True,
        align=True,
    )


@require_POST
def face_login_view(request):
    username = (request.POST.get("username") or "").strip()
    try:
        capture = _face_capture(request.POST.get("face_image"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    user = User.objects.filter(username=username).first()
    if not user or not hasattr(user, "face_profile"):
        return JsonResponse({"error": "No face profile exists for that username."}, status=401)

    with tempfile.NamedTemporaryFile(suffix=".jpg") as probe:
        probe.write(capture.read())
        probe.flush()
        try:
            from deepface import DeepFace

            result = DeepFace.verify(
                img1_path=user.face_profile.reference_image.path,
                img2_path=probe.name,
                model_name="Facenet512",
                detector_backend="opencv",
                enforce_detection=True,
                align=True,
            )
        except Exception:
            return JsonResponse({"error": "No matching face was detected. Try again in good lighting."}, status=401)

    if not result.get("verified"):
        return JsonResponse({"error": "That face does not match this account."}, status=401)
    auth_login(request, user)
    return JsonResponse({"ok": True, "redirect": "/"})


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("chat:index")

    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            capture = _face_capture(request.POST.get("face_image"))
            image_data = capture.read()
            with tempfile.NamedTemporaryFile(suffix=Path(capture.name).suffix) as enrollment:
                enrollment.write(image_data)
                enrollment.flush()
                _face_is_valid(enrollment.name)
        except Exception as exc:
            form.add_error(None, f"Face enrollment failed: {exc}")
        else:
            user = form.save()
            FaceProfile.objects.create(
                user=user,
                reference_image=ContentFile(image_data, name=capture.name),
            )
            auth_login(request, user)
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
                    "confidence": {"score": m.evidence_score, "label": m.evidence_label},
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
    """Index a staff-approved document into a domain's vector store."""
    if denied := _staff_only(request):
        return denied

    from ingestion.upload import SUPPORTED_EXTENSIONS, index_file, validate_upload  # lazy: pulls in chroma/embeddings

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

    try:
        validate_upload(upload, suffix)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    safe_name = re.sub(r"[^\w.\- ]", "_", Path(upload.name).name)
    if safe_name in {"", ".", ".."}:
        return JsonResponse({"error": "The file name is invalid."}, status=400)
    dest_dir = DATA_DIR / domain / "uploads"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / safe_name

    temporary_path = None
    try:
        # Keep the previous file in place until parsing and indexing succeeded.
        with tempfile.NamedTemporaryFile(dir=dest_dir, prefix=".upload-", suffix=suffix, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            for chunk in upload.chunks():
                temporary.write(chunk)
        chunks_added = index_file(domain, temporary_path, source_name=safe_name)
        temporary_path.replace(dest)
    except ValueError as exc:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)
        return JsonResponse({"error": "The document could not be indexed. Please try again."}, status=500)

    # Rebuild that agent's BM25 index so the new document is keyword-searchable immediately.
    from agents import semantic_cache
    from agents.orchestrator import AGENT_REGISTRY

    refresh = getattr(AGENT_REGISTRY[domain][0], "refresh", None)
    if refresh:
        refresh()
    semantic_cache.clear()  # cached answers may now be stale

    return JsonResponse({"ok": True, "source": safe_name, "chunks_added": chunks_added})


@login_required
@require_POST
def add_text_doc(request):
    """Create and immediately index a staff-authored Markdown policy or data source."""
    if denied := _staff_only(request):
        return denied

    from ingestion.upload import index_file

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    domain = (payload.get("domain") or "").strip()
    title = (payload.get("title") or "").strip()
    content = (payload.get("content") or "").strip()
    if domain not in VECTOR_DOMAINS:
        return JsonResponse({"error": f"domain must be one of: {', '.join(VECTOR_DOMAINS)}"}, status=400)
    if not title:
        return JsonResponse({"error": "Title must not be empty."}, status=400)
    if not content:
        return JsonResponse({"error": "Policy or data content must not be empty."}, status=400)
    if "\x00" in content:
        return JsonResponse({"error": "Text content must not contain binary data."}, status=400)

    safe_title = re.sub(r"[^\w\- ]", "_", title).strip(" ._")
    if not safe_title:
        return JsonResponse({"error": "The title is invalid."}, status=400)
    safe_name = f"manual-{safe_title[:100]}.md"
    text = f"# {title}\n\n{content}\n"
    if len(text) > MAX_EXTRACTED_TEXT_CHARS:
        return JsonResponse({"error": "The policy or data content is too large to index safely."}, status=400)

    dest_dir = DATA_DIR / domain / "uploads"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / safe_name
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=dest_dir, prefix=".manual-", suffix=".md", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(text)
        chunks_added = index_file(domain, temporary_path, source_name=safe_name)
        temporary_path.replace(dest)
    except ValueError as exc:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)
        return JsonResponse({"error": "The policy or data could not be indexed. Please try again."}, status=500)

    from agents import semantic_cache
    from agents.orchestrator import AGENT_REGISTRY

    refresh = getattr(AGENT_REGISTRY[domain][0], "refresh", None)
    if refresh:
        refresh()
    semantic_cache.clear()
    return JsonResponse({"ok": True, "source": safe_name, "chunks_added": chunks_added})


@login_required
@require_GET
def analytics_view(request):
    """Simple usage + feedback dashboard."""
    if denied := _staff_only(request):
        return denied

    from datetime import timedelta

    from django.utils import timezone

    assistant_msgs = list(Message.objects.filter(role="assistant"))

    per_domain: dict[str, dict] = {}
    for m in assistant_msgs:
        for domain in (m.route or ["unrouted"]):
            stats = per_domain.setdefault(domain, {"total": 0, "up": 0, "down": 0})
            stats["total"] += 1
            if m.feedback == 1:
                stats["up"] += 1
            elif m.feedback == -1:
                stats["down"] += 1
    max_total = max((s["total"] for s in per_domain.values()), default=1)
    domain_rows = [
        {
            "domain": d,
            "total": s["total"],
            "up": s["up"],
            "down": s["down"],
            "bar_pct": round(100 * s["total"] / max_total),
            "down_pct": round(100 * s["down"] / s["total"]) if s["total"] else 0,
        }
        for d, s in sorted(per_domain.items(), key=lambda kv: -kv[1]["total"])
    ]

    today = timezone.now().date()
    day_counts = {today - timedelta(days=i): 0 for i in range(13, -1, -1)}
    for m in assistant_msgs:
        day = m.created_at.date()
        if day in day_counts:
            day_counts[day] += 1
    max_day = max(day_counts.values(), default=1) or 1
    days = [
        {"label": day.strftime("%d %b"), "count": n, "bar_pct": round(100 * n / max_day)}
        for day, n in day_counts.items()
    ]

    thumbs_down = Message.objects.filter(role="assistant", feedback=-1).order_by("-created_at")[:10]

    return render(
        request,
        "chat/analytics.html",
        {
            "total_answers": len(assistant_msgs),
            "total_conversations": Conversation.objects.count(),
            "total_up": sum(1 for m in assistant_msgs if m.feedback == 1),
            "total_down": sum(1 for m in assistant_msgs if m.feedback == -1),
            "open_tickets": Ticket.objects.filter(status="open").count(),
            "domain_rows": domain_rows,
            "days": days,
            "thumbs_down": thumbs_down,
        },
    )


@login_required
@require_GET
def kb_list(request, domain):
    """Documents currently in a domain's knowledge base; uploaded ones are deletable."""
    if denied := _staff_only(request):
        return denied

    if domain not in VECTOR_DOMAINS:
        return JsonResponse({"error": "bad domain"}, status=400)

    from ingestion.chunking import load_parents

    uploaded = set()
    uploads_dir = DATA_DIR / domain / "uploads"
    if uploads_dir.exists():
        uploaded = {p.name for p in uploads_dir.iterdir() if p.is_file()}

    sources = sorted({v["source"] for v in load_parents(domain).values()})
    return JsonResponse(
        {"documents": [{"source": s, "uploaded": s in uploaded} for s in sources]}
    )


@login_required
@require_POST
def kb_delete(request):
    """Remove an uploaded document from a domain: chunks, parents, and the file."""
    if denied := _staff_only(request):
        return denied

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    domain = payload.get("domain", "")
    source = Path(payload.get("source", "")).name  # strip any path components
    if domain not in VECTOR_DOMAINS or not source:
        return JsonResponse({"error": "bad domain or source"}, status=400)

    file_path = DATA_DIR / domain / "uploads" / source
    if not file_path.exists():
        return JsonResponse({"error": "Only uploaded documents can be deleted."}, status=400)

    from langchain_chroma import Chroma

    from config import CHROMA_DIR, get_embeddings
    from ingestion.chunking import load_parents, save_parents

    vectordb = Chroma(
        collection_name=domain,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR / domain),
    )
    ids = vectordb.get(where={"source": source}).get("ids") or []
    if ids:
        vectordb.delete(ids=ids)

    parents = {k: v for k, v in load_parents(domain).items() if v["source"] != source}
    save_parents(domain, parents)
    file_path.unlink(missing_ok=True)

    from agents import semantic_cache
    from agents.orchestrator import AGENT_REGISTRY

    refresh = getattr(AGENT_REGISTRY[domain][0], "refresh", None)
    if refresh:
        refresh()
    semantic_cache.clear()  # cached answers may cite the deleted doc

    return JsonResponse({"ok": True, "chunks_removed": len(ids)})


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
        confidence = {"score": 0.0, "label": "unverified"}
        try:
            for event in ask_stream(question, history=history, cache_scope=f"user:{user.pk}"):
                if event["type"] == "routing":
                    route = event["route"]
                elif event["type"] == "chunks":
                    chunks = event["chunks"]
                elif event["type"] == "done":
                    final_answer = event["final_answer"]
                    confidence = event.get("confidence", confidence)
                elif event["type"] == "ticket_request":
                    # The orchestrator flagged an explicit ticket request — create it here,
                    # where the logged-in user is known, and answer with the ticket number.
                    ticket = Ticket.objects.create(user=user, summary=event["summary"])
                    final_answer = (
                        f"I've raised IT support ticket **{ticket.number}** for you:\n\n"
                        f"- {event['summary']}\n\n"
                        f"The IT helpdesk team will follow up. Quote {ticket.number} in any follow-up."
                    )
                    yield json.dumps({"type": "delta", "text": final_answer}) + "\n"
                    yield json.dumps({"type": "chunks", "chunks": []}) + "\n"
                    yield json.dumps({"type": "done", "final_answer": final_answer}) + "\n"
                    continue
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
            evidence_score=confidence.get("score"),
            evidence_label=confidence.get("label", "unverified"),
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
