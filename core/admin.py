from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from .models import (User, Project, Task, Bug, Document, Employee,
                     ProjectMember, Meeting, CommitActivity)


# ============================================================
# OWNER PROTECTION (added by Tanbin AI)
# 1) People management (Users + the Employee list) is visible
#    and usable ONLY by the owner (the superuser account).
#    Ordinary employees never even reach the admin panel -
#    their accounts are created without staff rights.
# 2) The owner's own account can NEVER be deleted or switched
#    off from inside the panel - not by an employee, not by
#    anyone, not even by the owner by mistake. The only way
#    back in is the server command that created it.
# ============================================================

class OwnerOnlyMixin:
    """People sections are OWNER-ONLY: every permission in
    this section requires the superuser (owner) account."""

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


class CustomUserAdmin(OwnerOnlyMixin, UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("Role", {"fields": ("role", "skill", "github_username",
                             "slack_user_id")}),
    )
    list_display = ("username", "first_name", "role", "skill",
                    "github_username", "is_staff", "is_active")

    def has_delete_permission(self, request, obj=None):
        # Only the owner may delete accounts at all...
        if not request.user.is_superuser:
            return False
        # ...and an owner (superuser) account can never be deleted.
        if obj is not None and obj.is_superuser:
            return False
        return True

    def delete_model(self, request, obj):
        if obj.is_superuser:
            raise PermissionDenied("The owner account cannot be removed.")
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        if queryset.filter(is_superuser=True).exists():
            raise PermissionDenied("The owner account cannot be removed.")
        super().delete_queryset(request, queryset)

    def save_model(self, request, obj, form, change):
        # The owner account can never be switched off (is_active
        # unticked) from the panel - that would lock the owner out.
        if obj.is_superuser and not obj.is_active:
            obj.is_active = True
        super().save_model(request, obj, form, change)


admin.site.register(User, CustomUserAdmin)
admin.site.register(Project)
admin.site.register(Task)
admin.site.register(Bug)
admin.site.register(Document)
admin.site.register(ProjectMember)
admin.site.register(Meeting)
admin.site.register(CommitActivity)


class EmployeeAdmin(OwnerOnlyMixin, admin.ModelAdmin):
    list_display = ("name", "employee_id", "role", "account_created")
    search_fields = ("name", "employee_id")


admin.site.register(Employee, EmployeeAdmin)
