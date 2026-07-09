import json

from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from config import GROQ_API_KEY

SESSION_HISTORY_KEY = "qa_history"


@require_GET
def index(request):
    request.session.setdefault(SESSION_HISTORY_KEY, [])
    return render(request, "chat/index.html", {"groq_key_missing": not GROQ_API_KEY})


@require_POST
def reset_view(request):
    request.session[SESSION_HISTORY_KEY] = []
    return JsonResponse({"ok": True})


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

    from agents.orchestrator import ask_stream  # imported lazily so a missing key never crashes the app on load

    history = request.session.get(SESSION_HISTORY_KEY, [])

    def event_stream():
        final_answer = ""
        try:
            for event in ask_stream(question, history=history):
                if event["type"] == "done":
                    final_answer = event["final_answer"]
                yield json.dumps(event) + "\n"
        except Exception as exc:  # surface the error to the client instead of a dropped connection
            yield json.dumps({"type": "error", "error": str(exc)}) + "\n"
            return

        # Persist the turn. The session middleware saves before the streaming body runs,
        # so we must save explicitly once the answer is complete.
        history.append({"question": question, "answer": final_answer})
        request.session[SESSION_HISTORY_KEY] = history
        request.session.save()

    response = StreamingHttpResponse(event_stream(), content_type="application/x-ndjson")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"  # disable proxy buffering (nginx & friends)
    return response
