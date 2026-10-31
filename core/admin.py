from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User, Project, Task, Bug, Document, Employee


class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("Role", {"fields": ("role",)}),
    )
    list_display = ("username", "first_name", "role", "is_staff", "is_active")


admin.site.register(User, CustomUserAdmin)
admin.site.register(Project)
admin.site.register(Task)
admin.site.register(Bug)
admin.site.register(Document)


class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("name", "employee_id", "role", "account_created")
    search_fields = ("name", "employee_id")


admin.site.register(Employee, EmployeeAdmin)
