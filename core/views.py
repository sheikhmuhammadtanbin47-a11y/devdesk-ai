# ============================================================
# DevDesk AI - core/views.py (full file, rebuilt)
# Replace the WHOLE views.py with this file.
# Contains: dashboard, project_list, bug_list, ask_ai,
#           transcribe_voice (Whisper - any language)
# ============================================================

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

# PRIVATE: the whole assistant is locked. Only people the owner gives
# an account to can open the chat or ask the AI anything - so company
# information can never leak to outsiders.
LOGIN_PAGE = "/api/login/"

# The AI engine file (Groq version) - wherever it sits in the project.
try:
    from .ai_engine import ask_ai_engine, ask_ai_with_file
except Exception:
    try:
        from ai_engine import ask_ai_engine, ask_ai_with_file
    except Exception:
        try:
            from devdesk_ai.ai_engine import ask_ai_engine, ask_ai_with_file
        except Exception:
            ask_ai_engine = None
            ask_ai_with_file = None


@login_required(login_url=LOGIN_PAGE)
def dashboard(request):
    return render(request, 'dashboard.html')


def project_list(request):
    try:
        from .models import Project
        items = [{"id": p.id, "name": str(p)} for p in Project.objects.all()]
    except Exception:
        items = []
    return JsonResponse({"projects": items})


def bug_list(request):
    try:
        from .models import Bug
        items = [{"id": b.id, "name": str(b)} for b in Bug.objects.all()]
    except Exception:
        items = []
    return JsonResponse({"bugs": items})


@login_required(login_url=LOGIN_PAGE)
@csrf_exempt
def ask_ai(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST request needed"}, status=405)
    question = ""
    upload = None
    if request.FILES.get("file") is not None or request.POST:
        # Form send (used when a file is attached).
        question = (request.POST.get("question") or "").strip()
        upload = request.FILES.get("file")
    else:
        # Normal JSON send.
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
            question = (data.get("question") or "").strip()
        except Exception:
            question = ""
    if not question and upload is None:
        return JsonResponse({"error": "No question given"}, status=400)
    if ask_ai_engine is None:
        return JsonResponse({"error": "AI engine file not found"}, status=500)
    try:
        if upload is not None:
            if ask_ai_with_file is None:
                return JsonResponse(
                    {"error": "File reading is not set up in the AI engine"},
                    status=500)
            answer = ask_ai_with_file(question, upload.name, upload.read())
        else:
            answer = ask_ai_engine(question)
        return JsonResponse({"answer": answer})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


# ============================================================
# Voice -> text with Whisper (auto language detect - any language)
# ============================================================

import os as _os
from django.contrib.auth.decorators import login_required as _login_required
from django.http import JsonResponse as _JsonResponse
from django.views.decorators.csrf import csrf_exempt as _csrf_exempt


def _groq_key():
    key = _os.environ.get("GROQ_API_KEY")
    if key:
        return key.strip()
    folder = _os.path.dirname(_os.path.abspath(__file__))
    for _ in range(4):
        env_path = _os.path.join(folder, ".env")
        if _os.path.exists(env_path):
            with open(env_path, encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith("GROQ_API_KEY="):
                        return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
        folder = _os.path.dirname(folder)
    return None


def _fix_transcript(text, key):
    """After Whisper writes the speech down, the chat AI checks it once
    and fixes words that were clearly heard wrong (using the meaning of
    the sentence). Same language, same script - never translates.
    On any problem, returns the original text."""
    if not text or len(text) < 4:
        return text
    try:
        from groq import Groq
        client = Groq(api_key=key)
        done = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            temperature=0,
            messages=[
                {"role": "system", "content": (
                    "You correct speech-to-text transcripts. The listener "
                    "sometimes hears words wrong. Using the meaning of the "
                    "sentence, fix ONLY clearly wrong words. Keep the exact "
                    "same language and script. Do not translate, do not "
                    "answer, do not add or remove ideas. Output ONLY the "
                    "corrected transcript.")},
                {"role": "user", "content": text},
            ],
        )
        fixed = (done.choices[0].message.content or "").strip()
        if fixed and len(fixed) < len(text) * 3:
            return fixed
    except Exception:
        pass
    return text


def _gemini_key():
    key = _os.environ.get("GEMINI_API_KEY")
    if key:
        return key.strip()
    folder = _os.path.dirname(_os.path.abspath(__file__))
    for _ in range(4):
        env_path = _os.path.join(folder, ".env")
        if _os.path.exists(env_path):
            with open(env_path, encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith("GEMINI_API_KEY="):
                        return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
        folder = _os.path.dirname(folder)
    return None


def _transcribe_with_gemini(audio_bytes, mime, key):
    """Google Gemini listens to the audio itself - Google's hearing is
    very strong for Bangla. Returns '' if Gemini is busy/unavailable."""
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        part = types.Part.from_bytes(data=audio_bytes,
                                     mime_type=mime or "audio/webm")
        prompt = ("Transcribe this audio exactly, word for word, in the "
                  "same language the person is speaking. Output ONLY the "
                  "transcript - no translation, no extra words.")
        for model_name in ("gemini-3.8-flash", "gemini-3.8-flash-lite",
                           "gemini-3.5-flash"):
            try:
                resp = client.models.generate_content(
                    model=model_name, contents=[part, prompt])
                if resp.text and resp.text.strip():
                    return resp.text.strip()
            except Exception:
                continue
    except Exception:
        pass
    return ""


@_login_required(login_url=LOGIN_PAGE)
@_csrf_exempt
def transcribe_voice(request):
    """Takes a recorded audio file, returns its text.
    Gemini listens first (best hearing); if Google is busy, Whisper
    listens instead. The language is detected by itself."""
    if request.method != "POST" or "audio" not in request.FILES:
        return _JsonResponse({"error": "audio file needed"}, status=400)
    audio = request.FILES["audio"]
    groq_key = _groq_key()
    audio_bytes = audio.read()
    mime = (audio.content_type or "audio/webm").split(";")[0].strip()

    # 1) Gemini listens first.
    gemini_key = _gemini_key()
    if gemini_key:
        text = _transcribe_with_gemini(audio_bytes, mime, gemini_key)
        if text:
            if groq_key:
                text = _fix_transcript(text, groq_key)
            return _JsonResponse({"text": text})

    # 2) Backup: Whisper listens.
    if not groq_key:
        return _JsonResponse({"error": "No API key found"}, status=500)
    try:
        from groq import Groq
        client = Groq(api_key=key)
        result = client.audio.transcriptions.create(
            file=(audio.name or "voice.webm", audio_bytes),
            model="whisper-large-v3",
            temperature=0,
            prompt="Transcribe the speech exactly as spoken, word for "
                   "word. The speaker may speak Bangla, English, Hindi, "
                   "Arabic, or another language.",
        )
        return _JsonResponse({"text": _fix_transcript(result.text, groq_key)})
    except Exception as e:
        return _JsonResponse({"error": str(e)}, status=500)


# ============================================================
# One account = one place at a time.
# If an account logs in somewhere new, it is logged out from
# everywhere else - so a password cannot be shared with an
# outsider and used by two people at once.
# ============================================================

from django.contrib.auth.signals import user_logged_in as _user_logged_in
from django.contrib.sessions.models import Session as _Session
from django.dispatch import receiver as _receiver


@_receiver(_user_logged_in)
def _one_session_per_user(sender, user, request, **kwargs):
    try:
        current_key = request.session.session_key
        for session in _Session.objects.all():
            try:
                data = session.get_decoded()
            except Exception:
                continue
            if (str(data.get("_auth_user_id")) == str(user.pk)
                    and session.session_key != current_key):
                session.delete()
    except Exception:
        pass


# ============================================================
# EMPLOYEE SELF-REGISTRATION (added)
# A staff member opens their OWN account - but only if the owner
# has already put their name + employee ID in the Employee roster
# (Django admin). One roster entry = one account, ever.
# ============================================================
from django.contrib.auth import get_user_model as _get_user_model
from django.contrib.auth import login as _auth_login
from django.shortcuts import redirect as _redirect


def _norm_text(s):
    return " ".join((s or "").split()).casefold()


def employee_register(request):
    if request.user.is_authenticated:
        return _redirect("/")
    error = ""
    if request.method == "POST":
        full_name = request.POST.get("full_name", "").strip()
        emp_id = request.POST.get("employee_id", "").strip()
        username = request.POST.get("username", "").strip()
        pw1 = request.POST.get("password", "")
        pw2 = request.POST.get("password2", "")
        UserModel = _get_user_model()
        try:
            from .models import Employee
            emp = Employee.objects.filter(employee_id=emp_id).first()
        except Exception:
            emp = None
        if emp is None or _norm_text(emp.name) != _norm_text(full_name):
            error = ("Your name and employee ID were not found in the "
                     "company list. Please check them, or ask the owner "
                     "to add you to the list first.")
        elif emp.account_created:
            error = ("An account has already been created with this "
                     "employee ID. Please log in instead.")
        elif not username:
            error = "Please choose a username."
        elif UserModel.objects.filter(username=username).exists():
            error = "That username is already taken. Please choose another."
        elif len(pw1) < 6:
            error = "Password must be at least 6 characters."
        elif pw1 != pw2:
            error = "The two passwords do not match."
        else:
            user = UserModel.objects.create_user(
                username=username, password=pw1)
            user.first_name = emp.name[:150]
            user.role = emp.role
            user.save()
            emp.account_created = True
            emp.save()
            _auth_login(request, user)
            return _redirect("/")
    return render(request, "register.html", {"error": error})


# ============================================================
# MANAGEMENT PANEL (added) - real pages for an overview,
# Projects & Tasks, Bugs and Documents, in the same dark
# DevDesk look. Creating projects, assigning work and
# tracking bugs happen here now - not only in Django admin.
# ============================================================
from django.contrib.auth.decorators import login_required as _plogin
from django.shortcuts import render as _prender
from django.shortcuts import redirect as _predirect
from django.shortcuts import get_object_or_404 as _get404


def _panel_counts():
    from .models import Project, Bug, Task, Document
    from django.contrib.auth import get_user_model
    U = get_user_model()
    return {
        "projects": Project.objects.count(),
        "open_bugs": Bug.objects.filter(status="Open").count(),
        # "Tasks" on the Overview means work still LEFT to do -
        # a finished (Done) task drops out of this count.
        "tasks": Task.objects.exclude(status="Done").count(),
        "tasks_done": Task.objects.filter(status="Done").count(),
        "members": U.objects.count(),
        "documents": Document.objects.count(),
    }


@_plogin(login_url=LOGIN_PAGE)
def panel_home(request):
    from .models import Bug, Task
    context = _panel_counts()
    context["me"] = request.user
    context["recent_bugs"] = Bug.objects.select_related(
        "project").order_by("-id")[:5]
    context["recent_tasks"] = Task.objects.select_related(
        "project", "assigned_to").order_by("-id")[:5]
    return _prender(request, "panel_home.html", context)


@_plogin(login_url=LOGIN_PAGE)
def panel_projects(request):
    from .models import Project, Task
    from django.contrib.auth import get_user_model
    U = get_user_model()
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "add_project":
            name = request.POST.get("name", "").strip()
            client = request.POST.get("client_name", "").strip()
            status = request.POST.get("status", "Active").strip() or "Active"
            if name:
                Project.objects.create(
                    name=name, client_name=client, status=status)
        elif action == "add_task":
            title = request.POST.get("title", "").strip()
            proj_id = request.POST.get("project", "")
            user_id = request.POST.get("assigned_to", "")
            if title and proj_id:
                task = Task(title=title, project_id=int(proj_id),
                            status="Pending")
                if user_id:
                    task.assigned_to_id = int(user_id)
                task.save()
        elif action == "update_task":
            task = _get404(Task, id=request.POST.get("task_id", ""))
            # Only the person the task belongs to may change its
            # status. The owner (and everyone else) only SEES the
            # result - they cannot mark someone else's work done.
            if task.assigned_to_id == request.user.id:
                task.status = request.POST.get("status", task.status)
                task.save()
        return _predirect("/api/panel/projects/")
    projects = Project.objects.order_by("-id")
    tasks = Task.objects.select_related(
        "project", "assigned_to").order_by("-id")[:20]
    users = U.objects.filter(is_active=True).order_by("username")
    return _prender(request, "panel_projects.html",
                    {"projects": projects, "tasks": tasks, "users": users,
                     "me": request.user,
                     "task_statuses": ["Pending", "In Progress", "Done"]})


@_plogin(login_url=LOGIN_PAGE)
def panel_bugs(request):
    from .models import Bug, Project
    from django.contrib.auth import get_user_model
    U = get_user_model()
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "report_bug":
            title = request.POST.get("title", "").strip()
            desc = request.POST.get("description", "").strip()
            proj_id = request.POST.get("project", "")
            user_id = request.POST.get("assigned_to", "")
            if title and proj_id:
                bug = Bug(title=title, description=desc,
                          project_id=int(proj_id),
                          reported_by=request.user, status="Open")
                if user_id:
                    bug.assigned_to_id = int(user_id)
                bug.save()
        elif action == "update_bug":
            bug = _get404(Bug, id=request.POST.get("bug_id", ""))
            bug.status = request.POST.get("status", bug.status)
            uid = request.POST.get("assigned_to", "")
            bug.assigned_to_id = int(uid) if uid else None
            bug.save()
        return _predirect("/api/panel/bugs/")
    bugs = Bug.objects.select_related(
        "project", "reported_by", "assigned_to").order_by("-id")[:30]
    projects = Project.objects.order_by("name")
    users = U.objects.filter(is_active=True).order_by("username")
    return _prender(request, "panel_bugs.html",
                    {"bugs": bugs, "projects": projects, "users": users,
                     "statuses": ["Open", "In Progress", "Fixed", "Closed"]})


@_plogin(login_url=LOGIN_PAGE)
def panel_documents(request):
    from .models import Document
    docs = Document.objects.select_related("project").order_by("-id")[:30]
    return _prender(request, "panel_documents.html", {"documents": docs})
