# ============================================================
# DevDesk AI - core/automation.py (NEW FILE)
# Put this file inside the "core" folder, next to models.py.
#
# What it does (15 Dec 2026 update):
# 1) Project-wise dashboard - Project A shows only A, B only B.
# 2) GitHub tracker - today / weekly / monthly commits,
#    contribution and ESTIMATED active hours per member.
# 3) Slack intake - a bug written in Slack becomes a DevDesk
#    bug by itself. No manual entry.
# 4) AI triage - reads the related GitHub code, writes a
#    solution, and auto-assigns the right member
#    (frontend issue -> frontend developer) and tells them
#    on Slack.
#
# Tokens are read ONLY from environment variables
# (Render > Environment). Never write a token in this file:
#   GITHUB_TOKEN, GITHUB_WEBHOOK_SECRET,
#   SLACK_BOT_TOKEN, SLACK_SIGNING_SECRET
# ============================================================

import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.request
import urllib.error
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

LOGIN_PAGE = "/api/login/"


def _env(name):
    return (os.environ.get(name) or "").strip()


# ------------------------------------------------------------
# Small helpers
# ------------------------------------------------------------

def estimate_hours(timestamps):
    """GitHub does not know real working hours, so this is an
    ESTIMATE: time between commits in one sitting, where a gap
    longer than 2 hours starts a new sitting. One sitting with
    a single commit counts as 0.5 hour."""
    times = sorted(timestamps)
    if not times:
        return 0.0
    total = 0.5
    for prev, cur in zip(times, times[1:]):
        gap = (cur - prev).total_seconds() / 3600.0
        total += gap if gap <= 2 else 0.5
    return round(total, 1)


CATEGORY_WORDS = {
    "Frontend": ["frontend", "front-end", "ui", "css", "html", "button",
                 "page", "screen", "layout", "design", "mobile view",
                 "responsive", "react", "vue", "javascript", "js error",
                 "login page", "form", "menu", "color", "image not"],
    "Backend": ["backend", "back-end", "api", "database", "db", "server",
                "500", "django", "python", "query", "sql", "login fail",
                "password", "payment", "endpoint", "migration"],
    "DevOps": ["deploy", "deployment", "render", "hosting", "ssl",
               "domain", "down", "server down", "build fail", "ci"],
    "QA": ["test", "testing", "qa", "reproduce", "steps to"],
    "Designer": ["figma", "logo", "banner", "poster", "icon design"],
}


def classify_issue(text):
    low = (text or "").lower()
    best, best_score = "Other", 0
    for category, words in CATEGORY_WORDS.items():
        score = sum(1 for w in words if w in low)
        if score > best_score:
            best, best_score = category, score
    return best


def choose_assignee(project, category):
    """Pick the project member with the matching skill who has
    the least open work. Frontend issue -> Frontend member.
    Full Stack can take Frontend or Backend."""
    from .models import Bug, ProjectMember, Task

    members = list(ProjectMember.objects.filter(project=project)
                   .select_related("user"))
    if not members:
        return None

    def skill_ok(skill):
        if category == "Other":
            return True
        if skill == category:
            return True
        if skill == "Full Stack" and category in ("Frontend", "Backend"):
            return True
        return False

    pool = [m for m in members if skill_ok(m.skill)] or members

    def open_work(member):
        uid = member.user_id
        return (Bug.objects.filter(project=project, assigned_to_id=uid)
                .exclude(status__in=["Fixed", "Closed"]).count()
                + Task.objects.filter(project=project, assigned_to_id=uid)
                .exclude(status="Done").count())

    pool.sort(key=open_work)
    return pool[0].user


# ------------------------------------------------------------
# GitHub API (standard library only - nothing to install)
# ------------------------------------------------------------

def _github_get(path):
    token = _env("GITHUB_TOKEN")
    req = urllib.request.Request(
        "https://api.github.com" + path,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "DevDesk-AI",
            **({"Authorization": "Bearer " + token} if token else {}),
        })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _save_commit(project, sha, message, author_login, when, url,
                 additions=0, deletions=0, files_changed=0):
    from django.contrib.auth import get_user_model
    from .models import CommitActivity

    user = None
    if author_login:
        user = get_user_model().objects.filter(
            github_username__iexact=author_login).first()
    obj, created = CommitActivity.objects.get_or_create(
        project=project, sha=sha,
        defaults={
            "user": user,
            "github_username": author_login or "",
            "message": (message or "")[:500],
            "additions": additions or 0,
            "deletions": deletions or 0,
            "files_changed": files_changed or 0,
            "url": url or "",
            "committed_at": when,
        })
    if not created and user is not None and obj.user_id != user.id:
        # Commit was synced before the member's GitHub username
        # was set - link it to the member now.
        obj.user = user
        obj.save(update_fields=["user"])
    return created


def sync_github_commits(project, limit=50):
    """Pull the newest commits of the project's repo into the
    tracker. Returns (new_count, error_text)."""
    repo = (project.github_repo or "").strip().strip("/")
    if not repo or "/" not in repo:
        return 0, "No GitHub repo set for this project (owner/repo)."
    if not _env("GITHUB_TOKEN"):
        return 0, "GITHUB_TOKEN is not set on Render."
    try:
        commits = _github_get(f"/repos/{repo}/commits?per_page={limit}")
    except Exception as e:
        return 0, f"Could not fetch from GitHub: {e}"
    new_count = 0
    for item in commits:
        commit = item.get("commit") or {}
        when = parse_datetime(((commit.get("author") or {})
                               .get("date") or ""))
        if when is None:
            continue
        if timezone.is_naive(when):
            when = timezone.make_aware(when, timezone.utc)
        login = ((item.get("author") or {}).get("login") or "")
        # One extra call per NEW commit gives lines/files.
        additions = deletions = files_changed = 0
        from .models import CommitActivity
        if not CommitActivity.objects.filter(
                project=project, sha=item.get("sha", "")).exists():
            try:
                detail = _github_get(f"/repos/{repo}/commits/{item['sha']}")
                stats = detail.get("stats") or {}
                additions = stats.get("additions", 0)
                deletions = stats.get("deletions", 0)
                files_changed = len(detail.get("files") or [])
            except Exception:
                pass
        if _save_commit(project, item.get("sha", ""),
                        commit.get("message", ""), login, when,
                        item.get("html_url", ""),
                        additions, deletions, files_changed):
            new_count += 1
    return new_count, ""


def _related_code_context(project, category, text, max_files=3):
    """Best effort: find a few related code files in the repo so
    the AI solution is about THIS project's real code."""
    repo = (project.github_repo or "").strip().strip("/")
    if not repo or "/" not in repo or not _env("GITHUB_TOKEN"):
        return ""
    exts = {
        "Frontend": (".html", ".css", ".js", ".jsx", ".tsx", ".vue"),
        "Backend": (".py", ".php", ".rb", ".java", ".go"),
    }.get(category, (".py", ".html", ".js"))
    words = [w for w in re.findall(r"[a-z]{4,}", (text or "").lower())]
    try:
        info = _github_get(f"/repos/{repo}")
        branch = info.get("default_branch") or "main"
        tree = _github_get(
            f"/repos/{repo}/git/trees/{branch}?recursive=1")
        paths = [t["path"] for t in tree.get("tree", [])
                 if t.get("type") == "blob"
                 and t["path"].lower().endswith(exts)]
        paths.sort(key=lambda p: -sum(1 for w in words
                                      if w in p.lower()))
        chunks = []
        for path in paths[:max_files]:
            try:
                data = _github_get(f"/repos/{repo}/contents/{path}")
                import base64
                code = base64.b64decode(data.get("content", "")) \
                    .decode("utf-8", "ignore")[:3000]
                chunks.append(f"FILE: {path}\n{code}")
            except Exception:
                continue
        return "\n\n".join(chunks)
    except Exception:
        return ""


# ------------------------------------------------------------
# AI solution
# ------------------------------------------------------------

def ai_solution(project, title, description, category):
    code = _related_code_context(
        project, category, title + " " + (description or ""))
    prompt = (
        "You are DevDesk AI, a company assistant. A bug was reported "
        f"in project '{project.name}'. Category: {category}.\n"
        f"Bug: {title}\nDetails: {description or '-'}\n"
        + (f"\nRelated code from the project repo:\n{code}\n" if code else "")
        + "\nWrite a short, clear solution: 1) likely cause, "
          "2) exact steps to fix, 3) how to test the fix. "
          "Do not invent file names that are not shown above.")
    try:
        try:
            from .ai_engine import ask_ai_engine
        except Exception:
            from ai_engine import ask_ai_engine
        answer = ask_ai_engine(prompt)
        if answer and str(answer).strip():
            return str(answer).strip()
    except Exception:
        pass
    return ("AI solution could not be generated yet (check the AI engine/key). "
            f"Category: {category}. Assigned member, please check: {title}")


# ------------------------------------------------------------
# Slack
# ------------------------------------------------------------

def slack_post(channel, text):
    token = _env("SLACK_BOT_TOKEN")
    if not token or not channel:
        return False
    body = json.dumps({"channel": channel, "text": text}).encode()
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return bool(json.loads(resp.read().decode()).get("ok"))
    except Exception:
        return False


def _slack_signature_ok(request):
    secret = _env("SLACK_SIGNING_SECRET")
    if not secret:
        return True  # not set up yet - accept, but set it in Render
    ts = request.headers.get("X-Slack-Request-Timestamp", "")
    sig = request.headers.get("X-Slack-Signature", "")
    if not ts or abs(time.time() - int(ts)) > 60 * 5:
        return False
    base = f"v0:{ts}:".encode() + request.body
    mine = "v0=" + hmac.new(secret.encode(), base,
                            hashlib.sha256).hexdigest()
    return hmac.compare_digest(mine, sig)


_RESUMING = set()
_RESUME_LOCK = threading.Lock()

BUG_WORDS = ["bug", "error", "issue", "problem", "not working",
             "kaj korche na", "kaj kore na", "broken", "fix",
             "সমস্যা", "কাজ করছে না", "এরর"]


def create_bug_from_text(project, title, description, source,
                         external_id="", reported_by=None):
    """One place for every auto bug: classify, AI solution,
    auto-assign the right member, tell them on Slack."""
    from .models import Bug

    bug = None
    if external_id:
        bug = Bug.objects.filter(external_id=external_id).first()
        if bug is not None and bug.ai_solution and \
                "being prepared" not in bug.ai_solution:
            return None  # already handled - no duplicate
    category = classify_issue(title + " " + (description or ""))
    assignee = choose_assignee(project, category)
    if bug is None:
        # Save the bug FIRST, before the slow AI call, so it is
        # never lost if the free server restarts mid-solution.
        bug = Bug.objects.create(
            title=title[:255], description=description or "",
            project=project, reported_by=reported_by,
            assigned_to=assignee, status="Open", category=category,
            ai_solution="AI solution is being prepared...",
            source=source, external_id=external_id or "")
    solution = ai_solution(project, title, description, category)
    bug.ai_solution = solution
    bug.category = category
    if assignee is not None:
        bug.assigned_to = assignee
    bug.save(update_fields=["ai_solution", "category", "assigned_to"])
    if project.slack_channel_id:
        who = "unassigned"
        if assignee is not None:
            who = (f"<@{assignee.slack_user_id}>"
                   if assignee.slack_user_id
                   else assignee.username)
        slack_post(
            project.slack_channel_id,
            f":bug: New {category} bug in *{project.name}*: {bug.title}\n"
            f"Assigned to: {who}\n"
            f"AI solution:\n{solution[:1500]}")
    return bug


@csrf_exempt
def slack_events(request):
    """Slack sends every channel message here.
    URL to paste in the Slack app:
    https://devdesk-ai-1.onrender.com/api/slack/events/"""
    if request.method != "POST":
        return JsonResponse({"error": "POST needed"}, status=405)
    if not _slack_signature_ok(request):
        return JsonResponse({"error": "bad signature"}, status=403)
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"error": "bad json"}, status=400)
    # Slack first checks the URL with a challenge - answer it.
    if data.get("type") == "url_verification":
        return JsonResponse({"challenge": data.get("challenge", "")})
    event = data.get("event") or {}
    if event.get("type") != "message" or event.get("bot_id") \
            or event.get("subtype"):
        return JsonResponse({"ok": True})
    text = (event.get("text") or "").strip()
    channel = event.get("channel") or ""
    if not text or not any(w in text.lower() for w in BUG_WORDS):
        return JsonResponse({"ok": True})
    from .models import Project
    project = Project.objects.filter(slack_channel_id=channel).first()
    if project is None:
        return JsonResponse({"ok": True, "note": "channel not mapped"})
    # Answer Slack at once (it waits only ~3 seconds) and do the
    # slow AI work in a background thread.
    def _work():
        from django.db import connection
        try:
            create_bug_from_text(
                project, text.splitlines()[0][:255], text,
                source="Slack",
                external_id=f"slack:{channel}:{event.get('ts', '')}")
        except Exception:
            pass
        finally:
            connection.close()
    threading.Thread(target=_work, daemon=True).start()
    return JsonResponse({"ok": True})


# ------------------------------------------------------------
# GitHub webhook
# ------------------------------------------------------------

def _github_signature_ok(request):
    secret = _env("GITHUB_WEBHOOK_SECRET")
    if not secret:
        return True  # not set up yet - accept, but set it in Render
    sig = request.headers.get("X-Hub-Signature-256", "")
    mine = "sha256=" + hmac.new(secret.encode(), request.body,
                                hashlib.sha256).hexdigest()
    return hmac.compare_digest(mine, sig)


@csrf_exempt
def github_webhook(request):
    """GitHub sends push / issue events here.
    URL to paste in the repo webhook:
    https://devdesk-ai-1.onrender.com/api/github/webhook/"""
    if request.method != "POST":
        return JsonResponse({"error": "POST needed"}, status=405)
    if not _github_signature_ok(request):
        return JsonResponse({"error": "bad signature"}, status=403)
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"error": "bad json"}, status=400)
    event = request.headers.get("X-GitHub-Event", "")
    repo_name = ((data.get("repository") or {}).get("full_name") or "")
    from .models import Project
    project = Project.objects.filter(
        github_repo__iexact=repo_name).first()
    if project is None:
        return JsonResponse({"ok": True, "note": "repo not mapped"})
    if event == "push":
        for c in data.get("commits") or []:
            when = parse_datetime(c.get("timestamp") or "") \
                or timezone.now()
            if timezone.is_naive(when):
                when = timezone.make_aware(when, timezone.utc)
            _save_commit(
                project, c.get("id", ""), c.get("message", ""),
                ((c.get("author") or {}).get("username") or ""),
                when, c.get("url", ""),
                files_changed=len(c.get("added") or [])
                + len(c.get("modified") or [])
                + len(c.get("removed") or []))
    elif event == "issues" and data.get("action") == "opened":
        issue = data.get("issue") or {}
        create_bug_from_text(
            project, issue.get("title", "GitHub issue"),
            issue.get("body") or "", source="GitHub",
            external_id=f"github:{repo_name}#{issue.get('number')}")
    return JsonResponse({"ok": True})


# ------------------------------------------------------------
# Tracker numbers
# ------------------------------------------------------------

def _period_starts():
    now = timezone.localtime()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    return today, week, month


def member_contribution(project, user):
    """Today / weekly / monthly work of ONE member in ONE project."""
    from .models import Bug, CommitActivity, Task

    today, week, month = _period_starts()
    commits = CommitActivity.objects.filter(project=project).filter(
        Q(user=user) | Q(github_username__iexact=user.github_username)
        if user.github_username else Q(user=user))

    def pack(since):
        qs = commits.filter(committed_at__gte=since)
        agg = qs.aggregate(n=Count("id"), add=Sum("additions"),
                           dele=Sum("deletions"))
        return {
            "commits": agg["n"] or 0,
            "lines": (agg["add"] or 0) + (agg["dele"] or 0),
            "hours": estimate_hours(
                list(qs.values_list("committed_at", flat=True))),
        }

    return {
        "user": user,
        "today": pack(today),
        "week": pack(week),
        "month": pack(month),
        "tasks_done": Task.objects.filter(
            project=project, assigned_to=user, status="Done").count(),
        "tasks_left": Task.objects.filter(
            project=project, assigned_to=user)
            .exclude(status="Done").count(),
        "bugs_fixed": Bug.objects.filter(
            project=project, assigned_to=user,
            status__in=["Fixed", "Closed"]).count(),
        "bugs_open": Bug.objects.filter(
            project=project, assigned_to=user)
            .exclude(status__in=["Fixed", "Closed"]).count(),
    }


# ------------------------------------------------------------
# Pages
# ------------------------------------------------------------

@login_required(login_url=LOGIN_PAGE)
def panel_project_detail(request, project_id):
    """Project-wise dashboard. Open Project A -> only A's data.
    Open Project B -> only B's data. Nothing mixes."""
    from django.contrib.auth import get_user_model
    from .models import Bug, Meeting, Project, ProjectMember, Task

    project = get_object_or_404(Project, id=project_id)
    message = ""
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "add_member":
            uid = request.POST.get("user", "")
            if uid:
                ProjectMember.objects.update_or_create(
                    project=project, user_id=int(uid),
                    defaults={"skill": request.POST.get(
                        "skill", "Other")})
        elif action == "add_meeting":
            when = parse_datetime(request.POST.get("scheduled_at", ""))
            title = request.POST.get("title", "").strip()
            if title and when:
                if timezone.is_naive(when):
                    when = timezone.make_aware(
                        when, timezone.get_current_timezone())
                Meeting.objects.create(
                    project=project, title=title, scheduled_at=when,
                    link=request.POST.get("link", "").strip())
        elif action == "add_task":
            title = request.POST.get("title", "").strip()
            if title:
                uid = request.POST.get("assigned_to", "")
                due = request.POST.get("due_date", "") or None
                Task.objects.create(
                    title=title, project=project,
                    assigned_to_id=int(uid) if uid else None,
                    period=request.POST.get("period", "General"),
                    due_date=due, status="Pending")
        elif action == "save_project":
            project.goal = request.POST.get("goal", "").strip()
            project.github_repo = request.POST.get(
                "github_repo", "").strip().strip("/")
            project.slack_channel_id = request.POST.get(
                "slack_channel_id", "").strip()
            project.deadline = request.POST.get("deadline", "") or None
            project.save()
        elif action == "sync_github":
            count, error = sync_github_commits(project)
            message = error or f"GitHub sync done. New commits: {count}"
        if action != "sync_github":
            return redirect(f"/api/panel/project/{project.id}/")

    # If a bug's AI solution was interrupted (free server
    # restart), finish it in the background when the project
    # page is opened.
    if request.method == "GET":
        pending = Bug.objects.filter(
            project=project,
            ai_solution__icontains="being prepared")[:3]
        for b in pending:
            with _RESUME_LOCK:
                if b.id in _RESUMING:
                    continue
                _RESUMING.add(b.id)
            def _resume(bug=b):
                from django.db import connection
                try:
                    create_bug_from_text(
                        project, bug.title, bug.description,
                        source=bug.source or "Slack",
                        external_id=bug.external_id)
                except Exception:
                    pass
                finally:
                    with _RESUME_LOCK:
                        _RESUMING.discard(bug.id)
                    connection.close()
            threading.Thread(target=_resume, daemon=True).start()

    today, week, month = _period_starts()
    members = ProjectMember.objects.filter(project=project) \
        .select_related("user")
    contributions = []
    for m in members:
        row = member_contribution(project, m.user)
        row["skill"] = m.skill
        contributions.append(row)

    tasks = Task.objects.filter(project=project) \
        .select_related("assigned_to").order_by("-id")
    total_tasks = tasks.count()
    done_tasks = tasks.filter(status="Done").count()
    context = {
        "project": project,
        "message": message,
        "members": members,
        "contributions": contributions,
        "users": get_user_model().objects.filter(is_active=True)
                 .order_by("username"),
        "skills": get_user_model().SKILL_CHOICES,
        "goal_left": tasks.exclude(status="Done")[:20],
        "progress": int(done_tasks * 100 / total_tasks)
                    if total_tasks else 0,
        "done_tasks": done_tasks,
        "total_tasks": total_tasks,
        "daily_left": tasks.filter(
            Q(period="Daily") | Q(due_date=today.date()))
            .exclude(status="Done"),
        "weekly_left": tasks.filter(period="Weekly")
                       .exclude(status="Done"),
        "open_bugs": Bug.objects.filter(project=project)
                     .exclude(status__in=["Fixed", "Closed"])
                     .select_related("assigned_to")
                     .order_by("-id")[:20],
        "next_meeting": Meeting.objects.filter(
            project=project, scheduled_at__gte=timezone.now())
            .order_by("scheduled_at").first(),
        "meetings": Meeting.objects.filter(project=project)
                    .order_by("scheduled_at")[:10],
        "recent_commits": project.commits.select_related("user")[:15],
    }
    return render(request, "panel_project_detail.html", context)


@login_required(login_url=LOGIN_PAGE)
def panel_tracker(request):
    """Every member, every project: today / weekly / monthly."""
    from .models import Project

    rows = []
    for project in Project.objects.order_by("name"):
        for m in project.members.select_related("user"):
            row = member_contribution(project, m.user)
            row["project"] = project
            row["skill"] = m.skill
            rows.append(row)
    return render(request, "panel_tracker.html", {"rows": rows})
