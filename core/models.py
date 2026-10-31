from django.db import models
from django.contrib.auth.models import AbstractUser

class User(AbstractUser):
    ROLE_CHOICES = (
        ('Admin', 'Admin'),
        ('Manager', 'Manager'),
        ('Developer', 'Developer'),
        ('QA', 'QA Engineer'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='Developer')

class Project(models.Model):
    name = models.CharField(max_length=200)
    client_name = models.CharField(max_length=200)
    status = models.CharField(max_length=50, default='Active')

    def __str__(self):
        return self.name

class Task(models.Model):
    title = models.CharField(max_length=255)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    assigned_to = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=50, default='Pending')

class Bug(models.Model):
    title = models.CharField(max_length=255)
    description = models.TextField()
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    reported_by = models.ForeignKey(User, related_name='reported_bugs', on_delete=models.CASCADE)
    assigned_to = models.ForeignKey(User, related_name='assigned_bugs', on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=50, default='Open')

class Document(models.Model):
    file_name = models.CharField(max_length=255)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    file = models.FileField(upload_to='project_docs/')
    uploaded_at = models.DateTimeField(auto_now_add=True)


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
