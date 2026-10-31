from django.contrib.auth import views as auth_views
from django.urls import path
from .views import (dashboard, project_list, bug_list, ask_ai,
                    transcribe_voice, employee_register,
                    panel_home, panel_projects, panel_bugs,
                    panel_documents)

urlpatterns = [
    path('projects/', project_list, name='project_list'),
    path('bugs/', bug_list, name='bug_list'),
    path('ask-ai/', ask_ai, name='ask_ai'),
    path('transcribe/', transcribe_voice, name='transcribe_voice'),
    # Login page - only people with an account (given by the owner)
    # can enter. Uses the login.html template.
    path('login/', auth_views.LoginView.as_view(template_name='login.html'),
         name='login'),
    # Account opening page - only for people on the company roster
    # (Employee list in admin). Everyone else is turned away.
    path('register/', employee_register, name='employee_register'),
    # Management panel - overview, projects & tasks, bugs, documents.
    path('panel/', panel_home, name='panel_home'),
    path('panel/projects/', panel_projects, name='panel_projects'),
    path('panel/bugs/', panel_bugs, name='panel_bugs'),
    path('panel/documents/', panel_documents, name='panel_documents'),
]
