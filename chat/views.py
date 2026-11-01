import base64
import binascii
import hashlib
import json
import logging
import re
import time
from pathlib import Path

from django.contrib.auth import authenticate, get_user_model
from django.core.files.base import ContentFile
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db import transaction
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from config import (
    ASK_RATE_LIMIT,
    ASK_RATE_WINDOW_SECONDS,
    AUTH_RATE_LIMIT,
    AUTH_RATE_WINDOW_SECONDS,
    DATA_DIR,
    GROQ_API_KEY,
    MAX_EXTRACTED_TEXT_CHARS,
    MAX_QUESTION_CHARS,
    SIGNUP_RATE_LIMIT,
    SIGNUP_RATE_WINDOW_SECONDS,
    VECTOR_DOMAINS,
)

from .models import (
    AuditEvent,
    Conversation,
    FaceProfile,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    Message,
    SupportAction,
    Ticket,
    TicketComment,
)
from .rate_limit import is_limited

User = get_user_model()
logger = logging.getLogger(__name__)

HISTORY_TURNS = 6  # how many prior Q/A turns feed the follow-up condenser


def _permission_required(request, permission: str):
    """Return a JSON permission error for privileged operational endpoints."""
    if request.user.has_perm(permission):
        return None
    return JsonResponse({"error": "You do not have permission for this action."}, status=403)


def _rate_limit_response(request, scope: str, limit: int, window_seconds: int, user_id: int | None = None):
    blocked, retry_after = is_limited(request, scope, limit, window_seconds, user_id=user_id)
    if not blocked:
        return None
    response = JsonResponse({"error": "Too many requests. Please try again shortly."}, status=429)
    response["Retry-After"] = str(retry_after)
    return response


def _audit(actor, event_type: str, **metadata) -> None:
    """Record operational metadata without storing prompts, answers, or biometric material."""
    try:
        AuditEvent.objects.create(actor=actor if getattr(actor, "is_authenticated", False) else None, event_type=event_type, metadata=metadata)
    except Exception:
        # Observability must never prevent a primary user action from completing.
        pass


def _record_knowledge_document(user, domain: str, source: str, source_type: str, content: bytes) -> KnowledgeDocument:
    """Create a revision record for a successful staff-supplied source."""
    digest = hashlib.sha256(content).hexdigest()
    document, created = KnowledgeDocument.objects.get_or_create(
        domain=domain,
        source=source,
        defaults={"uploaded_by": user, "content_sha256": digest, "source_type": source_type},
    )
    if not created:
        document.uploaded_by = user
        document.content_sha256 = digest
        document.source_type = source_type
        document.version += 1
        document.save(update_fields=["uploaded_by", "content_sha256", "source_type", "version", "reviewed_at"])
    return document


@login_required
@require_GET
def index(request):
    conversations = request.user.conversations.all()[:50]
    return render(
        request,
        "chat/index.html",
        {
            "groq_key_missing": not GROQ_API_KEY,
            "max_question_chars": MAX_QUESTION_CHARS,
            "conversations": conversations,
            "can_manage_kb": request.user.has_perm("chat.manage_knowledge_base"),
            "can_view_analytics": request.user.has_perm("chat.view_organization_analytics"),
            "has_face_profile": FaceProfile.objects.filter(user=request.user).exists(),
        },
    )


def login_view(request):
    if request.user.is_authenticated:
        return redirect("chat:index")

    if request.method == "POST" and _rate_limit_response(request, "password-login", AUTH_RATE_LIMIT, AUTH_RATE_WINDOW_SECONDS):
        form = AuthenticationForm(request, data=request.POST)
        form.add_error(None, "Too many sign-in attempts. Please try again later.")
        return render(request, "chat/login.html", {"form": form}, status=429)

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
    # Base64 inflates by 4/3, so 1.5 MB of image stays under Django's 2.5 MB request limit.
    if len(image_data) > 1536 * 1024:
        raise ValueError("The camera image is too large. Please try again.")
    if match.group(1) == "jpeg" and not image_data.startswith(b"\xff\xd8\xff"):
        raise ValueError("The camera image is not a valid JPEG.")
    if match.group(1) == "png" and not image_data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("The camera image is not a valid PNG.")
    extension = "jpg" if match.group(1) == "jpeg" else "png"
    return ContentFile(image_data, name=f"face.{extension}")


def _check_face(image_data: bytes, suffix: str, user_id: int | None = None):
    """Validate a Face ID enrollment capture. Returns ``(error_message, embedding)``."""
    from . import face_auth

    try:
        embedding = face_auth.embed_bytes(image_data, suffix)
    except face_auth.FaceError as exc:
        return str(exc), None
    except Exception:
        logger.exception("Face enrollment failed")
        return "Face ID is unavailable right now. Please try again shortly.", None
    if face_auth.find_enrolled_duplicate(embedding, user_id=user_id):
        # Face-only sign-in identifies people by face, so one face may unlock only one account.
        return "This face is already enrolled for another account.", None
    return None, embedding


def _save_face(user, image_data: bytes, name: str, embedding: list[float]) -> None:
    """Store (or replace) ``user``'s reference photo and cache its embedding."""
    from . import face_auth

    existing = FaceProfile.objects.filter(user=user).first()
    if existing:
        face_auth.forget_reference(existing)
        existing.reference_image.delete(save=False)
        existing.delete()
    profile = FaceProfile.objects.create(user=user, reference_image=ContentFile(image_data, name=name))
    face_auth.remember_reference(profile, embedding)


@require_POST
def face_login_view(request):
    """Sign in with the face alone: the capture is matched against every enrolled face."""
    from . import face_auth

    if limited := _rate_limit_response(request, "face-login", AUTH_RATE_LIMIT, AUTH_RATE_WINDOW_SECONDS):
        return limited
    try:
        capture = _face_capture(request.POST.get("face_image"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    try:
        embedding = face_auth.embed_bytes(capture.read(), face_auth.suffix_for(capture))
        user = face_auth.identify(embedding)
    except face_auth.FaceError as exc:
        return JsonResponse({"error": str(exc)}, status=401)
    except Exception:
        logger.exception("Face sign-in failed")
        return JsonResponse({"error": "Face ID is unavailable right now. Please sign in with your password."}, status=503)

    auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    _audit(user, "face_login_succeeded")
    return JsonResponse({"ok": True, "redirect": "/"})


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("chat:index")

    if request.method == "POST" and _rate_limit_response(request, "signup", SIGNUP_RATE_LIMIT, SIGNUP_RATE_WINDOW_SECONDS):
        form = UserCreationForm(request.POST)
        form.add_error(None, "Too many account creation attempts. Please try again later.")
        return render(request, "chat/signup.html", {"form": form}, status=429)

    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            capture = _face_capture(request.POST.get("face_image"))
        except ValueError as exc:
            form.add_error(None, f"Face enrollment failed: {exc}")
        else:
            image_data = capture.read()
            error, embedding = _check_face(image_data, Path(capture.name).suffix)
            if error:
                form.add_error(None, f"Face enrollment failed: {error}")
            else:
                with transaction.atomic():
                    user = form.save()
                    _save_face(user, image_data, capture.name, embedding)
                auth_login(request, user)
                _audit(user, "face_profile_enrolled")
                return redirect("chat:index")

    return render(request, "chat/signup.html", {"form": form})


@require_POST
def face_enroll_view(request):
    """Enroll Face ID from the login page: confirm the password, save the face, sign in."""
    if limited := _rate_limit_response(request, "face-enroll", AUTH_RATE_LIMIT, AUTH_RATE_WINDOW_SECONDS):
        return limited
    user = authenticate(
        request,
        username=(request.POST.get("username") or "").strip(),
        password=request.POST.get("password") or "",
    )
    if user is None:
        return JsonResponse({"error": "Incorrect username or password."}, status=401)
    try:
        capture = _face_capture(request.POST.get("face_image"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    image_data = capture.read()
    error, embedding = _check_face(image_data, Path(capture.name).suffix, user_id=user.pk)
    if error:
        return JsonResponse({"error": error}, status=400)
    _save_face(user, image_data, capture.name, embedding)
    auth_login(request, user)
    _audit(user, "face_profile_enrolled", source="login_page")
    return JsonResponse({"ok": True, "redirect": "/"})


@login_required
def face_setup_view(request):
    """Let a signed-in user enroll or replace their Face ID."""
    error = None
    if request.method == "POST":
        try:
            capture = _face_capture(request.POST.get("face_image"))
        except ValueError as exc:
            error = str(exc)
        else:
            image_data = capture.read()
            error, embedding = _check_face(image_data, Path(capture.name).suffix, user_id=request.user.pk)
            if not error:
                _save_face(request.user, image_data, capture.name, embedding)
                _audit(request.user, "face_profile_enrolled")
                return redirect("chat:index")
    has_profile = FaceProfile.objects.filter(user=request.user).exists()
    return render(request, "chat/face_setup.html", {"error": error, "has_face_profile": has_profile})


@require_POST
def logout_view(request):
    auth_logout(request)
    return redirect("chat:login")


@login_required
@require_POST
def face_profile_delete(request):
    """Let a user revoke face-login enrollment and remove the stored reference image."""
    from . import face_auth

    profile = get_object_or_404(FaceProfile, user=request.user)
    face_auth.forget_reference(profile)
    profile.reference_image.delete(save=False)
    profile.delete()
    _audit(request.user, "face_profile_deleted")
    return JsonResponse({"ok": True})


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
    note = (payload.get("note") or "").strip()[:500]
    if value != -1:
        note = ""

    message = get_object_or_404(
        Message, pk=payload.get("message_id"), conversation__user=request.user, role="assistant"
    )
    message.feedback = value
    message.feedback_note = note
    message.feedback_review_status = "pending" if value == -1 else "not_needed"
    message.feedback_review_category = ""
    message.feedback_review_notes = ""
    message.feedback_eval_approved = False
    message.feedback_reviewed_at = None
    message.save(
        update_fields=[
            "feedback",
            "feedback_note",
            "feedback_review_status",
            "feedback_review_category",
            "feedback_review_notes",
            "feedback_eval_approved",
            "feedback_reviewed_at",
        ]
    )
    _audit(request.user, "answer_feedback_recorded", value=value, has_note=bool(note), route=message.route)
    return JsonResponse({"ok": True, "feedback": message.feedback})


@login_required
@require_POST
def ticket_confirm(request):
    """Create a user-confirmed ticket exactly once for a client idempotency key."""
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    summary = (payload.get("summary") or "").strip()
    priority = (payload.get("priority") or "normal").strip()
    idempotency_key = (payload.get("idempotency_key") or "").strip()
    if not summary or len(summary) > 2000:
        return JsonResponse({"error": "Ticket summary must contain 1–2000 characters."}, status=400)
    if priority not in dict(Ticket.PRIORITY_CHOICES):
        return JsonResponse({"error": "Invalid ticket priority."}, status=400)
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", idempotency_key):
        return JsonResponse({"error": "Invalid ticket confirmation key."}, status=400)

    ticket = Ticket.objects.filter(idempotency_key=idempotency_key).first()
    created = False
    if ticket is None:
        from .triage import triage_ticket

        triage = triage_ticket(summary)
        ticket, created = Ticket.objects.get_or_create(
            idempotency_key=idempotency_key,
            defaults={
                "user": request.user,
                "summary": summary,
                "priority": priority,
                "category": triage["category"],
                "recommended_priority": triage["recommended_priority"],
                "triage_confidence": triage["confidence"],
                "triage_reason": triage["reason"],
                "triage_details": triage["details"],
                "suggested_resolution": triage["suggested_resolution"],
            },
        )
    if ticket.user_id != request.user.id:
        return JsonResponse({"error": "Ticket confirmation could not be verified."}, status=404)
    if created:
        _audit(request.user, "ticket_created", ticket=ticket.number, priority=priority)
        if ticket.recommended_priority and ticket.recommended_priority != ticket.priority:
            proposed = SupportAction.objects.create(
                ticket=ticket,
                action_type="priority",
                proposed_value=ticket.recommended_priority,
                rationale=(f"AI triage recommendation: {ticket.triage_reason}"[:500]),
                requested_by=request.user,
            )
            _audit(
                request.user,
                "support_action_proposed",
                ticket=ticket.number,
                action_id=proposed.pk,
                action_type="priority",
                source="ticket_triage",
            )
    return JsonResponse(
        {
            "ok": True,
            "created": created,
            "ticket": {
                "number": ticket.number,
                "summary": ticket.summary,
                "priority": ticket.priority,
                "status": ticket.status,
                "triage": {
                    "category": ticket.category,
                    "recommended_priority": ticket.recommended_priority,
                    "confidence": ticket.triage_confidence,
                    "reason": ticket.triage_reason,
                    "details": ticket.triage_details,
                    "suggested_resolution": ticket.suggested_resolution,
                },
            },
        }
    )


@login_required
@require_GET
def ticket_list(request):
    if denied := _permission_required(request, "chat.manage_tickets"):
        return denied

    tickets = (
        Ticket.objects.select_related("user", "assigned_to")
        .prefetch_related("comments__author", "proposed_actions__requested_by", "proposed_actions__reviewed_by")[:100]
    )
    return JsonResponse(
        {
            "tickets": [
                {
                    "number": ticket.number,
                    "summary": ticket.summary,
                    "priority": ticket.priority,
                    "recommended_priority": ticket.recommended_priority,
                    "category": ticket.category,
                    "triage_confidence": ticket.triage_confidence,
                    "triage_reason": ticket.triage_reason,
                    "triage_details": ticket.triage_details,
                    "suggested_resolution": ticket.suggested_resolution,
                    "status": ticket.status,
                    "requester": ticket.user.username,
                    "assignee": ticket.assigned_to.username if ticket.assigned_to else None,
                    "comments": [
                        {"author": comment.author.username, "body": comment.body, "created_at": comment.created_at.isoformat()}
                        for comment in ticket.comments.all()
                    ],
                    "proposed_actions": [
                        {
                            "id": action.pk,
                            "action_type": action.action_type,
                            "proposed_value": action.proposed_value,
                            "rationale": action.rationale,
                            "requested_by": action.requested_by.username,
                            "status": action.status,
                            "reviewed_by": action.reviewed_by.username if action.reviewed_by else None,
                        }
                        for action in ticket.proposed_actions.all()
                    ],
                }
                for ticket in tickets
            ]
        }
    )


@login_required
@require_POST
def ticket_update(request, pk):
    if denied := _permission_required(request, "chat.manage_tickets"):
        return denied
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    ticket = get_object_or_404(Ticket, pk=pk)
    status = payload.get("status", ticket.status)
    priority = payload.get("priority", ticket.priority)
    if status not in dict(Ticket.STATUS_CHOICES) or priority not in dict(Ticket.PRIORITY_CHOICES):
        return JsonResponse({"error": "Invalid ticket status or priority."}, status=400)
    ticket.status = status
    ticket.priority = priority
    assignee_id = payload.get("assignee_id")
    if assignee_id is not None:
        assignee = get_object_or_404(User, pk=assignee_id, is_staff=True)
        ticket.assigned_to = assignee
    ticket.save()

    comment_body = (payload.get("comment") or "").strip()
    if comment_body:
        TicketComment.objects.create(ticket=ticket, author=request.user, body=comment_body[:2000])
    _audit(request.user, "ticket_updated", ticket=ticket.number, status=status, priority=priority, has_comment=bool(comment_body))
    return JsonResponse({"ok": True, "ticket": ticket.number, "status": ticket.status, "priority": ticket.priority})


@login_required
@require_POST
def upload_doc(request):
    """Index a staff-approved document into a domain's vector store."""
    if denied := _permission_required(request, "chat.manage_knowledge_base"):
        return denied

    from ingestion.upload import SUPPORTED_EXTENSIONS, validate_upload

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
    job = KnowledgeIngestionJob.objects.create(
        domain=domain, source_name=safe_name, source_type="upload", created_by=request.user
    )
    job.file.save(safe_name, ContentFile(upload.read()), save=True)
    _audit(request.user, "knowledge_ingestion_queued", job_id=job.pk, domain=domain, source=safe_name)
    return JsonResponse({"ok": True, "job_id": job.pk, "status": job.status, "source": safe_name}, status=202)


@login_required
@require_POST
def add_text_doc(request):
    """Create and immediately index a staff-authored Markdown policy or data source."""
    if denied := _permission_required(request, "chat.manage_knowledge_base"):
        return denied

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

    job = KnowledgeIngestionJob.objects.create(
        domain=domain, source_name=safe_name, source_type="manual", created_by=request.user
    )
    job.file.save(safe_name, ContentFile(text.encode("utf-8")), save=True)
    _audit(request.user, "knowledge_ingestion_queued", job_id=job.pk, domain=domain, source=safe_name)
    return JsonResponse({"ok": True, "job_id": job.pk, "status": job.status, "source": safe_name}, status=202)


@login_required
@require_GET
def knowledge_job_status(request, pk):
    if denied := _permission_required(request, "chat.manage_knowledge_base"):
        return denied
    job = get_object_or_404(KnowledgeIngestionJob, pk=pk)
    return JsonResponse(
        {
            "id": job.pk,
            "source": job.source_name,
            "status": job.status,
            "error": job.error,
            "chunks_added": job.chunks_added,
            "version": job.document_version,
        }
    )


@login_required
@require_POST
def ticket_action_propose(request, pk):
    if denied := _permission_required(request, "chat.manage_tickets"):
        return denied
    ticket = get_object_or_404(Ticket, pk=pk)
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    action_type = payload.get("action_type")
    value = str(payload.get("proposed_value", ""))
    rationale = (payload.get("rationale") or "").strip()[:500]
    allowed_values = {
        "priority": set(dict(Ticket.PRIORITY_CHOICES)),
        "status": set(dict(Ticket.STATUS_CHOICES)),
    }
    if action_type not in allowed_values or value not in allowed_values[action_type] or not rationale:
        return JsonResponse({"error": "Provide a valid ticket change and a short rationale."}, status=400)

    action = SupportAction.objects.create(
        ticket=ticket,
        action_type=action_type,
        proposed_value=value,
        rationale=rationale,
        requested_by=request.user,
    )
    _audit(request.user, "support_action_proposed", ticket=ticket.number, action_id=action.pk, action_type=action_type)
    return JsonResponse({"ok": True, "action_id": action.pk, "status": action.status}, status=201)


@login_required
@require_POST
def ticket_action_decide(request, pk):
    if denied := _permission_required(request, "chat.manage_tickets"):
        return denied
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)
    decision = payload.get("decision")
    if decision not in {"approve", "reject"}:
        return JsonResponse({"error": "decision must be approve or reject."}, status=400)

    with transaction.atomic():
        action = get_object_or_404(SupportAction.objects.select_for_update().select_related("ticket"), pk=pk)
        if action.status != "pending":
            return JsonResponse({"error": "This action has already been reviewed."}, status=409)
        if action.requested_by_id == request.user.id:
            return JsonResponse({"error": "A different staff member must review this action."}, status=403)
        action.status = "approved" if decision == "approve" else "rejected"
        action.reviewed_by = request.user
        action.reviewed_at = timezone.now()
        action.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        if decision == "approve":
            setattr(action.ticket, action.action_type, action.proposed_value)
            action.ticket.save(update_fields=[action.action_type, "updated_at"])

    _audit(
        request.user,
        "support_action_decided",
        action_id=action.pk,
        ticket=action.ticket.number,
        decision=decision,
    )
    return JsonResponse({"ok": True, "action_id": action.pk, "status": action.status})


@login_required
@require_GET
def analytics_view(request):
    """Simple usage + feedback dashboard."""
    if denied := _permission_required(request, "chat.view_organization_analytics"):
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
    answer_events = AuditEvent.objects.filter(event_type="assistant_answer_completed")
    latencies = [event.metadata.get("latency_ms") for event in answer_events if isinstance(event.metadata.get("latency_ms"), int)]
    average_latency_ms = round(sum(latencies) / len(latencies)) if latencies else None

    return render(
        request,
        "chat/analytics.html",
        {
            "total_answers": len(assistant_msgs),
            "total_conversations": Conversation.objects.count(),
            "total_up": sum(1 for m in assistant_msgs if m.feedback == 1),
            "total_down": sum(1 for m in assistant_msgs if m.feedback == -1),
            "open_tickets": Ticket.objects.filter(status="open").count(),
            "knowledge_documents": KnowledgeDocument.objects.count(),
            "average_latency_ms": average_latency_ms,
            "domain_rows": domain_rows,
            "days": days,
            "thumbs_down": thumbs_down,
        },
    )


@login_required
@require_GET
def kb_list(request, domain):
    """Documents currently in a domain's knowledge base; uploaded ones are deletable."""
    if denied := _permission_required(request, "chat.manage_knowledge_base"):
        return denied

    if domain not in VECTOR_DOMAINS:
        return JsonResponse({"error": "bad domain"}, status=400)

    from ingestion.chunking import load_parents

    uploaded = set()
    uploads_dir = DATA_DIR / domain / "uploads"
    if uploads_dir.exists():
        uploaded = {p.name for p in uploads_dir.iterdir() if p.is_file()}

    sources = sorted({v["source"] for v in load_parents(domain).values()})
    documents = {document.source: document for document in KnowledgeDocument.objects.filter(domain=domain)}
    return JsonResponse(
        {
            "documents": [
                {
                    "source": source,
                    "uploaded": source in uploaded,
                    "version": documents[source].version if source in documents else None,
                    "source_type": documents[source].source_type if source in documents else "built_in",
                }
                for source in sources
            ]
        }
    )


@login_required
@require_POST
def kb_delete(request):
    """Remove an uploaded document from a domain: chunks, parents, and the file."""
    if denied := _permission_required(request, "chat.manage_knowledge_base"):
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
    KnowledgeDocument.objects.filter(domain=domain, source=source).delete()

    from ingestion import kb_version

    kb_version.bump(domain)  # other web workers reload their indexes on their next question

    from agents import semantic_cache
    from agents.orchestrator import AGENT_REGISTRY

    refresh = getattr(AGENT_REGISTRY[domain][0], "refresh", None)
    if refresh:
        refresh()
    semantic_cache.clear()  # cached answers may cite the deleted doc
    _audit(request.user, "knowledge_document_deleted", domain=domain, source=source, chunks_removed=len(ids))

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
    if limited := _rate_limit_response(
        request, "assistant-query", ASK_RATE_LIMIT, ASK_RATE_WINDOW_SECONDS, user_id=request.user.id
    ):
        return limited

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    question = (payload.get("question") or "").strip()
    if not question:
        return JsonResponse({"error": "Question must not be empty."}, status=400)
    if len(question) > MAX_QUESTION_CHARS:
        return JsonResponse(
            {"error": f"Questions are limited to {MAX_QUESTION_CHARS} characters. Please shorten it."},
            status=400,
        )

    conversation = None
    if payload.get("conversation_id"):
        conversation = get_object_or_404(Conversation, pk=payload["conversation_id"], user=request.user)

    from agents.orchestrator import ask_stream  # imported lazily so a missing key never crashes the app on load

    user = request.user

    def event_stream():
        nonlocal conversation
        started_at = time.perf_counter()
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
                    # Ticket creation is an external side effect. The model may only prepare
                    # a summary; the browser must explicitly confirm before a ticket is made.
                    final_answer = (
                        "I can create an IT support ticket with this summary. Review the priority "
                        "and select **Create ticket** to confirm."
                    )
                    yield json.dumps({"type": "ticket_confirmation", "summary": event["summary"]}) + "\n"
                    yield json.dumps({"type": "delta", "text": final_answer}) + "\n"
                    yield json.dumps({"type": "chunks", "chunks": []}) + "\n"
                    yield json.dumps({"type": "done", "final_answer": final_answer}) + "\n"
                    continue
                yield json.dumps(event) + "\n"
        except Exception:
            # Log the details server-side; provider and internal errors can contain hostnames,
            # request IDs, or configuration hints that should not reach the browser.
            logger.exception("Assistant answer failed for user %s", user.pk)
            yield json.dumps(
                {"type": "error", "error": "The assistant could not answer right now. Please try again shortly."}
            ) + "\n"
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
        _audit(
            user,
            "assistant_answer_completed",
            route=route,
            chunk_count=len(chunks),
            evidence_label=confidence.get("label", "unverified"),
            latency_ms=round((time.perf_counter() - started_at) * 1000),
        )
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
