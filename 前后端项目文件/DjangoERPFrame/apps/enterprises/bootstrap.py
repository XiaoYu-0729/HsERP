"""服务启动时的「主机构企业」幂等初始化。

产品口径：

* **只有库里完全没有主机构（``FHeader='1'``）时才创建 ``HsERP-001``**；
  已有任意主机构（即使不是 ``HsERP-001``）→ 跳过创建，不动任何企业资料；
* ``HsERP-001`` 自身已存在 → 只**补齐空字段**、不覆盖已有资料；编号在但资料冲突
  按 ``mismatch`` 告警（宁可不动数据，也不能覆盖别人改过的资料）；
* 超管个人文件目录检查与主机构创建**相互独立**：无论创建 / 跳过，都会以
  「当前主机构」为准做一轮校验 —— 数据库绑定不在主机构下的，删除原绑定目录
  （存在则删、不存在则忽略），按目录创建规则在主机构下新建并 **UPDATE** 绑定；
  已在主机构下的只做原有存在性检查（目录缺失补建、字段不齐就地更新）；
* 重复启动 → 始终只有一行主机构、一个主机构目录（目录名由 (code, name) 的密文决定，天然稳定）。

安全性：
* 只在**启动**时跑，任何异常（表还没建、数据库连不上、权限不足）都只记日志，绝不阻断启动；
* 用 ``BOOTSTRAP_MAIN_ENTERPRISE=0`` 可以关掉（例如跑迁移、做数据修复时）。
"""
from __future__ import annotations

import logging
import os

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.enterprises.models import Enterprise

logger = logging.getLogger(__name__)

#: 主机构的判定值（改这里等于改产品口径，注意同步文档）
MAIN_ENTERPRISE_CODE = "HsERP-001"
MAIN_ENTERPRISE_NAME = "HsERP"
MAIN_ENTERPRISE_ENGLISH_NAME = "HsERP"
MAIN_ENTERPRISE_LEGAL_PERSON = "筱雨"

#: 主机构标记（原表 `FHeader` 用 nvarchar 存 `1` / `0`）
_MAIN_FLAG_ON = "1"


def _enabled() -> bool:
    raw = str(os.environ.get("BOOTSTRAP_MAIN_ENTERPRISE", "1")).strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _find_main_enterprise() -> Enterprise | None:
    """当前主机构（``FHeader='1'`` 的第一家）；没有则 None。"""
    return (
        Enterprise.objects.filter(is_main_flag=_MAIN_FLAG_ON)
        .order_by("created_at", "code")
        .first()
    )


def ensure_enterprise(
    *,
    code: str,
    name: str,
    english_name: str = "",
    legal_person: str = "",
    is_main: bool = True,
    with_dirs: bool = True,
) -> dict:
    """确保一家企业存在（幂等），返回一份执行快照。

    ``status`` 四态：``created`` / ``filled``（只补了空字段）/ ``exists``（完全一致）/
    ``mismatch``（编号在、已填写的资料与口径冲突，未做任何改动）。
    """
    code = (code or "").strip()
    if not code:
        raise ValueError("企业编号不能为空")
    name = (name or "").strip()
    english_name = (english_name or "").strip()
    legal_person = (legal_person or "").strip()

    snapshot: dict = {
        "code": code,
        "name": name,
        "englishName": english_name,
        "legalPerson": legal_person,
        "status": "",
        "dir": "",
        "errors": [],
    }

    existing = Enterprise.objects.filter(code=code).first()
    if existing is not None:
        enterprise = existing
        # 「补齐」：只填空字段与主机构标记，**不覆盖**已有资料
        patch: list[str] = []
        conflict = False
        if not (enterprise.name or "").strip() and name:
            enterprise.name = name
            patch.append("company")
        elif name and (enterprise.name or "").strip() != name:
            conflict = True
        if not (enterprise.english_name or "").strip() and english_name:
            enterprise.english_name = english_name
            patch.append("englishname")
        elif english_name and (enterprise.english_name or "").strip() != english_name:
            conflict = True
        if not (enterprise.legal_person or "").strip() and legal_person:
            enterprise.legal_person = legal_person
            patch.append("person")
        elif legal_person and (enterprise.legal_person or "").strip() != legal_person:
            conflict = True
        if conflict:
            snapshot["status"] = "mismatch"
            logger.warning(
                "企业 %s 已填写的资料与主机构口径冲突，按「已存在」处理，未改动", code,
            )
        else:
            if is_main and (enterprise.is_main_flag or "").strip() != _MAIN_FLAG_ON:
                enterprise.is_main_flag = _MAIN_FLAG_ON
                patch.append("FHeader")
            if patch:
                enterprise.save(update_fields=patch)
                snapshot["status"] = "filled"
                logger.info("主机构企业已补齐：%s（补了 %s）", code, "、".join(patch))
            else:
                snapshot["status"] = "exists"
                logger.info("主机构企业已存在，跳过创建：%s（%s）", code, name or "-")
    else:
        try:
            with transaction.atomic():
                enterprise = Enterprise.objects.create(
                    code=code,
                    name=name,
                    english_name=english_name,
                    legal_person=legal_person,
                    is_main_flag=_MAIN_FLAG_ON if is_main else "0",
                    created_at=timezone.now(),
                )
            snapshot["status"] = "created"
            logger.info("主机构企业已创建：%s（%s）", code, name or "-")
        except IntegrityError:
            # 并发启动时另一路先插入：回读那一行，按「已存在」处理
            enterprise = Enterprise.objects.filter(code=code).first()
            if enterprise is None:
                raise
            snapshot["status"] = "exists"
            logger.info("主机构企业已被其它进程创建，跳过：%s", code)

    if with_dirs:
        try:
            snapshot["dir"] = _ensure_enterprise_storage(enterprise)
        except Exception as exc:  # noqa: BLE001 - 目录建不出来不该阻断启动
            snapshot["errors"].append(f"建目录失败：{exc}")
            logger.warning("主机构企业目录初始化失败：%s", code, exc_info=True)

    return snapshot


def _enterprise_name(code: str) -> str:
    return (Enterprise.objects.filter(code=code).values_list("name", flat=True).first() or "").strip()


def _ensure_enterprise_storage(enterprise: Enterprise) -> str:
    """只建「企业根 + 个人文件容器」两样东西。

    刻意**不**按菜单批量补作用域目录（``sync_route_scopes``）：启动阶段做这件事
    会凭空造出没人用的目录/作用域行 —— 页面配置应该等真的有人用再建。
    """
    from apps.filestore import directories as file_directories
    from apps.filestore import scopes as file_scopes

    home = file_directories.enterprise_home(enterprise.code, enterprise.name or "", create=True)
    file_scopes.scope_root_for_enterprise(enterprise.code, file_scopes.PERSONAL_PAGE)
    return str(home)


def sync_superadmin_personal(enterprise_code: str) -> list[dict]:
    """确保每个超级管理员在**主机构**下有个人文件目录，并同步绑定记录。

    执行顺序（按产品口径）：

    1. 先校验 ``T_FILE_PERSONAL`` 里已绑定的目录是否**位于主机构下**（按磁盘路径归属判断）；
    2. **不在主机构下** → 删除原绑定目录（存在则删、不存在则忽略，删除带三重防护）、
       按目录创建规则在主机构个人容器下新建 ``u-<超管密文>`` 并 **UPDATE** 绑定（不插新行）；
    3. **已在主机构下** → 走原有存在性检查：目录缺失补建、绑定字段不齐就地 UPDATE，
       完全一致则不动。

    只动 ``role='superuser'`` 的账号；普通用户的绑定仍由建号钩子负责。
    """
    from apps.accounts.models import User
    from apps.filestore import directories as file_directories
    from apps.filestore import scopes as file_scopes
    from apps.filestore.models import PersonalFileRoot

    code = (enterprise_code or "").strip()
    if not code:
        return []
    scope = file_scopes.ensure_scope(code, file_scopes.PERSONAL_PAGE)
    home = file_directories.enterprise_home(code, _enterprise_name(code), create=True)
    home_resolved = home.resolve()

    results: list[dict] = []
    for user in User.objects.filter(role="superuser").only("id", "username"):
        user_id = str(user.id)
        dir_name = file_directories.user_fingerprint(user_id, user.username or "")
        row = PersonalFileRoot.objects.filter(user_id=user_id).first()

        # 1) 绑定是否位于主机构下（只按路径归属判断，不要求目录真实存在）
        under_main = False
        if row is not None:
            try:
                bound_home = file_directories.enterprise_home(
                    row.enterprise_code, _enterprise_name(row.enterprise_code), create=False,
                )
                bound_path = bound_home / (row.container or "") / (row.dir_name or "")
                under_main = home_resolved in bound_path.resolve().parents
            except (OSError, ValueError):
                under_main = False

        if row is not None and not under_main:
            # 2) 不在主机构下：删旧目录（存在则删、不存在则忽略）→ 主机构下新建 → UPDATE 绑定
            old = file_scopes._resolve_bound_dir(row.enterprise_code, row.container, row.dir_name)
            if old is not None:
                file_scopes._delete_bound_dir(old)
            path = file_directories.ensure_dir(home / scope.dir_name / dir_name)
            PersonalFileRoot.objects.filter(user_id=user_id).update(
                enterprise_code=code, container=scope.dir_name, dir_name=dir_name,
            )
            action = "migrated"
        else:
            # 3) 在主机构下（或首次绑定）：原有存在性检查
            path = file_directories.ensure_dir(home / scope.dir_name / dir_name)
            if row is None:
                PersonalFileRoot.objects.create(
                    user_id=user_id, enterprise_code=code, container=scope.dir_name, dir_name=dir_name,
                )
                action = "insert"
            elif (row.enterprise_code or "", row.container or "", row.dir_name or "") != (
                code, scope.dir_name, dir_name,
            ):
                PersonalFileRoot.objects.filter(user_id=user_id).update(
                    enterprise_code=code, container=scope.dir_name, dir_name=dir_name,
                )
                action = "update"
            else:
                action = "unchanged"
        results.append({"user": user.username, "action": action, "dir": str(path)})
        logger.info("超管个人文件：%s → %s（%s）", user.username, path, action)
    return results


def ensure_main_enterprise() -> dict | None:
    """启动入口：主机构企业 + 超管个人目录的幂等自检（两者相互独立）。

    * 库里**已有任意主机构**（``FHeader='1'``）→ 跳过 ``HsERP-001`` 的创建；
      主机构正好是 ``HsERP-001`` 时仍走「补齐空字段 + 目录兜底」；
    * 完全没有主机构 → 创建 ``HsERP-001``；
    * 无论上面哪条路径，都会以**当前主机构**为准独立跑一轮超管个人目录同步。

    任何异常都吞掉并记日志 —— 企业表是外部表（``managed=False``），
    首次迁移前后都可能查不到，不能因此让服务起不来。
    """
    if not _enabled():
        logger.info("已通过 BOOTSTRAP_MAIN_ENTERPRISE 关闭主机构初始化")
        return None

    snapshot: dict = {"code": "", "status": "", "dir": "", "errors": []}
    try:
        main = _find_main_enterprise()
        if main is None:
            # 没有任何主机构：才创建 HsERP-001
            snap = ensure_enterprise(
                code=MAIN_ENTERPRISE_CODE,
                name=MAIN_ENTERPRISE_NAME,
                english_name=MAIN_ENTERPRISE_ENGLISH_NAME,
                legal_person=MAIN_ENTERPRISE_LEGAL_PERSON,
            )
            snapshot.update(
                code=MAIN_ENTERPRISE_CODE, status=snap["status"],
                dir=snap.get("dir", ""), errors=snap.get("errors", []),
            )
            main_code = MAIN_ENTERPRISE_CODE
        else:
            main_code = main.code
            snapshot["code"] = main_code
            if main_code == MAIN_ENTERPRISE_CODE:
                # 主机构就是 HsERP-001：仍做「补齐空字段 + 目录兜底」
                snap = ensure_enterprise(
                    code=MAIN_ENTERPRISE_CODE,
                    name=MAIN_ENTERPRISE_NAME,
                    english_name=MAIN_ENTERPRISE_ENGLISH_NAME,
                    legal_person=MAIN_ENTERPRISE_LEGAL_PERSON,
                )
                snapshot["status"] = snap["status"]
                snapshot["dir"] = snap.get("dir", "")
                snapshot["errors"].extend(snap.get("errors", []))
            else:
                # 已有其它主机构：跳过创建，只兜底它的目录
                snapshot["status"] = "skipped"
                logger.info("已存在主机构 %s，跳过创建 %s", main_code, MAIN_ENTERPRISE_CODE)
                try:
                    snapshot["dir"] = _ensure_enterprise_storage(main)
                except Exception as exc:  # noqa: BLE001
                    snapshot["errors"].append(f"建目录失败：{exc}")
                    logger.warning("主机构企业目录初始化失败：%s", main_code, exc_info=True)

        # 超管个人目录同步：与上面的创建/跳过相互独立，始终以当前主机构为准
        try:
            snapshot["personal"] = sync_superadmin_personal(main_code)
        except Exception as exc:  # noqa: BLE001
            snapshot["errors"].append(f"超管个人目录同步失败：{exc}")
            logger.warning("超管个人目录同步失败：%s", main_code, exc_info=True)
    except Exception as exc:  # noqa: BLE001 - 启动流程不因数据问题失败
        logger.warning("主机构企业初始化失败（跳过）：%s", exc, exc_info=True)
        return None
    return snapshot
