"""报表目录（积木的「分类」）树：**只返回当前企业的数据**。

为什么要自己算一棵树，而不是直接用积木的 `/category/list`
------------------------------------------------------------
积木的树接口只给 `id/title/parentId/izLeaf`，没有「有多少子目录」「有多少张报表」，
而界面上的逐行按钮需要这些信息来决定：

* 是否显示展开/收起按钮（没有子目录就不显示）；
* 删除前能不能删（目录下还有报表就必须拦住，否则报表会变成孤儿）。

查询一律带 `tenant_id = 当前企业`，**企业编号只从请求上下文取**，不接受前端传参，
所以不存在「传个别人的企业号就能看到别家目录」的可能。
"""
from __future__ import annotations

from django.db import connection

#: 顶层目录的 parent_id 在库里可能是 NULL / '' / '0' 三种写法，统一归一为空串
_ROOT_PARENTS = {"", "0", "null", "None"}


def _normalize_parent(raw) -> str:
    value = (str(raw) if raw is not None else "").strip()
    return "" if value in _ROOT_PARENTS else value


def tree(enterprise_id: str) -> dict:
    """返回当前企业的目录树与统计信息。

    结构::

        {
          "list": [{id, name, parentId, depth, childCount, directReports, descendantReports}],
          "tree": [{id, name, depth, directReports, descendantReports, children: [...]}],
          "total": 目录总数,
        }
    """
    enterprise = (enterprise_id or "").strip()
    if not enterprise:
        # 没绑企业的账号不返回任何目录（fail-closed）
        return {"list": [], "tree": [], "total": 0}

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, name, parent_id
            FROM jimu_report_category
            WHERE tenant_id = %s AND (del_flag = 0 OR del_flag IS NULL)
            ORDER BY sort_no, create_time, name
            """,
            [enterprise],
        )
        rows = cursor.fetchall()

        # 报表挂在目录上：jimu_report.type = 目录 id（'0' = 未归类）
        cursor.execute(
            """
            SELECT type, COUNT(*)
            FROM jimu_report
            WHERE tenant_id = %s AND (del_flag = 0 OR del_flag IS NULL)
            GROUP BY type
            """,
            [enterprise],
        )
        report_counts = {(str(k) if k is not None else ""): int(v) for k, v in cursor.fetchall()}

    nodes: dict[str, dict] = {}
    for cid, name, parent_id in rows:
        key = str(cid)
        nodes[key] = {
            "id": key,
            "name": (name or "").strip() or "(未命名)",
            "parentId": _normalize_parent(parent_id),
            "directReports": report_counts.get(key, 0),
            "childCount": 0,
            "descendantReports": 0,
            "depth": 1,
            "children": [],
        }

    # 挂到父节点；父节点不在本企业结果集里（历史脏数据）时按顶层处理，避免整棵树消失
    roots: list[dict] = []
    for node in nodes.values():
        parent = nodes.get(node["parentId"])
        if parent is not None and parent is not node:
            parent["children"].append(node)
        else:
            roots.append(node)

    # 自底向上累计子目录数与后代报表数，并算层级
    def walk(node: dict, depth: int) -> tuple[int, int]:
        node["depth"] = depth
        children = node["children"]
        node["childCount"] = len(children)
        child_dirs = len(children)
        child_reports = 0
        for child in children:
            sub_dirs, sub_reports = walk(child, depth + 1)
            child_dirs += sub_dirs
            child_reports += sub_reports
        node["descendantReports"] = node["directReports"] + child_reports
        node["descendantDirs"] = child_dirs
        return child_dirs, child_reports

    for root in roots:
        walk(root, 1)

    flat = sorted(nodes.values(), key=lambda item: (item["depth"], item["name"]))
    return {
        "list": [
            {
                "id": item["id"],
                "name": item["name"],
                "parentId": item["parentId"],
                "depth": item["depth"],
                "childCount": item["childCount"],
                "descendantDirs": item.get("descendantDirs", 0),
                "directReports": item["directReports"],
                "descendantReports": item["descendantReports"],
            }
            for item in flat
        ],
        "tree": roots,
        "total": len(nodes),
    }
