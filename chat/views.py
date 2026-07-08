import json

from django.http import JsonResponse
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

    from agents.orchestrator import ask  # imported lazily so a missing key never crashes the app on load

    history = request.session.get(SESSION_HISTORY_KEY, [])
    result = ask(question, history=history)

    history.append({"question": question, "answer": result["final_answer"]})
    request.session[SESSION_HISTORY_KEY] = history

    return JsonResponse(
        {
            "standalone_question": result["standalone_question"],
            "route": result["route"],
            "final_answer": result["final_answer"],
        }
    )
