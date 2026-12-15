# ============================================================
# DevDesk AI - core/urls.py (FULL FILE)
# Replace the WHOLE core/urls.py with this file.
# Automation update: project page, tracker, Slack + GitHub
# webhook URLs added. Old URLs are all still here.
# ============================================================

from django.contrib.auth import views as auth_views
from django.urls import path
from .views import (dashboard, project_list, bug_list, ask_ai,
                    transcribe_voice, employee_register,
                    panel_home, panel_projects, panel_bugs,
                    panel_documents)
from .automation import (panel_project_detail, panel_tracker,
                         slack_events, github_webhook)

urlpatterns = [
    path('projects/', project_list, name='project_list'),
    path('bugs/', bug_list, name='bug_list'),
    path('ask-ai/', ask_ai, name='ask_ai'),
    path('transcribe/', transcribe_voice, name='transcribe_voice'),
    path('login/', auth_views.LoginView.as_view(
        template_name='login.html'), name='login'),
    path('register/', employee_register, name='employee_register'),
    path('panel/', panel_home, name='panel_home'),
    path('panel/projects/', panel_projects, name='panel_projects'),
    # --- Automation update ---
    path('panel/project/<int:project_id>/', panel_project_detail,
         name='panel_project_detail'),
    path('panel/tracker/', panel_tracker, name='panel_tracker'),
    path('slack/events/', slack_events, name='slack_events'),
    path('github/webhook/', github_webhook, name='github_webhook'),
    # --- old panel pages ---
    path('panel/bugs/', panel_bugs, name='panel_bugs'),
    path('panel/documents/', panel_documents, name='panel_documents'),
]
