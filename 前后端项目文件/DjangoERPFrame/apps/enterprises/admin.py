from django.contrib import admin

from apps.enterprises.models import Enterprise


@admin.register(Enterprise)
class EnterpriseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "legal_person", "is_main_flag", "created_at")
    search_fields = ("code", "name", "english_name")
    # 原表 FHeader 用 '1'/'0' 存是否主机构，所以这里按原始列过滤
    list_filter = ("is_main_flag",)
    ordering = ("code",)
