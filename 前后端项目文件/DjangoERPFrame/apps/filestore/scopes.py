"""文件作用域：把「文件管理页面」映射到企业目录下的管理根目录。

一个作用域由**页面路径**标识（菜单 / 顶栏项的 `path`，**纯路径、不带 `?` 查询串**）：

| 页面 | 类型 | 磁盘位置 |
|---|---|---|
| `/files/personal`（个人文件） | 个人 | `ent-<企业密文>/<uuid>/u-<用户密文>`（每个用户一个子目录） |
| 其它文件管理页（`/files/hr`、`/test` 等，企业自建） | 企业 | `ent-<企业密文>/<uuid>` |

**如何判定一个页面是文件管理页**：菜单的 `component` 或顶栏项的 `view_component`
等于 ``FILE_MANAGE_COMPONENT``（`file-manage`），与路径写法无关 —— 自定义路径
（如 `/test`）同样是文件页，保存菜单/顶栏时就会为它建独立的管理根目录。
**没有任何路径兜底**：视图标识为空时，即使路径以 `/files` 开头也不按文件页处理。

**为什么 UUID 目录要落库**：目录名只生成一次，之后必须复用（见 `models.FileScope`）。
**为什么个人文件还要再拆一层**：同一个企业里所有人的个人文件都放在同一个 UUID 容器下，
按 `u-<用户 id|用户名 的密文>` 分目录，既能一眼看出归属企业，又不会把用户名写进路径。
"""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from apps.filestore import directories
from apps.filestore.models import KIND_ENTERPRISE, KIND_PERSONAL, FileScope, PersonalFileRoot

logger = logging.getLogger(__name__)

#: 文件管理页的前端视图标识（menus.Menu.component / menus.TopBarItem.component）
FILE_MANAGE_COMPONENT = "file-manage"

#: 个人文件页的**唯一**规范路径（系统菜单「个人文件」的 path，权限锁定路径同口径）。
#: 路由一律是**纯路径**，不带 `?` 查询串；`/files`、`/files/personal` 等其它写法都不等价。
PERSONAL_PAGE = "/files/personal"

#: 平台超管角色标识（与 accounts / ai 同一口径，只认 role）
ROLE_SUPERUSER = "superuser"

#: 主机构标记（原表 `FHeader` 用 nvarchar 存 '1' / '0'）
MAIN_FLAG_ON = "1"

#: 主机构缺失时的兜底编号（与启动自检 `enterprises.bootstrap` 同一口径）
FALLBACK_MAIN_ENTERPRISE = "HsERP-001"

#: 页面路径长度上限（与 `T_FILE_SCOPE.path`、菜单 `path` 列一致）
MAX_PAGE_LENGTH = 255

#: 同步菜单/顶栏作用域的节流缓存：企业 → 上次扫描时间
_sync_cache: dict[str, float] = {}
_SYNC_INTERVAL = 30.0


def normalize_page(raw: str | None) -> str:
    """校验并规范化**作用域页面路径**：统一截取 ``?`` 前的路径。

    规则（与菜单 / 顶栏项的 path 规则一致）：

    * 必须以 ``/`` 开头，否则拒绝（空值、`personal`、`admin`、`hr` 等旧 scope 令牌都不合法）；
    * **``?`` 及其后参数一律丢弃**：参数是页面接口扩展用的，不参与作用域身份，
      所以 `/files/personal?tab=1` 的作用域就是 `/files/personal`；
    * 去掉末尾多余的斜杠（`/a/` → `/a`，根 `/` 除外），长度不超过 255；
    * 只有 ``PERSONAL_PAGE``（`/files/personal`）算个人文件页。
    """
    page = (raw or "").strip()
    if not page:
        raise ValueError("页面路径不能为空")
    # 参数不参与身份判定：先截掉 `?` 之后的部分
    page = page.split("?", 1)[0].strip()
    if not page:
        raise ValueError("页面路径不能为空")
    if not page.startswith("/"):
        raise ValueError("页面路径必须以 / 开头，例如 /files/personal")
    if len(page) > MAX_PAGE_LENGTH:
        raise ValueError(f"页面路径过长（超过 {MAX_PAGE_LENGTH} 字符）")
    # 规范化末尾斜杠：`/files/personal/` 与 `/files/personal` 是同一个页面
    if len(page) > 1:
        page = page.rstrip("/") or "/"
    return page


def is_file_page(component: str | None, path: str | None) -> bool:
    """判定一个菜单 / 顶栏项是否为文件管理页。

    **唯一口径**：视图标识 ``component``（顶栏项的 ``view_component``）为 `file-manage`。
    路径写法不参与判定，也不再有任何「路径以 /files 开头就算文件页」的兜底。
    """
    return (component or "").strip() == FILE_MANAGE_COMPONENT


def ensure_scope(enterprise_id: str, page: str, title: str = "") -> FileScope:
    """取（必要时创建）作用域记录。

    目录名只在这里生成一次：并发下 `get_or_create` 由唯一约束兜底，
    重复插入失败时回读已存在的那条，保证所有请求指向同一个 UUID 目录。

    企业级页面必须是**已注册的文件管理页**（存在指向它的自定义菜单 / 顶栏项），
    否则拒绝创建 —— 作用域跟着页面配置走，不允许靠手搓参数凭空开出磁盘目录。
    """
    page = normalize_page(page)
    personal = page == PERSONAL_PAGE
    if not personal and not FileScope.objects.filter(
        enterprise_id=enterprise_id, path=page
    ).exists():
        if not _page_registered(enterprise_id, page):
            raise ValueError(f"页面 {page} 未注册为文件管理页，无法使用文件管理")
    scope, created = FileScope.objects.get_or_create(
        enterprise_id=enterprise_id,
        path=page,
        defaults={
            "kind": KIND_PERSONAL if personal else KIND_ENTERPRISE,
            "title": (title or ("个人文件" if personal else page))[:32],
            "dir_name": directories.uuid_dir_name(),
        },
    )
    if created:
        logger.info("创建文件作用域：%s/%s → %s", enterprise_id, page, scope.dir_name)
    elif title and scope.title != title[:32]:
        # 菜单改名后页面标题跟着变（目录名不变）
        scope.title = title[:32]
        scope.save(update_fields=["title", "updated_at"])
    return scope


def enterprise_home(enterprise_id: str, enterprise_name: str = "", *, create: bool = True) -> Path:
    """企业根目录（`ent-<企业密文>`，本模块内仍叫「企业根目录」，页面上统一叫「根目录」）。

    ``create=False`` 只定位不创建 —— 探测别的企业有没有目录时必须用它，
    否则会给人家凭空建一个空的企业目录。
    """
    return directories.enterprise_home(enterprise_id, enterprise_name, create=create)


def scope_root(user, page: str = PERSONAL_PAGE, *, title: str = "") -> Path:
    """当前用户在该文件管理页下的管理根目录（自动创建）。

    * **个人**文件页：走 `personal_root()` —— 按用户锚定，**不随企业切换而改变**；
    * 企业级文件页：当前企业的 UUID 目录，切换企业自然换成另一家。
    """
    enterprise_id = (getattr(user, "enterprise_id", "") or "").strip()
    if not enterprise_id:
        raise ValueError("当前账号未绑定企业，无法使用文件管理")

    # 个人作用域**不碰当前企业**：容器由归属企业决定（超管固定主机构），
    # 否则超管切到 B 企业时会顺手把 B 的个人容器建出来。
    if normalize_page(page) == PERSONAL_PAGE:
        return personal_root(user)

    scope = ensure_scope(enterprise_id, page, title)
    home = enterprise_home(enterprise_id, _enterprise_name(enterprise_id))
    return directories.ensure_dir(home / scope.dir_name)


def is_platform_admin(user) -> bool:
    """平台超管：个人文件固定挂在「主机构」下，不跟着企业切换走。"""
    return (getattr(user, "role", "") or "").strip() == ROLE_SUPERUSER


def main_enterprise_code() -> str:
    """当前主机构编号（`FHeader='1'`）；查不到时回落到启动口径 `HsERP-001`。"""
    from apps.enterprises.models import Enterprise

    try:
        code = (
            Enterprise.objects.filter(is_main_flag=MAIN_FLAG_ON)
            .order_by("created_at", "code")
            .values_list("code", flat=True)
            .first()
        )
    except Exception:  # noqa: BLE001 - 企业表异常不该让个人文件不可用
        logger.warning("读取主机构失败，回落到 %s", FALLBACK_MAIN_ENTERPRISE, exc_info=True)
        code = None
    return (code or FALLBACK_MAIN_ENTERPRISE or "").strip()


def personal_owner_enterprise(user) -> str:
    """个人目录归属企业：**超管固定主机构**，其他用户跟着自己所属企业。"""
    if is_platform_admin(user):
        return main_enterprise_code()
    return (getattr(user, "enterprise_id", "") or "").strip()


def personal_root(user, *, scope: FileScope | None = None) -> Path:
    """用户的个人文件根目录（绑定用户；超管绑定主机构）。

    规则：

    * **超管**：固定落在主机构（`FHeader='1'`，缺省 `HsERP-001`）的个人容器下；
      切换企业后**不会**在新企业里再建一个目录，页面继续读同一个目录；
    * **普通用户**：落在自己所属企业的个人容器下，建号时即建好；
    * 每个用户只允许一个目录（`T_FILE_PERSONAL.USER_ID` 唯一约束兜底）。

    ``scope`` 参数保留是为了兼容调用方签名：个人目录的容器由**归属企业**决定，
    不能用「当前企业」的 scope，否则超管切企业就会换目录。
    """
    owner = personal_owner_enterprise(user)
    if not owner:
        raise ValueError("当前账号未绑定企业，无法使用文件管理")

    user_id = str(getattr(user, "id", "") or "").strip()
    row = PersonalFileRoot.objects.filter(user_id=user_id).first() if user_id else None
    if row is not None:
        # **读路径只读**：已有绑定就照用（目录不存在则补建），不迁移、不删目录、不改记录。
        # 绑定的同步只发生在两个明确时机：服务启动自检、企业主机构切换。
        path = (
            enterprise_home(row.enterprise_code, _enterprise_name(row.enterprise_code))
            / row.container
            / row.dir_name
        )
        return directories.ensure_dir(path)
    return ensure_personal_root_for(user, owner)


def ensure_personal_root_for(user, owner_enterprise: str) -> Path:
    """把用户的个人目录**落到指定企业**下（幂等），返回目录路径。

    三种情况：

    1. 锚点已在目标企业 → 直接复用（不新建）；
    2. 锚点在别的企业（主机构切换）→ 迁移：新企业建目录 → **复制文件** → 更新锚点 → 删除旧目录；
    3. 没有锚点 → 先在目标企业里找同名 `u-<密文>`（历史目录），找不到才新建并写锚点。
    """
    user_id = str(getattr(user, "id", "") or "").strip()
    if not user_id:
        raise ValueError("用户 id 为空，无法定位个人目录")
    owner = (owner_enterprise or "").strip()
    if not owner:
        raise ValueError("个人文件缺少归属企业，无法定位目录")

    dir_name = directories.user_fingerprint(user_id, getattr(user, "username", ""))
    row = PersonalFileRoot.objects.filter(user_id=user_id).first()

    if row is not None and (row.enterprise_code or "").strip() == owner:
        path = enterprise_home(owner, _enterprise_name(owner)) / row.container / row.dir_name
        return directories.ensure_dir(path)

    if row is not None:
        return _migrate_personal_root(user, row, owner, dir_name)

    # 没有锚点：只在**归属企业**里找同名历史目录（绝不跨企业认领，避免把别家的目录绑过来）
    adopted = _find_existing_personal_dir(dir_name, only_enterprise=owner)
    if adopted is not None:
        enterprise_code, container, path = adopted
        _remember_personal_root(user_id, enterprise_code, container, dir_name)
        logger.info("沿用既有个人文件目录：%s → %s", user_id, path)
        return path

    scope = ensure_scope(owner, PERSONAL_PAGE)
    path = directories.ensure_dir(
        enterprise_home(owner, _enterprise_name(owner)) / scope.dir_name / dir_name
    )
    _remember_personal_root(user_id, owner, scope.dir_name, dir_name)
    logger.info("绑定个人文件目录：%s → %s（企业 %s）", user_id, path, owner)
    return path


def _migrate_personal_root(user, row: PersonalFileRoot, owner: str, dir_name: str) -> Path:
    """换绑（主机构切换）：**把原目录内容复制到新锚点**，再更新绑定并清掉旧目录。

    与旧行为（删旧建空）的差别：文件跟着人走，切主机构后原个人文件仍可访问。

    安全与失败处理：

    * 复制用 ``copytree(dirs_exist_ok=True)``，支持新目录里已有部分内容（重试/并发）；
    * 复制失败**不更新锚点、不删旧目录**，直接抛错让本次请求失败，避免出现「一半在新、一半在旧」；
    * 删除旧目录仍走 `_delete_bound_dir` 的三重防护（根内、`u-` 前缀、与锚点一致）。

    绑定关系用一条 ``UPDATE ... WHERE USER_ID`` 落到**同一行**上；只有从未绑定过才 INSERT。
    """
    user_id = str(getattr(user, "id", "") or row.user_id)
    scope = ensure_scope(owner, PERSONAL_PAGE)
    new_path = directories.ensure_dir(
        enterprise_home(owner, _enterprise_name(owner)) / scope.dir_name / dir_name
    )

    old_code = (row.enterprise_code or "").strip()
    old_path = None
    if old_code and old_code != owner:
        old_path = _resolve_bound_dir(old_code, row.container, row.dir_name)
        if old_path is not None and old_path.resolve() != new_path.resolve():
            # 先复制：失败则保持原状（不更新锚点、不删旧目录）
            try:
                shutil.copytree(old_path, new_path, dirs_exist_ok=True)
            except OSError as exc:
                logger.error("个人文件迁移复制失败（%s → %s）：%s", old_path, new_path, exc)
                raise RuntimeError("个人文件迁移失败：复制文件时出错，请检查磁盘空间或文件占用") from exc
            _delete_bound_dir(old_path)

    # 换绑 = 更新现有记录；返回受影响行数，0 表示这条锚点已不存在（不该发生）
    updated = PersonalFileRoot.objects.filter(user_id=user_id).update(
        enterprise_code=owner, container=scope.dir_name, dir_name=dir_name,
    )
    if not updated:
        logger.warning("换绑时锚点已不存在，重新建立：%s", user_id)
        PersonalFileRoot.objects.create(
            user_id=user_id, enterprise_code=owner, container=scope.dir_name, dir_name=dir_name,
        )
    logger.info("个人文件换绑：%s → %s/%s/%s", user_id, owner, scope.dir_name, dir_name)
    return new_path


def _resolve_bound_dir(enterprise_code: str, container: str, dir_name: str) -> Path | None:
    """把锚点还原成磁盘路径；不存在或越界都返回 None（调用方据此跳过删除）。"""
    code = (enterprise_code or "").strip()
    container = (container or "").strip()
    dir_name = (dir_name or "").strip()
    if not code or not container or not dir_name:
        return None
    try:
        home = enterprise_home(code, _enterprise_name(code), create=False)
    except (OSError, ValueError):
        return None
    if not home.is_dir():
        return None
    candidate = home / container / dir_name
    if not candidate.is_dir():
        return None
    return candidate


def _delete_bound_dir(path: Path) -> bool:
    """删除「原个人文件根目录」整棵树（只删用户目录，容器与其它用户目录不动）。"""
    root = directories.root().resolve()
    try:
        resolved = path.resolve()
    except OSError:
        return False
    # 三重防护：在存储根内、目录名是 u- 前缀、父级是 UUID 容器
    if root not in resolved.parents:
        logger.warning("拒绝删除存储根之外的目录：%s", resolved)
        return False
    if not resolved.name.startswith(directories.USER_PREFIX):
        logger.warning("拒绝删除非用户目录：%s", resolved)
        return False
    if len(resolved.parent.name) != directories.FINGERPRINT_LEN:
        logger.warning("拒绝删除：父级不是 UUID 容器：%s", resolved)
        return False
    try:
        shutil.rmtree(resolved)
    except OSError:
        logger.warning("删除原个人文件目录失败：%s", resolved, exc_info=True)
        return False
    logger.info("已删除原个人文件根目录：%s", resolved)
    return True


def purge_personal_root(user) -> dict:
    """删除用户的**个人文件根目录与锚点记录**（删号时调用；失败只记日志，不阻断）。

    与「创建」相反：创建是业务前置条件（失败要阻断建号），删除**不允许**阻断删号 ——
    文件被占用 / 目录只读时账号照删，只留一条 warning，由运维按日志清理；
    重建同名账号时会生成新的锚点与新目录（fingerprint 含用户 id，不会复用旧目录）。

    顺序：按锚点定位目录 → 删整棵树（三重防护见 ``_delete_bound_dir``）→ 删锚点行。
    锚点行无论目录是否删成功都会删掉：账号已经不存在，留着就是一条悬空记录。

    返回 ``{"path": 定位到的目录, "removed": 目录是否真的删掉, "anchors": 删掉的锚点行数}``。
    """
    from django.db import connection  # 局部导入：本模块只在删号链路用到游标

    user_id = str(getattr(user, "id", "") or "").strip()
    if not user_id:
        return {"path": "", "removed": False, "anchors": 0}

    removed = False
    removed_path = ""
    for row in PersonalFileRoot.objects.filter(user_id=user_id):
        path = _resolve_bound_dir(row.enterprise_code, row.container, row.dir_name)
        if path is None:
            continue
        removed_path = str(path)
        removed = _delete_bound_dir(path) or removed

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM T_FILE_PERSONAL WHERE USER_ID = %s", [user_id])
        anchors = cursor.rowcount

    if anchors:
        logger.info("清理个人文件锚点：%s（%s 行，目录%s）",
                    user_id, anchors, "已删" if removed else "未删/不存在")
    elif removed_path:
        logger.info("个人文件目录已清理（无锚点记录）：%s", removed_path)
    return {"path": removed_path, "removed": removed, "anchors": anchors}


def migrate_superadmin_personal_roots(new_main_code: str) -> list[str]:
    """主机构切换后调用：把所有**平台超管**的个人目录迁到新主机构下。

    返回迁移后的目录路径；单个失败只记日志，不影响主机构本身的切换。
    """
    from apps.accounts.models import User

    owner = (new_main_code or "").strip()
    if not owner:
        return []
    results: list[str] = []
    for user in User.objects.filter(role=ROLE_SUPERUSER).only(
        "id", "username", "role", "enterprise_id"
    ):
        try:
            results.append(str(ensure_personal_root_for(user, owner)))
        except Exception:  # noqa: BLE001 - 个人目录迁移失败不该回滚主机构设置
            logger.warning("超管个人目录迁移失败：%s", getattr(user, "username", ""), exc_info=True)
    return results


def _find_existing_personal_dir(dir_name: str, *, only_enterprise: str | None = None):
    """在个人容器里找已存在的 `u-<密文>`，返回 (企业编号, 容器 UUID, 路径)。

    ``only_enterprise`` 限定只在该企业的容器里找（超管固定主机构时用），
    避免把别家企业里的同名目录"认领"过来。

    **探测必须 `create=False`**：这里只是「看看有没有」，顺手建目录会让别的企业
    凭空多出一个空的企业目录（连 `.enterprise` 标记都写上），既脏又越权。
    """
    qs = FileScope.objects.filter(path=PERSONAL_PAGE, kind=KIND_PERSONAL).order_by("created_at")
    if only_enterprise:
        qs = qs.filter(enterprise_id=only_enterprise)
    for scope in qs:
        if not scope.enterprise_id:
            continue
        try:
            base = enterprise_home(scope.enterprise_id, _enterprise_name(scope.enterprise_id), create=False)
        except (OSError, ValueError):  # 磁盘/权限问题不该阻断建目录
            continue
        if not base.is_dir():
            continue
        candidate = base / scope.dir_name / dir_name
        if candidate.is_dir():
            return scope.enterprise_id, scope.dir_name, candidate
    return None


def _remember_personal_root(user_id: str, enterprise_code: str, container: str, dir_name: str) -> None:
    """写入/更新个人文件锚点（并发下由唯一约束兜底）。"""
    try:
        PersonalFileRoot.objects.update_or_create(
            user_id=user_id,
            defaults={"enterprise_code": enterprise_code, "container": container, "dir_name": dir_name},
        )
    except Exception:  # noqa: BLE001 - 记不下来也能继续用（下次再扫一次）
        logger.warning("记录个人文件锚点失败：%s", user_id, exc_info=True)


def _enterprise_name(code: str) -> str:
    from apps.enterprises.models import Enterprise

    try:
        return Enterprise.objects.filter(code=code).values_list("name", flat=True).first() or ""
    except Exception:  # noqa: BLE001 - 企业表异常不该让文件功能完全不可用
        logger.warning("读取企业名称失败：%s", code, exc_info=True)
        return ""


def scope_info(user, page: str = PERSONAL_PAGE) -> dict:
    """页面头部要用的信息：页面路径、标题、类型、根目录（相对存储根的展示路径）。"""
    key = normalize_page(page)
    root = scope_root(user, key)
    scope = FileScope.objects.filter(
        enterprise_id=(getattr(user, "enterprise_id", "") or ""), path=key
    ).first()
    return {
        "key": key,
        "title": (scope.title if scope else "") or ("个人文件" if key == PERSONAL_PAGE else key),
        "kind": scope.kind if scope else (KIND_PERSONAL if key == PERSONAL_PAGE else KIND_ENTERPRISE),
        # 相对存储根的路径（不含盘符）：`EnterpriseFolder/ent-…/8f14…/u-9b2c…`
        "rootPath": directories.relative_to_storage(root),
        "rootName": root.name,
    }


# ---------------------------------------------------------------------------
# 按菜单 / 顶栏项补齐作用域（任何文件管理页都要有自己的管理根目录）
# ---------------------------------------------------------------------------

def _page_registered(enterprise_id: str, page: str) -> bool:
    """该页面路径是否在本企业注册为文件管理页（存在指向它的自定义菜单 / 顶栏项）。

    * 菜单：``menu_type=custom``、属于本企业、``component == 'file-manage'``；
    * 顶栏项：自定义项（``is_system=False``、属于本企业），``view_component`` 为
      `file-manage`；为空时继承「同路径菜单」的视图标识；
    * **无路径兜底**：视图标识为空的项一律不算文件页（不再看路径前缀）；
    * **按路径部分匹配**：菜单路径允许带查询参数（`/test?tab=1`），
      而这里的 ``page`` 已由 `normalize_page` 截成纯路径，所以用
      ``path__startswith`` 粗筛后再用 `normalize_page` 精确比对，
      不能直接 ``path=page``（否则带参数的菜单永远匹配不上）。
    """
    from apps.menus.models import MENU_TYPE_CUSTOM, Menu, TopBarItem

    def _matching(model_qs):
        """过滤出「路径部分 == page」的记录，返回对应的视图标识列表。"""
        return [
            comp
            for stored, comp in model_qs.values_list("path", "component")
            if normalize_page(stored) == page
        ]

    menu_components = _matching(
        Menu.objects.filter(
            menu_type=MENU_TYPE_CUSTOM, enterprise_id=enterprise_id, path__startswith=page
        )
    )
    if any(is_file_page(comp, page) for comp in menu_components):
        return True

    # 顶栏项的 component 为空时继承同路径菜单的视图标识
    inherited = set(menu_components)
    item_components = _matching(
        TopBarItem.objects.filter(
            is_system=False, enterprise_id=enterprise_id, path__startswith=page
        )
    )
    for comp in item_components:
        effective = (comp or "").strip() or next(iter(inherited), "")
        if is_file_page(effective, page):
            return True
    return False


def sync_route_scopes(enterprise_id: str, *, force: bool = False) -> list[str]:
    """扫描本企业的文件管理页（菜单 + 顶栏项），为每个页面建好管理根目录。

    * 判定口径见 ``is_file_page``：看视图标识 `file-manage`，与路径写法无关，
      自定义路径（如 `/test`）同样会建独立作用域；
    * 侧边栏「非节点」菜单（有 path、无子项）与顶栏导航项都会算；
    * 个人文件容器（``PERSONAL_PAGE``）每次同步都会确保存在；
    * 同一企业 30 秒内只扫一次（`force=True` 可跳过），避免每次打开文件页都查两张表；
    * **建不出来就抛异常**（不再吞成 warning）：目录是文件管理的业务前置条件，
      静默失败会变成「菜单配好了、点进去 500，且没人知道为什么」。
      调用方（菜单/顶栏保存、文件页入口）据此阻断或回业务错误。
    """
    code = (enterprise_id or "").strip()
    if not code:
        return []

    now = time.monotonic()
    if not force and now - _sync_cache.get(code, 0.0) < _SYNC_INTERVAL:
        return []
    _sync_cache[code] = now

    # 存储根 / 企业父目录是所有作用域的前提：建不出来后面全是空谈
    directories.ensure_storage()

    from apps.menus.models import MENU_TYPE_CUSTOM, Menu, TopBarItem

    entries: list[tuple[str, str]] = []
    menus = Menu.objects.filter(menu_type=MENU_TYPE_CUSTOM, enterprise_id=code).exclude(path="")
    menu_components: dict[str, str] = {}
    for path, name, component in menus.values_list("path", "name", "component"):
        menu_components[path] = (component or "").strip()
        if is_file_page(component, path):
            entries.append((path, name))

    items = TopBarItem.objects.filter(is_system=False, enterprise_id=code).exclude(path="")
    for path, title, component in items.values_list("path", "title", "component"):
        # 顶栏项未填视图标识时，继承同路径菜单的 component
        effective = (component or "").strip() or menu_components.get(path, "")
        if is_file_page(effective, path):
            entries.append((path, title))

    created: list[str] = []
    failures: list[str] = []
    for raw_path, name in entries + [(PERSONAL_PAGE, "个人文件")]:
        page = normalize_page(raw_path)
        try:
            ensure_scope(code, page, name)
            scope_root_for_enterprise(code, page)
            created.append(page)
        except Exception as exc:  # noqa: BLE001 - 汇总后统一抛，避免建一半静默失败
            logger.warning("初始化文件作用域失败：%s/%s", code, page, exc_info=True)
            failures.append(f"{page}（{exc}）")
    if failures:
        raise OSError(f"文件作用域目录创建失败：{'；'.join(sorted(set(failures)))}")
    return sorted(set(created))


def scope_root_for_enterprise(enterprise_id: str, page: str) -> Path:
    """企业级作用域目录（不依赖具体用户）：个人作用域返回容器目录。"""
    scope = ensure_scope(enterprise_id, page)
    home = enterprise_home(enterprise_id, _enterprise_name(enterprise_id))
    return directories.ensure_dir(home / scope.dir_name)


# ---------------------------------------------------------------------------
# 页面配置消失后的清理（删菜单 / 删顶栏项 / 改路径）
# ---------------------------------------------------------------------------

def _live_scope_pages(enterprise_id: str, extra_pages: set[str] | None = None) -> set[str]:
    """本企业当前**仍然有效**的文件管理页路径集合（含个人文件页与调用方补充的路径）。

    「有效」= 该路径至少还有一个**真正存在的入口**：

    * 本企业的自定义菜单（`menu_type=custom`），或
    * 本企业的自定义顶栏导航项（`is_system=False`）。

    ⚠ **系统菜单（`menu_type=system`）与系统顶栏项一律不算入口**。它们由 seed 维护、
    企业不能删，算进来等于「这条路径永远有人指向」，会让被删掉的企业页面永远清不掉。
    同时顶栏项的视图标识为空时继承同路径**自定义**菜单的 component（去掉了系统菜单的干扰，
    否则一条残留顶栏项会因为系统菜单的 `file-manage` 而被误判成活页面）。

    判定口径与 ``sync_route_scopes`` 一致，但**不走 30 秒节流缓存**：
    删除动作必须看到刚刚落库的最新状态。
    """
    from apps.menus.models import MENU_TYPE_CUSTOM, Menu, TopBarItem

    pages: set[str] = {PERSONAL_PAGE}
    # 键用「路径部分」：菜单 / 顶栏项都可能带参数（`/test?tab=1`），
    # 但参数不参与身份，所以继承 component 时也按纯路径对齐
    menu_components: dict[str, str] = {}
    for path, component in Menu.objects.filter(
        menu_type=MENU_TYPE_CUSTOM, enterprise_id=enterprise_id
    ).exclude(path="").values_list("path", "component"):
        base = normalize_page(path)
        menu_components[base] = (component or "").strip()
        if is_file_page(component, base):
            pages.add(base)

    for path, component in TopBarItem.objects.filter(
        is_system=False, enterprise_id=enterprise_id
    ).exclude(path="").values_list("path", "component"):
        base = normalize_page(path)
        effective = (component or "").strip() or menu_components.get(base, "")
        if is_file_page(effective, base):
            pages.add(base)

    for page in extra_pages or set():
        if page:
            pages.add(normalize_page(page))
    return pages


def _delete_scope_dir(scope: FileScope) -> tuple[bool, str]:
    """删除某个企业级作用域对应的 UUID 目录（只删它自己那一层，企业根与其它作用域不动）。

    返回 ``(是否已不存在/已删除, 失败原因)``。**任何失败都不抛异常**：调用方只记日志，
    不阻断菜单/顶栏项的删除主流程。
    """
    if scope.kind == KIND_PERSONAL:
        # 个人文件容器里可能还有用户的 `u-*` 目录，**绝不**在这里删
        return True, ""
    try:
        home = enterprise_home(scope.enterprise_id, _enterprise_name(scope.enterprise_id), create=False)
    except (OSError, ValueError) as exc:
        return False, f"定位企业目录失败：{exc}"
    if not home.is_dir():
        return True, ""
    target = home / (scope.dir_name or "")
    if not scope.dir_name or not target.is_dir():
        # 目录本来就不在了：记录照样可以删
        return True, ""
    # 三重防护：必须位于存储根内、父级就是该企业的 ent-* 目录、名字是 32 位 UUID
    try:
        root = directories.root().resolve()
        resolved = target.resolve()
    except OSError as exc:
        return False, f"解析目录路径失败：{exc}"
    if root not in resolved.parents or resolved.parent.resolve() != home.resolve():
        return False, f"拒绝删除可疑目录（不在企业根内）：{resolved}"
    if len(resolved.name) != 32 or not all(c in "0123456789abcdef" for c in resolved.name.lower()):
        return False, f"拒绝删除可疑目录（名字不是 32 位 UUID）：{resolved}"
    try:
        shutil.rmtree(resolved)
    except OSError as exc:
        return False, f"删除目录失败（可能被占用或只读）：{resolved} → {exc}"
    return True, ""


def _purge_scope(scope: FileScope, *, reason: str) -> str | None:
    """清掉**一条**作用域：先删磁盘目录，再删记录；任一失败只记 error 日志。

    顺序是「先目录后记录」：目录删失败时记录也不删（保留关联，便于运维按日志定位
    和重试），避免出现「记录没了、目录还在、再也没人知道它属于谁」的黑洞。
    """
    ok, err = _delete_scope_dir(scope)
    if not ok:
        logger.error(
            "文件作用域目录清理失败，保留 T_FILE_SCOPE 记录待人工处理："
            "企业=%s 路径=%s 目录=%s 原因=%s（%s）",
            scope.enterprise_id, scope.path, scope.dir_name, err, reason,
        )
        return None
    try:
        FileScope.objects.filter(id=scope.id).delete()
    except Exception as exc:  # noqa: BLE001 - 记录删除失败同样只记日志
        logger.error(
            "T_FILE_SCOPE 记录删除失败：企业=%s 路径=%s id=%s 原因=%s（%s）",
            scope.enterprise_id, scope.path, scope.id, exc, reason,
        )
        return None
    logger.info(
        "已清理文件作用域：企业=%s 路径=%s 目录=%s（%s）",
        scope.enterprise_id, scope.path, scope.dir_name, reason,
    )
    return scope.path


def purge_scopes_for_pages(
    enterprise_id: str, pages, *, reason: str = "", ignore_live: bool = False
) -> list[str]:
    """**按路径定向清理** —— 删除菜单 / 顶栏项时使用，不做全表猜测。

    与 ``purge_orphan_scopes`` 的区别：这里只处理「调用方明确告知已经失去入口的路径」，
    关联关系来自被删对象自身，不会因为判定口径差异而漏清或误清。

    参数：

    * ``pages``：被删（或改了路径后失效）的页面路径集合，会先 `normalize_page` 归一；
    * ``ignore_live``：``True`` 表示「只删这些路径、但不再校验是否还有别的入口」。
      默认 ``False``——若该路径仍有有效入口（别的菜单 / 顶栏项还在用），则跳过，
      避免把还在用的页面误清掉。

    安全边界与 ``purge_orphan_scopes`` 相同（个人容器永不删、只动本企业、目录三重防护）；
    任何删除失败**只记 error 日志**，不会抛异常打断调用方的主流程。
    """
    code = (enterprise_id or "").strip()
    if not code or not pages:
        return []

    wanted = {normalize_page(p) for p in pages if (p or "").strip()}
    # 个人文件页的容器与用户目录绝不在此清理
    wanted.discard(PERSONAL_PAGE)
    if not wanted:
        return []

    if not ignore_live:
        live = _live_scope_pages(code)
        wanted -= live
        if not wanted:
            return []

    removed: list[str] = []
    rows = FileScope.objects.filter(enterprise_id=code, path__in=wanted).exclude(kind=KIND_PERSONAL)
    for scope in rows:
        done = _purge_scope(scope, reason=reason or "页面入口已删除")
        if done:
            removed.append(done)
    return removed


def purge_orphan_scopes(enterprise_id: str, *, extra_pages: set[str] | None = None) -> list[str]:
    """清理**页面配置已不存在**的文件作用域（全表巡检，用于存量兜底 / 运维命令）。

    日常删除动作请用 ``purge_scopes_for_pages``（按路径定向，关联关系更准确）。
    这里保留全表扫描，是为了给「历史遗留的孤儿记录」一个统一的清理入口。

    安全边界：

    * **个人文件容器永不删除**（里面装着用户的 `u-*` 目录）；
    * 只处理**本企业**的记录，别家企业同名路径不受影响；
    * 仍被任何**自定义**菜单 / 顶栏项指向的路径一律保留（系统菜单不算入口，见 `_live_scope_pages`）；
    * 目录删除失败 → **保留记录并记 error 日志**，便于人工排查重试；
    * 单个作用域清理失败不影响其它作用域，也不会抛异常。

    返回被清掉的作用域路径列表。
    """
    code = (enterprise_id or "").strip()
    if not code:
        return []

    live = _live_scope_pages(code, extra_pages)
    rows = list(FileScope.objects.filter(enterprise_id=code).exclude(kind=KIND_PERSONAL))
    removed: list[str] = []
    for scope in rows:
        if normalize_page(scope.path) in live:
            continue
        done = _purge_scope(scope, reason="孤儿作用域巡检")
        if done:
            removed.append(done)
    return removed


def ensure_personal_dir(user) -> Path | None:
    """建号时预建个人目录；企业未绑定时静默跳过（返回 None）。"""
    enterprise_id = (getattr(user, "enterprise_id", "") or "").strip()
    if not enterprise_id:
        return None
    try:
        return scope_root(user, PERSONAL_PAGE)
    except Exception:  # noqa: BLE001 - 建目录失败不该让建号失败
        logger.warning("预建个人文件目录失败：%s", getattr(user, "username", ""), exc_info=True)
        return None
