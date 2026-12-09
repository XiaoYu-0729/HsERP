"""企业信息服务层：建档、CRUD、用户绑定。

字段长度必须与 ``sys_companyinfo`` 的列定义严格一致（nvarchar 长度），
否则 SQL Server 会抛 8152 / 2628 之类的截断错误，错误信息对用户也不友好。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.common.exceptions import BadRequest, Forbidden, NotFound, ServerException
from apps.enterprises import names as enterprise_names
from apps.enterprises.models import Enterprise

logger = logging.getLogger(__name__)

# 列长度（与建表脚本一一对应，改这里之前先看 docs/sql/sqlserver/01_sys_companyinfo.sql）
CODE_MAX = 20
NAME_MAX = 100
ENGLISH_NAME_MAX = 100
PHONE_MAX = 20
FAX_MAX = 30
POSTCODE_MAX = 10
EMAIL_MAX = 30
WEBSITE_MAX = 30
LEGAL_PERSON_MAX = 40
ADDRESS_MAX = 100
REMARK_MAX = 200
LOGO_URL_MAX = 255

# 可编辑的普通文本字段：接口 key → (模型字段, 中文名, 最大长度)
TEXT_FIELDS = (
    ("englishName", "english_name", "英文名", ENGLISH_NAME_MAX),
    ("phone", "phone", "电话", PHONE_MAX),
    ("fax", "fax", "传真", FAX_MAX),
    ("postcode", "postcode", "邮编", POSTCODE_MAX),
    ("email", "email", "邮箱", EMAIL_MAX),
    ("website", "website", "网址", WEBSITE_MAX),
    ("legalPerson", "legal_person", "法人", LEGAL_PERSON_MAX),
    ("address", "address", "地址", ADDRESS_MAX),
    ("remark", "remark", "备注", REMARK_MAX),
    ("logoUrl", "logo_url", "LOG图片地址", LOGO_URL_MAX),
)


def _text(data: dict, key: str, label: str, *, required: bool = True, max_length: int = 100) -> str:
    value = data.get(key)
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise BadRequest(f"{label}不能为空")
    if len(text) > max_length:
        raise BadRequest(f"{label}长度不能超过 {max_length} 个字符")
    return text


# 「创建时间」允许手动指定：前端 value-format 是第一种，其余是宽容的补充写法
CREATED_AT_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
)
# 合理的年份区间：挡住 0001 / 9999 这类明显错误，同时给历史数据留足空间
CREATED_AT_MIN_YEAR = 1900
CREATED_AT_MAX_YEAR = 2100
# 允许的时钟误差：浏览器与本机时间差几十秒是常态，不能因此判成「未来时间」
CREATED_AT_FUTURE_TOLERANCE = timedelta(seconds=60)


def parse_created_at(raw) -> datetime:
    """解析「创建时间」：空值取当前时间，非法格式 / 不存在的日期 / 未来时间直接 400。

    ``USE_TZ=True`` 下必须补成 aware datetime，否则存进去会被当成 UTC，
    列表里显示的时间会整体偏 8 小时（本地时区问题踩过一次，这里统一走 make_aware）。
    """
    text = "" if raw is None else str(raw).strip()
    if not text:
        return timezone.now()

    value: datetime | None = None
    for fmt in CREATED_AT_FORMATS:
        try:
            value = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if value is None:
        raise BadRequest("创建时间格式不正确，应为 YYYY-MM-DD HH:mm:ss")

    if value.year < CREATED_AT_MIN_YEAR or value.year > CREATED_AT_MAX_YEAR:
        raise BadRequest(f"创建时间需在 {CREATED_AT_MIN_YEAR}-{CREATED_AT_MAX_YEAR} 年之间")

    aware = timezone.make_aware(value, timezone.get_current_timezone())
    if aware > timezone.now() + CREATED_AT_FUTURE_TOLERANCE:
        raise BadRequest("创建时间不能晚于当前时间")
    return aware


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def ensure_enterprise(code: str, name: str = "") -> Enterprise:
    """按编号取企业，不存在则建档。

    注册/建号时用户会自填企业编号，这里做「先有企业记录」的兜底，
    保证企业信息管理页的下拉框始终能覆盖所有已注册企业。
    """
    code = (code or "").strip()
    if not code:
        raise BadRequest("企业编号不能为空")
    if len(code) > CODE_MAX:
        raise BadRequest(f"企业编号长度不能超过 {CODE_MAX} 个字符")

    enterprise = Enterprise.objects.filter(code=code).first()
    if enterprise:
        return enterprise

    display_name = (name or code).strip()[:NAME_MAX] or code[:NAME_MAX]
    # 目录先行：失败直接抛 500，不写企业档案
    _create_enterprise_file_home(code, display_name)
    enterprise = Enterprise.objects.create(
        code=code,
        name=display_name,
        created_at=timezone.now(),
    )
    # 兜底建档同样是「企业表变了」，名称缓存要失效，否则侧边栏显示不出这家企业
    enterprise_names.invalidate()
    return enterprise


def list_for(user, keyword: str = "") -> list[Enterprise]:
    """超级管理员看到全部企业；管理员与普通用户只看自己绑定的那一家。

    注意这里用 ``is_super_role`` 而不是 ``can_manage``：
    管理员虽然能编辑企业资料，但编辑范围仅限自己绑定的企业，
    所以列表也不该把别家企业暴露给他。
    """
    queryset = Enterprise.objects.all()
    if not user.is_super_role:
        queryset = queryset.filter(code=user.enterprise_id or "__none__")
    if keyword:
        queryset = queryset.filter(
            Q(code__icontains=keyword) | Q(name__icontains=keyword) | Q(english_name__icontains=keyword)
        )
    return list(queryset.order_by("code"))


def get_enterprise(enterprise_id: str) -> Enterprise:
    try:
        return Enterprise.objects.get(pk=enterprise_id)
    except (Enterprise.DoesNotExist, ValueError, TypeError) as exc:
        # 主键是 int：传进来非数字（旧数据里的 32 位 hex）时 pk 转换会抛 ValueError
        raise NotFound("企业不存在") from exc


def get_by_code(code: str) -> Enterprise | None:
    if not code:
        return None
    return Enterprise.objects.filter(code=code).first()


def _create_enterprise_file_home(code: str, name: str) -> None:
    """建企业前先创建 `EnterpriseFolder/ent-<HMAC32>/`。

    目录失败时记 **warning** 并抛 500：此时还没有写企业档案，外层事务回滚后
    不会留下「有企业记录、没有目录」的半截状态。
    """
    from apps.filestore import directories

    try:
        directories.enterprise_home(code, name or "")
    except (OSError, ValueError) as exc:
        logger.warning("企业目录创建失败，已停止企业建档：%s（%s）", code, exc, exc_info=True)
        raise ServerException(
            "企业目录创建失败，企业档案未创建，请检查文件存储后重试", code=500
        ) from exc


@transaction.atomic
def create_enterprise(data: dict) -> Enterprise:
    code = _text(data, "code", "编号", max_length=CODE_MAX)
    name = _text(data, "name", "名称", max_length=NAME_MAX)
    if Enterprise.objects.filter(code=code).exists():
        raise BadRequest(f"企业编号「{code}」已存在")

    # 目录先行：创建失败直接抛 500，下面的入库不会执行（事务也回滚）
    _create_enterprise_file_home(code, name)

    enterprise = Enterprise.objects.create(
        code=code,
        name=name,
        english_name=_text(data, "englishName", "英文名", required=False, max_length=ENGLISH_NAME_MAX),
        phone=_text(data, "phone", "电话", required=False, max_length=PHONE_MAX),
        fax=_text(data, "fax", "传真", required=False, max_length=FAX_MAX),
        postcode=_text(data, "postcode", "邮编", required=False, max_length=POSTCODE_MAX),
        email=_text(data, "email", "邮箱", required=False, max_length=EMAIL_MAX),
        website=_text(data, "website", "网址", required=False, max_length=WEBSITE_MAX),
        legal_person=_text(data, "legalPerson", "法人", required=False, max_length=LEGAL_PERSON_MAX),
        address=_text(data, "address", "地址", required=False, max_length=ADDRESS_MAX),
        remark=_text(data, "remark", "备注", required=False, max_length=REMARK_MAX),
        is_main_flag="1" if _as_bool(data.get("isMain"), False) else "0",
        logo_url=_text(data, "logoUrl", "LOG图片地址", required=False, max_length=LOGO_URL_MAX),
        # 原表 createtime 可空且没有默认值：允许前端手动指定，缺省取当前系统时间
        created_at=parse_created_at(data.get("createdAt")),
    )
    # 新增企业后让「编号 → 名称」缓存立即失效，否则侧边栏可能 60 秒内查不到新企业
    enterprise_names.invalidate()
    return enterprise


@transaction.atomic
def update_enterprise(enterprise: Enterprise, data: dict) -> Enterprise:
    # 创建时间只在建档时可指定：改资料时不接受该字段（即使传了也忽略，避免篡改建档时间）
    if "code" in data:
        code = _text(data, "code", "编号", max_length=CODE_MAX)
        if Enterprise.objects.filter(code=code).exclude(pk=enterprise.pk).exists():
            raise BadRequest(f"企业编号「{code}」已存在")
        # 编号是各个「按编码归属」的表的依据（User / 角色 / 自定义菜单 / 部门归属），
        # 改编号必须同步这些引用，否则那部分数据会变成谁都看不见的孤儿
        old_code = enterprise.code
        enterprise.code = code
        if old_code != code:
            _rebind_references(old_code, code)

    if "name" in data:
        enterprise.name = _text(data, "name", "名称", max_length=NAME_MAX)

    for key, field, label, max_len in TEXT_FIELDS:
        if key in data:
            setattr(enterprise, field, _text(data, key, label, required=False, max_length=max_len))

    was_main = bool(enterprise.is_main)
    if "isMain" in data:
        enterprise.is_main = _as_bool(data.get("isMain"), enterprise.is_main)

    enterprise.save()
    # 改名 / 改编号都要让缓存失效：前端侧边栏显示的就是这个名称
    enterprise_names.invalidate()
    # 主机构「切换」（非主机构 → 主机构）才触发：别的企业取消标记 + 迁超管个人目录。
    # 放到事务提交之后：目录搬动是文件系统操作，数据库回滚时不该已经搬走。
    if enterprise.is_main and not was_main:
        new_code = enterprise.code
        transaction.on_commit(lambda: _on_main_enterprise_switched(new_code))
    return enterprise


def _on_main_enterprise_switched(new_main_code: str) -> None:
    """主机构切换后的收尾：全局唯一主机构 + 把平台超管的个人文件目录迁到新主机构。

    * 其它企业的 ``FHeader`` 一起改成 '0'（产品口径：主机构有且只有一家）；
    * 超管的个人目录按新主机构重建绑定（文件搬迁，不删除数据），见
      ``scopes.migrate_superadmin_personal_roots``。

    任何一步失败只记日志：主机构设置本身已经保存成功，不能因为目录问题回滚它。
    """
    code = (new_main_code or "").strip()
    if not code:
        return
    try:
        Enterprise.objects.exclude(code=code).filter(is_main_flag="1").update(is_main_flag="0")
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("重置其它企业的主机构标记失败：%s", code, exc_info=True)
    try:
        from apps.filestore import scopes as file_scopes

        moved = file_scopes.migrate_superadmin_personal_roots(code)
        logging.getLogger(__name__).info("主机构切换为 %s，超管个人目录：%s", code, moved)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("迁移超管个人目录失败：%s", code, exc_info=True)


def _rebind_references(old_code: str, new_code: str) -> None:
    """企业编号被改：把所有「用编号表示归属」的表从旧值同步成新值。

    这几处**都不是外键**（历史原因直接存编号字符串），少同步一张表，
    那批数据就会挂在旧编号上、变成谁都看不见的孤儿：

    * ``accounts.User.enterprise_id`` —— 账号所属企业（决定看得到哪些数据）；
    * ``accounts.Role.enterprise_id`` —— 企业级角色；
    * ``menus.Menu.enterprise_id`` —— 自定义菜单；
    * ``departments.Department.enterprise_id`` —— 部门归属（表上的企业列，唯一键维度）；
    * ``employees.Employee.enterprise_id`` —— 员工归属（同上）。

    部门/员工的企业归属就是表上的企业列，没有额外的桥表需要同步。

    由 ``update_enterprise`` 在同一个事务里调用，要么全改要么全不改。
    """
    from apps.accounts.models import Role, User
    from apps.departments.models import Department
    from apps.employees.models import Employee
    from apps.menus.models import Menu

    User.objects.filter(enterprise_id=old_code).update(enterprise_id=new_code)
    Role.objects.filter(enterprise_id=old_code).update(enterprise_id=new_code)
    Menu.objects.filter(enterprise_id=old_code).update(enterprise_id=new_code)
    # 部门 / 员工的企业归属已上升为表上的企业列（企业维度唯一键的来源），必须同步，
    # 否则改完编号后这批部门/员工会挂在旧编号上，谁都看不见。
    Department.objects.filter(enterprise_id=old_code).update(enterprise_id=new_code)
    Employee.objects.filter(enterprise_id=old_code).update(enterprise_id=new_code)


@transaction.atomic
def delete_enterprise(enterprise: Enterprise) -> None:
    from apps.accounts.models import User

    bound = User.objects.filter(enterprise_id=enterprise.code).count()
    if bound:
        raise BadRequest(f"该企业下还有 {bound} 个用户，请先解绑再删除")
    enterprise.delete()
    enterprise_names.invalidate()


@transaction.atomic
def bind_user(user, enterprise_id: str, *, session_id: str = "",
              client_ip: str = "", user_agent: str = "") -> Enterprise:
    """把当前用户绑定到指定企业（下拉框选择后点「绑定」走这里）。

    **切换企业 = 一次会话的跨企业迁移**（只有超级管理员能切，见 ``EnterpriseBindView``）。
    超管的切换在**一个事务**里完成三件事，任何一步失败都整体回滚：

    1. 改账号归属（``User.enterprise_id`` → 新企业编号）；
    2. 原企业：把当前会话那条登录日志收尾为「切换企业」；
    3. 新企业：另起一条登录日志（同一个 sid，之后登出只收尾这一条）。

    为什么日志失败要让整个切换失败：切换与日志是同一件事的两面，
    不能出现「账号已经切过去、新企业却查不到登录记录」或「记了退出、账号还留在原企业」。
    代价是日志表异常时切换会返回 500（而不是静默丢审计），这在合规场景是更安全的取舍。

    幂等：目标企业 == 当前企业时直接返回，**不写任何日志**（避免无意义的成对记录）。
    """
    enterprise = get_enterprise(enterprise_id)
    if not user.can_manage and enterprise.code != user.enterprise_id:
        raise Forbidden("没有切换企业的权限")
    if user.enterprise_id == enterprise.code:
        return enterprise

    from apps.accounts.models import ROLE_SUPER, User
    from apps.common.exceptions import ServerException
    from apps.system import login_logs

    old_code = user.enterprise_id or ""
    is_super = getattr(user, "role", "") == ROLE_SUPER

    # 账号是「企业内唯一」：目标企业里若已有同名账号，切换会撞唯一索引，
    # 这里提前拦下并给出可操作提示（而不是让用户看到 500 / 数据库唯一约束报错）。
    clash = (
        User.objects.filter(username=user.username, enterprise_id=enterprise.code)
        .exclude(pk=user.pk)
        .exists()
    )
    if clash:
        raise BadRequest(
            f"目标企业已存在同名账号「{user.username}」，无法切换；请先修改账号名或联系管理员"
        )

    User.objects.filter(pk=user.pk).update(enterprise_id=enterprise.code)
    user.enterprise_id = enterprise.code

    # 超管切企业：原企业记退出、新企业记登录（与企业用户日志隔离，见 apps/system/login_logs.py）
    if is_super:
        try:
            login_logs.switch_enterprise(
                user,
                session_id,
                old_code,
                ip=client_ip,
                user_agent=user_agent,
                new_enterprise_id=enterprise.code,
            )
        except ServerException:
            raise
        except Exception as exc:  # noqa: BLE001 - 日志写失败 → 整个切换回滚
            logger.exception("切换企业写登录日志失败，已回滚：user=%s", user.username)
            raise ServerException("切换企业失败：登录日志写入异常，本次切换已回滚", code=500) from exc
    return enterprise
