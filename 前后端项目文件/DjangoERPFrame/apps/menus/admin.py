"""Django admin（内部运维用）。

注意：**系统内置顶栏 / 系统菜单是代码资产**，业务接口层对它们的写操作一律 403
（`services._assert_custom` / `update_topbar` / `replace_topbar_items`）。
如果 admin 不加同样的限制，就存在一条绕过路径：在 admin 里把某个系统顶栏的
「导航项」内联全部删掉，顶栏就变成**空壳**——前端 `AppTopbar` 的
`v-if="topbar && topbar.items.length"` 直接不渲染，页面上整条顶栏消失，
而数据库里一切"正常"（曾因此排查过一次「顶栏突然不见」）。

所以这里对 `is_system` 的顶栏做三重只读：字段只读、不渲染导航项内联、禁止删除。
要改系统顶栏请改 `apps/menus/seed_data.py` 再跑 `python manage.py seed_menus`。
"""
from django.contrib import admin

from apps.menus.models import Menu, TopBar, TopBarItem


class TopBarItemInline(admin.TabularInline):
    model = TopBarItem
    extra = 0


@admin.register(TopBar)
class TopBarAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "is_system", "sort", "items_count")
    list_filter = ("is_system",)
    search_fields = ("name", "code")
    inlines = [TopBarItemInline]

    @admin.display(description="导航项数")
    def items_count(self, obj: TopBar) -> int:
        return obj.items.count()

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.is_system:
            return [field.name for field in obj._meta.fields]
        return super().get_readonly_fields(request, obj)

    def get_inline_instances(self, request, obj=None):
        # 系统顶栏不显示导航项内联：这是唯一能绕过接口 403 把导航项清空的地方
        if obj is not None and obj.is_system:
            return []
        return super().get_inline_instances(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.is_system:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Menu)
class MenuAdmin(admin.ModelAdmin):
    list_display = ("name", "path", "menu_type", "parent", "level", "topbar", "enabled", "sort")
    list_filter = ("menu_type", "enabled", "visible", "level")
    search_fields = ("name", "path")
