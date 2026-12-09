"""个人文件绑定规则自检（超管固定主机构 / 建号即绑 / 主机构切换才迁移）。

**不修改任何真实数据**：所有数据库写入都在一个事务里，跑完回滚；
磁盘只操作脚本自己造的临时企业目录（QA-PS-*），结束即删。

覆盖：
  1. 超管的个人文件归属企业 = 主机构（FHeader='1'，缺省 HsERP-001），普通用户 = 自己企业；
  2. 普通用户建号即在「自己企业/个人容器/u-密文」下建好并绑定；
  3. 超管切企业：目录不变、且**不会**在新企业下新建个人目录；
  4. 主机构切换：超管目录迁到新主机构，文件跟着走、旧目录清掉、锚点只有一条；
  5. 每个用户只允许一个个人目录（锚点唯一）。
"""

from pathlib import Path

from django.db import transaction

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.enterprises.models import Enterprise
from apps.filestore import directories, scopes
from apps.filestore.models import FileScope, PersonalFileRoot

P1 = ("QA-PS-ONE", "自检企业一")
P2 = ("QA-PS-TWO", "自检企业二")
M1 = ("QA-PS-M1", "自检主机构一")
M2 = ("QA-PS-M2", "自检主机构二")

pass_count = 0
fail_count = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global pass_count, fail_count
    if ok:
        pass_count += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        fail_count += 1
        print(f"  [FAIL] {name}  {detail}")


def rm_tree(path: Path) -> None:
    import shutil

    if not path.exists():
        return
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


def make_enterprise(code: str, name: str, *, is_main: bool = False) -> Enterprise:
    return Enterprise.objects.create(
        code=code, name=name, english_name=name, legal_person="自检",
        is_main_flag="1" if is_main else "0",
    )


def home_of(code: str) -> Path | None:
    parent = directories.enterprise_parent()
    if not parent.is_dir():
        return None
    for entry in parent.glob("ent-*"):
        marker = entry / directories.META_FILENAME
        if not marker.is_file():
            continue
        try:
            import json
            if json.loads(marker.read_text(encoding="utf-8")).get("code") == code:
                return entry
        except Exception:  # noqa: BLE001
            continue
    return None


def main() -> None:
    admin = User.objects.filter(role=scopes.ROLE_SUPERUSER).first()
    if admin is None:
        print("  [SKIP] 库里没有平台超管，无法验证")
        return

    print("\n1) 归属企业判定（只读）")
    check("超管 → 主机构", scopes.personal_owner_enterprise(admin) == scopes.main_enterprise_code(),
          f"{scopes.personal_owner_enterprise(admin)} vs {scopes.main_enterprise_code()}")
    real_main = scopes.main_enterprise_code()
    check("主机构编号符合预期（HsERP-001）", real_main == "HsERP-001", real_main)

    class Rollback(Exception):
        pass

    try:
        with transaction.atomic():
            # 临时企业（一个普通企业 + 两个用来模拟主机构切换的企业）
            e1 = make_enterprise(*P1)
            e2 = make_enterprise(*P2)
            m1 = make_enterprise(*M1, is_main=True)
            m2 = make_enterprise(*M2)

            print("\n2) 普通用户建号即绑定到自己企业")
            user = account_services.register(
                {"username": "qa_ps_user", "nickname": "自检用户", "enterpriseId": e1.code}, actor=None
            )
            anchor = PersonalFileRoot.objects.filter(user_id=str(user.id)).first()
            check("建号后已有锚点", anchor is not None)
            check("锚点企业 = 用户所属企业", (anchor.enterprise_code or "") == e1.code, anchor.enterprise_code)
            scope = FileScope.objects.filter(enterprise_id=e1.code, path="/files/personal").first()
            expect = home_of(e1.code) / scope.dir_name / directories.user_fingerprint(
                str(user.id), user.username)
            check("目录落在 企业/个人容器/u-密文", anchor.container == scope.dir_name and expect.is_dir(), str(expect))
            check("普通用户归属企业 = 自己企业",
                  scopes.personal_owner_enterprise(user) == e1.code, scopes.personal_owner_enterprise(user))

            print("\n3) 超管固定主机构，切企业不新建目录")
            su = account_services.register(
                {"username": "qa_ps_su", "nickname": "自检超管", "enterpriseId": m1.code}, actor=None
            )
            User.objects.filter(id=su.id).update(role=scopes.ROLE_SUPERUSER)
            su = User.objects.get(id=su.id)

            # 先把他的锚点固定到 m1（模拟历史绑定），再把主机构指到 m1 之外验证"不新建"
            main_scope = scopes.ensure_scope(m1.code, "/files/personal")
            first = scopes.ensure_personal_root_for(su, m1.code)
            check("超管目录建在指定企业下", str(home_of(m1.code)) in str(first), str(first))

            # 切到 e2：超管的归属企业仍是主机构，personal_root 不应在 e2 下建目录
            User.objects.filter(id=su.id).update(enterprise_id=e2.code)
            su = User.objects.get(id=su.id)
            same = scopes.personal_root(su)
            check("切企业后目录不变", same == first, f"{same} vs {first}")
            e2_home = home_of(e2.code)
            leaked = []
            if e2_home and e2_home.is_dir():
                leaked = [p.name for p in e2_home.iterdir() if p.is_dir()]
            check("没有在新企业下新建个人容器/目录", leaked == [], str(leaked))

            print("\n4) 主机构切换：删原目录 + UPDATE 现有记录（不插新行）")
            # 造一个文件：按新口径，换绑会连同原目录一起删掉，不做搬迁
            (first / "自检-待删样本.txt").write_text("hello", encoding="utf-8")
            before = PersonalFileRoot.objects.get(user_id=str(su.id))
            Enterprise.objects.filter(pk=m2.pk).update(is_main_flag="1")
            Enterprise.objects.filter(pk=m1.pk).update(is_main_flag="0")

            # 只对临时超管执行换绑（避免动到真实 admin 的锚点）
            moved_path = scopes.ensure_personal_root_for(su, m2.code)
            after = PersonalFileRoot.objects.get(user_id=str(su.id))
            check("锚点企业已切到新主机构", (after.enterprise_code or "") == m2.code, after.enterprise_code)
            check("目录位于新主机构下", str(home_of(m2.code)) in str(moved_path), str(moved_path))
            check("记录是 UPDATE 而非新增（主键不变）", after.id == before.id, f"{before.id} → {after.id}")
            check("个人目录全局只有一条锚点",
                  PersonalFileRoot.objects.filter(user_id=str(su.id)).count() == 1)
            check("原绑定根目录已整棵删除", not first.exists(), str(first))
            check("原目录里的文件已复制到新锚点",
                  (moved_path / "自检-待删样本.txt").exists(),
                  str(moved_path / "自检-待删样本.txt"))
            check("新锚点内容完整、无多余文件",
                  {item.name for item in moved_path.iterdir()} == {"自检-待删样本.txt"},
                  str(sorted(item.name for item in moved_path.iterdir())))

            print("\n5) 幂等：再来一次不产生第二个目录")
            again = scopes.ensure_personal_root_for(su, m2.code)
            check("重复调用路径不变", again == moved_path, f"{again} vs {moved_path}")
            check("锚点仍只有一条", PersonalFileRoot.objects.filter(user_id=str(su.id)).count() == 1)
            container = FileScope.objects.get(enterprise_id=m2.code, path="/files/personal")
            siblings = [p for p in (home_of(m2.code) / container.dir_name).iterdir() if p.is_dir()]
            check("容器下只有该用户一个目录", len(siblings) == 1, str([p.name for p in siblings]))

            raise Rollback()
    except Rollback:
        pass

    print("\n6) 回滚后清理临时目录")
    for code, name in (P1, P2, M1, M2):
        path = home_of(code)
        if path is not None:
            rm_tree(path)
        check(f"{code} 临时目录已清理", home_of(code) is None)
    check("数据库已回滚（临时企业不存在）",
          not Enterprise.objects.filter(code__in=[P1[0], P2[0], M1[0], M2[0]]).exists())

    print(f"\n合计 {pass_count + fail_count} 项，失败 {fail_count} 项")
    if fail_count:
        raise SystemExit(1)


main()
