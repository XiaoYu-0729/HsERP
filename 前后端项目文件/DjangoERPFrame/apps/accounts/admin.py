from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "nickname", "enterprise_id", "role", "is_active", "date_joined")
    list_filter = ("role", "is_active", "enterprise_id")
    search_fields = ("username", "nickname", "phone", "enterprise_id")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("扩展信息", {"fields": ("nickname", "enterprise_id", "phone", "role", "last_login_ip")}),
    )
