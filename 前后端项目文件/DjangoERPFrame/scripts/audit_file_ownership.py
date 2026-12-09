"""文件归属两张表的只读审计：数据一致性 + 隔离规则交叉校验。

检查项：
  A. T_FILE_SCOPE / T_FILE_PERSONAL 现状；
  B. 唯一性（企业+作用域键、用户 id）；
  C. 作用域行所属企业是否还在 sys_companyinfo；
  D. 个人锚点指向的容器是否还有对应的 FileScope 行；
  E. 磁盘目录是否真的存在（作用域目录 / 用户目录）；
  F. 有企业的用户是否都有个人锚点；锚点用户是否还存在；
  G. 企业级作用域的 dir_name 是否被多个企业共用（串目录）。
"""

from pathlib import Path

from django.db import connection

from apps.accounts.models import User
from apps.enterprises.models import Enterprise
from apps.filestore import directories
from apps.filestore.models import FileScope, PersonalFileRoot

print("=" * 78)
print("A. 现状")
print("=" * 78)
print("\n-- T_FILE_SCOPE")
for s in FileScope.objects.all().order_by("enterprise_id", "path"):
    print(f"  {s.enterprise_id:<12} {s.path:<24} {s.kind:<10} {s.dir_name}  [{s.title}]  "
          f"created={s.created_at:%H:%M:%S} updated={s.updated_at:%H:%M:%S}")

print("\n-- T_FILE_PERSONAL")
for p in PersonalFileRoot.objects.all().order_by("-created_at"):
    print(f"  user={p.user_id[:12]}… ent={p.enterprise_code:<12} container={p.container}")
    print(f"      dir={p.dir_name}  created={p.created_at:%H:%M:%S}")

print("\n" + "=" * 78)
print("B. 唯一性")
print("=" * 78)
with connection.cursor() as c:
    c.execute("SELECT enterprise_id, [path], COUNT(*) FROM T_FILE_SCOPE "
              "GROUP BY enterprise_id, [path] HAVING COUNT(*) > 1")
    dup_scope = c.fetchall()
    c.execute("SELECT user_id, COUNT(*) FROM T_FILE_PERSONAL GROUP BY user_id HAVING COUNT(*) > 1")
    dup_person = c.fetchall()
print(f"  企业+作用域键重复：{len(dup_scope)} 组 {dup_scope or ''}")
print(f"  用户重复绑定：{len(dup_person)} 个 {dup_person or ''}")

print("\n" + "=" * 78)
print("C. 作用域行所属企业是否还存在")
print("=" * 78)
codes = set(Enterprise.objects.values_list("code", flat=True))
scope_codes = set(FileScope.objects.values_list("enterprise_id", flat=True))
anchor_codes = set(PersonalFileRoot.objects.values_list("enterprise_code", flat=True))
print(f"  sys_companyinfo 企业：{sorted(codes)}")
print(f"  作用域里出现但不存在的企业：{sorted(scope_codes - codes) or '无'}")
print(f"  锚点里出现但不存在的企业：{sorted(anchor_codes - codes) or '无'}")
print(f"  有企业但没有任何作用域行：{sorted(codes - scope_codes) or '无'}")

print("\n" + "=" * 78)
print("D. 个人锚点 → 作用域行 的对应关系")
print("=" * 78)
scope_dirs = {(s.enterprise_id, s.dir_name) for s in FileScope.objects.all()}
personal_containers = {(s.enterprise_id, s.dir_name) for s in FileScope.objects.filter(path="/files/personal")}
for p in PersonalFileRoot.objects.all():
    key = (p.enterprise_code, p.container)
    exists = key in scope_dirs
    is_personal = key in personal_containers
    flag = "OK" if (exists and is_personal) else ("容器不存在" if not exists else "容器不是 personal 类型")
    print(f"  user={p.user_id[:12]}… ent={p.enterprise_code:<12} container={p.container[:12]}… → {flag}")

print("\n" + "=" * 78)
print("E. 磁盘目录是否存在")
print("=" * 78)
for s in FileScope.objects.all().order_by("enterprise_id", "path"):
    try:
        home = directories.enterprise_home(s.enterprise_id, "", create=False)
    except Exception as exc:  # noqa: BLE001
        print(f"  {s.enterprise_id}/{s.path}: 定位企业目录失败 {exc}")
        continue
    # 企业目录名未必由空名称算出，这里按 .enterprise 标记找真实目录
    parent = directories.enterprise_parent()
    real_home = None
    for entry in parent.glob("ent-*"):
        marker = entry / directories.META_FILENAME
        if not marker.is_file():
            continue
        try:
            import json as _json
            if _json.loads(marker.read_text(encoding="utf-8")).get("code") == s.enterprise_id:
                real_home = entry
                break
        except Exception:  # noqa: BLE001
            continue
    if real_home is None:
        print(f"  {s.enterprise_id}/{s.path}: 企业目录不存在（磁盘上没有该企业的 ent-* 目录）")
        continue
    target = real_home / s.dir_name
    print(f"  {s.enterprise_id}/{s.path}: {'存在' if target.is_dir() else '缺失'}  {target}")

print("\n-- 用户个人目录")
for p in PersonalFileRoot.objects.all():
    parent = directories.enterprise_parent()
    real_home = None
    for entry in parent.glob("ent-*"):
        marker = entry / directories.META_FILENAME
        if not marker.is_file():
            continue
        try:
            import json as _json
            if _json.loads(marker.read_text(encoding="utf-8")).get("code") == p.enterprise_code:
                real_home = entry
                break
        except Exception:  # noqa: BLE001
            continue
    if real_home is None:
        print(f"  user={p.user_id[:12]}…: 企业目录不存在")
        continue
    target = real_home / p.container / p.dir_name
    files = len([f for f in target.rglob("*") if f.is_file()]) if target.is_dir() else -1
    print(f"  user={p.user_id[:12]}…: {'存在' if target.is_dir() else '缺失'}  文件数={files}")

print("\n" + "=" * 78)
print("F. 用户 ↔ 个人锚点")
print("=" * 78)
users = {str(u.id): u for u in User.objects.exclude(enterprise_id="")}
anchored = {p.user_id for p in PersonalFileRoot.objects.all()}
missing = sorted(set(users) - anchored)
extra = sorted(anchored - set(str(u.id) for u in User.objects.all()))
print(f"  有企业的用户数：{len(users)}；已有锚点：{len(anchored)}")
print(f"  没有锚点的用户：{len(missing)} 个 {[users[u].username for u in missing][:8]}")
print(f"  锚点指向已不存在用户：{len(extra)} 个")

print("\n" + "=" * 78)
print("G. 同一 UUID 目录是否被多个企业/作用域共用")
print("=" * 78)
seen: dict[str, list[str]] = {}
for s in FileScope.objects.all():
    seen.setdefault(s.dir_name, []).append(f"{s.enterprise_id}/{s.path}")
dups = {k: v for k, v in seen.items() if len(v) > 1}
print(f"  共用的 UUID：{len(dups)} 个 {list(dups.items())[:5]}")

print("\n" + "=" * 78)
print("H. 企业级作用域覆盖（每企业应有哪些）")
print("=" * 78)
for code in sorted(codes):
    keys = sorted(FileScope.objects.filter(enterprise_id=code).values_list("path", flat=True))
    print(f"  {code:<12} {keys}")
