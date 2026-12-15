# ============================================================
# DevDesk AI - core/models.py (FULL FILE)
# Replace the WHOLE core/models.py with this file.
# Automation update (15 Dec 2026): project-wise dashboard,
# GitHub tracker, Slack bug intake, AI auto-assign.
# All new fields are optional, so old data stays safe.
# ============================================================

from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    ROLE_CHOICES = (
        ('Admin', 'Admin'),
        ('Manager', 'Manager'),
        ('Developer', 'Developer'),
        ('QA', 'QA Engineer'),
    )
    SKILL_CHOICES = (
        ('Frontend', 'Frontend Developer'),
        ('Backend', 'Backend Developer'),
        ('Full Stack', 'Full Stack Developer'),
        ('QA', 'QA Engineer'),
        ('DevOps', 'DevOps'),
        ('Designer', 'Designer'),
        ('Manager', 'Manager'),
        ('Other', 'Other'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES,
                            default='Developer')
    # Which kind of work this person gets auto-assigned.
    # Example: a frontend bug goes to a Frontend person.
    skill = models.CharField(max_length=20, choices=SKILL_CHOICES,
                             default='Other')
    # Used to match GitHub commits and Slack messages to this person.
    github_username = models.CharField(max_length=100, blank=True, default='')
    slack_user_id = models.CharField(max_length=50, blank=True, default='')


class Project(models.Model):
    name = models.CharField(max_length=200)
    client_name = models.CharField(max_length=200, blank=True, default='')
    status = models.CharField(max_length=50, default='Active')
    # --- Automation update ---
    goal = models.TextField(blank=True, default='')
    deadline = models.DateField(null=True, blank=True)
    # Example: "company/project-repo"  (owner/repo, no full link)
    github_repo = models.CharField(max_length=200, blank=True, default='')
    # The Slack channel where this project's bugs/tasks arrive.
    slack_channel_id = models.CharField(max_length=50, blank=True, default='')

    def __str__(self):
        return self.name


class ProjectMember(models.Model):
    """Who works on which project, and in what skill.
    Project A members and Project B members stay separate."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE,
                                related_name='members')
    user = models.ForeignKey(User, on_delete=models.CASCADE,
                             related_name='project_memberships')
    skill = models.CharField(max_length=20, choices=User.SKILL_CHOICES,
                             default='Other')

    class Meta:
        unique_together = ('project', 'user')

    def __str__(self):
        return f"{self.user.username} -> {self.project.name} ({self.skill})"


class Task(models.Model):
    PERIOD_CHOICES = (
        ('Daily', 'Daily'),
        ('Weekly', 'Weekly'),
        ('Monthly', 'Monthly'),
        ('General', 'General'),
    )
    SOURCE_CHOICES = (
        ('Manual', 'Manual'),
        ('Slack', 'Slack'),
        ('GitHub', 'GitHub'),
    )
    title = models.CharField(max_length=255)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    assigned_to = models.ForeignKey(User, on_delete=models.SET_NULL,
                                    null=True, blank=True)
    status = models.CharField(max_length=50, default='Pending')
    # --- Automation update ---
    period = models.CharField(max_length=20, choices=PERIOD_CHOICES,
                              default='General')
    due_date = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES,
                              default='Manual')
    created_at = models.DateTimeField(null=True, blank=True, auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.title


class Bug(models.Model):
    CATEGORY_CHOICES = (
        ('Frontend', 'Frontend'),
        ('Backend', 'Backend'),
        ('QA', 'QA'),
        ('DevOps', 'DevOps'),
        ('Designer', 'Design'),
        ('Other', 'Other'),
    )
    SOURCE_CHOICES = (
        ('Manual', 'Manual'),
        ('Slack', 'Slack'),
        ('GitHub', 'GitHub'),
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default='')
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    reported_by = models.ForeignKey(User, related_name='reported_bugs',
                                    on_delete=models.SET_NULL,
                                    null=True, blank=True)
    assigned_to = models.ForeignKey(User, related_name='assigned_bugs',
                                    on_delete=models.SET_NULL,
                                    null=True, blank=True)
    status = models.CharField(max_length=50, default='Open')
    # --- Automation update ---
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES,
                                default='Other')
    ai_solution = models.TextField(blank=True, default='')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES,
                              default='Manual')
    # Slack message id / GitHub issue link - stops duplicates.
    external_id = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(null=True, blank=True, auto_now_add=True)

    def __str__(self):
        return self.title


class Document(models.Model):
    file_name = models.CharField(max_length=255)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    file = models.FileField(upload_to='project_docs/')
    uploaded_at = models.DateTimeField(auto_now_add=True)


class Meeting(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE,
                                related_name='meetings')
    title = models.CharField(max_length=255)
    scheduled_at = models.DateTimeField()
    link = models.URLField(blank=True, default='')

    class Meta:
        ordering = ['scheduled_at']

    def __str__(self):
        return f"{self.project.name}: {self.title}"


class CommitActivity(models.Model):
    """One GitHub commit, saved by the automation.
    The today / weekly / monthly tracker is built from these."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE,
                                related_name='commits')
    user = models.ForeignKey(User, on_delete=models.SET_NULL,
                             null=True, blank=True,
                             related_name='commits')
    github_username = models.CharField(max_length=100, blank=True, default='')
    sha = models.CharField(max_length=64)
    message = models.CharField(max_length=500, blank=True, default='')
    additions = models.IntegerField(default=0)
    deletions = models.IntegerField(default=0)
    files_changed = models.IntegerField(default=0)
    url = models.URLField(blank=True, default='')
    committed_at = models.DateTimeField()

    class Meta:
        unique_together = ('project', 'sha')
        ordering = ['-committed_at']

    def __str__(self):
        return f"{self.github_username}: {self.message[:60]}"


class Employee(models.Model):
    """The company roster: the owner adds each staff member here
    (name + office ID + role) BEFORE they register. Only a person
    on this list can open a DevDesk account, and only once."""
    name = models.CharField(max_length=200)
    employee_id = models.CharField(max_length=50, unique=True)
    role = models.CharField(max_length=20, choices=User.ROLE_CHOICES,
                            default='Developer')
    account_created = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.name} ({self.employee_id})"
