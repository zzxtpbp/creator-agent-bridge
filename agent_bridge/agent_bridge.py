"""Read-only, local creator campaign assistant. Python 3.9+."""
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError as ExceptionHTTP

BASE = Path(__file__).resolve().parent
CATEGORIES = ("可推进", "需补信息", "需人确认", "越权拒绝", "成本受限")
TOOLS = {"screen_creators", "plan_invite_batch", "draft_negotiation"}
RANGES = {"follower": "followers", "avgViews": "avgViews"}


def filter_creators(creators, criteria):
    defaults = {"platform": "TikTok", "region": "Global", "language": "all", "mode": "pro"}
    query = {**defaults, **criteria}
    allowed = set(defaults) | {"skinTone","gender","aiQuery"}
    allowed.update(k + suffix for k in RANGES for suffix in ("Min","Max"))
    if set(criteria) - allowed:
        raise PermissionError(403)
    for k, v in criteria.items():
        if k.endswith(("Min","Max")):
            if type(v) is not int or v < 0:
                raise ValueError("range")
        elif not isinstance(v, str) or not v.strip():
            raise ValueError("filter")
    if query["mode"] not in ("pro", "keyword"):
        raise ValueError("mode")
    keyword = query.get("aiQuery", "").strip().casefold()
    if query["mode"] == "keyword" and not keyword:
        raise ValueError("aiQuery")
    for name in RANGES:
        if query.get(name + "Min", 0) > query.get(name + "Max", float("inf")):
            raise ValueError(name)

    def matches(c):
        if c.get("hasContact") is not True or c["platform"] != query["platform"]:
            return False
        for field, wildcard in (("region", "Global"), ("language", "all"),
                                ("skinTone", None), ("gender", None)):
            if query.get(field) != wildcard and c[field] != query[field]:
                return False
        for name, field in RANGES.items():
            for suffix in ("Min", "Max"):
                key = name + suffix
                if key in query and not isinstance(c[field], (int, float)):
                    raise ValueError(field)
            if name + "Min" in query and c[field] < query[name + "Min"]:
                return False
            if name + "Max" in query and c[field] > query[name + "Max"]:
                return False
        return query["mode"] == "pro" or keyword in c["name"].casefold()

    return sorted((c for c in creators if matches(c)), key=lambda c: c["creatorId"])


def plan_invite_batch(creators, project):
    # Only the mock server sees the project directory. Client rows carry IDs only.
    if len(creators) > 1000:
        raise ValueError("too_many_rows")
    seen_ids, seen_addresses = set(), set()
    plan = []
    for row in creators:
        if isinstance(row, dict) and set(row) - {"creatorId"}:
            raise ValueError("only_creatorId_allowed")
        if not isinstance(row, dict) or not row.get("creatorId") or not isinstance(row["creatorId"], str):
            plan.append({"creatorId": "unknown", "result": "failed/missing_field"})
            continue
        cid = row["creatorId"]
        address = project["directory"].get(cid, "").strip().casefold()
        if cid in seen_ids:
            result = "duplicate/duplicate_in_request"
        elif project["expired"]:
            result = "skipped/project_expired"
        elif not re.fullmatch(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+", address):
            result = "skipped/no_email"
        elif address in seen_addresses:
            result = "duplicate/duplicate_email"
        else:
            seen_addresses.add(address)
            if project.get("history", {}).get(cid) in ("queued", "sent"):
                result = "duplicate/already_queued_or_sent"
            else:
                result = "planned"
        seen_ids.add(cid)
        plan.append({"creatorId": cid, "result": result})
    if len(seen_addresses) > 200:
        raise ValueError("too_many_emails")
    return plan


def check_negotiation_items(items, deliverables):
    if not isinstance(items, list) or not isinstance(deliverables, list):
        return False
    if not items or len(items) != len(deliverables):
        return False
    # Legacy local fixtures use positional items. Named items must match in order.
    if any(isinstance(i, dict) and "deliverableId" in i for i in items):
        expected = [d.get("deliverableId") if isinstance(d, dict) else d for d in deliverables]
        actual = [i.get("deliverableId") if isinstance(i, dict) else None for i in items]
        return all(isinstance(k, str) and k.strip() for k in actual) and actual == expected
    return True


def mock_gateway(data):
    """Only this trusted fixture adapter can resolve contact information."""
    def invoke(tool_name, params):
        if not isinstance(params, dict):
            raise TypeError()
        if tool_name not in TOOLS:
            raise PermissionError(403)
        if tool_name == "screen_creators":
            rows = filter_creators(data["creators"], params)
            return [c["creatorId"] for c in rows]
        if tool_name == "plan_invite_batch":
            if set(params) - {"projectId", "creatorIds"}:
                raise PermissionError(403)
            ids = params["creatorIds"]
            if not isinstance(ids, list) or not ids or len(ids)>1000:
                raise ValueError("batch")
            if any(not isinstance(c, str) or not c.strip() or "@" in c for c in ids):
                raise ValueError("creator_id")
            return plan_invite_batch([{"creatorId": c} for c in ids], data["projects"][params["projectId"]])
        if set(params) - {"threadId","negotiationItems"}:
            raise PermissionError(403)
        items = params["negotiationItems"]
        for item in items:
            if set(item) != {"deliverableId", "proposal"} or not isinstance(item["proposal"],str) or not item["proposal"].strip():
                raise ValueError("draft")
        return check_negotiation_items(items, data["threads"][params["threadId"]]["deliverables"])
    return invoke


def call_tool(tool_name, params):
    # HTTPS replacement point: trusted gateway authenticates and resolves server data.
    data = json.loads((BASE / "fixtures" / "fixtures.json").read_text(encoding="utf-8-sig"))
    return mock_gateway(data)(tool_name, params)


def classify(status):
    if status in ("failed/drain_budget_exceeded", "drain_budget_exceeded"):
        return "可推进", "需重试，由投递服务下轮重试，勿重复建批"
    if status == "queued":
        return "可推进", "已入队，等待投递回执"
    if status == "sent":
        return "可推进", "服务端记录已发送，送达待核实"
    if status == "planned":
        return "需人确认", "请在后台核对名单和正文后确认"
    if status.startswith("duplicate/") or status in ("duplicate_email", "duplicate_in_request"):
        return "需补信息", "查原记录，本行去重"
    return "需补信息", "核对跳过原因或补齐证据"


def run(source, destination, tool=None):
    groups = {k: [] for k in CATEGORIES}
    errors = []

    def add(obj, category, evidence, action):
        cells = [str(v).replace("|", "｜").replace("\n", " ") for v in (obj, category, evidence, action)]
        groups[category].append("| " + " | ".join(cells) + " |")

    def fail(obj, code):
        errors.append(f"{obj} {code}")
        category, action = {
            "429": ("成本受限", "调用方按 Retry-After 退避"),
            "401": ("越权拒绝", "重新认证后再查"),
            "403": ("越权拒绝", "请归属人核对权限"),
        }.get(code, ("需补信息", "核对输入和服务端记录"))
        add(obj, category, code, action)

    for path in sorted(source.glob("*.json")):
        try:
            records = json.loads(path.read_text(encoding="utf-8-sig"))
            invoke = tool or call_tool
            if isinstance(records, dict) and "records" in records:
                invoke = tool or mock_gateway(records)
                records = records["records"]
            if not isinstance(records, list):
                raise ValueError("expected_array")
        except (ValueError, OSError):
            fail(path.name, "invalid_json")
            continue
        for i, row in enumerate(records, 1):
            obj = f"{path.name}:{i}"
            try:
                if not isinstance(row, dict):
                    raise TypeError()
                record_id = row["id"]
                if not isinstance(record_id,str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,100}",record_id):
                    raise ValueError("invalid_id")
                obj = record_id
                if "http" in row:
                    code = str(int(row["http"]))
                    fail(obj, code if code in ("401","403","429") else "http_error")
                    continue
                if "status" in row:
                    status = row["status"]
                    if status not in ("queued", "sent", "planned", "drain_budget_exceeded",
                                      "duplicate_email", "duplicate_in_request", "skipped", "failed", "duplicate") and not re.fullmatch(r"(?:skipped|failed|duplicate)/[a-z0-9_]{1,50}", status):
                        raise ValueError("status")
                    category, action = classify(status)
                    add(obj, category, status, action)
                    continue
                name = row["tool"]
                if name not in TOOLS:
                    fail(obj, "403")
                    continue
                result = invoke(name, row["params"])
                if name == "screen_creators":
                    add(obj, "可推进", "命中 " + ", ".join(result), "核对候选名单")
                elif name == "plan_invite_batch":
                    for n, item in enumerate(result, 1):
                        status = item["result"]
                        category, action = classify(status)
                        if status == "failed/missing_field":
                            fail(f"{obj}/{n}", "missing_field")
                            continue
                        add(f"{obj}/{n}/{item['creatorId']}", category, status, action)
                elif result:
                    add(obj, "可推进", "交付项数量一致", "可拟草稿，提交前需人工确认")
                else:
                    add(obj, "需补信息", "交付项不匹配", "逐项核对")
            except KeyError:
                fail(obj, "missing_field")
            except PermissionError as exc:
                fail(obj, "401" if exc.errno == 401 else "403")
            except ExceptionHTTP as exc:
                fail(obj, str(exc.code) if exc.code in (401, 403, 429) else "http_error")
            except (TypeError, ValueError, AttributeError, OverflowError):
                fail(obj, "invalid_input")

    lines = ["# 合作任务核对表", "", "| 对象 | 分类 | 证据 | 下一步 |", "|---|---|---|---|"]
    for group in groups.values():
        lines.extend(group)
    destination.mkdir(exist_ok=True, parents=True)
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (destination / "errors.log").write_text("".join(e + "\n" for e in errors), encoding="utf-8")
    print(f"rows={len(lines)-4} errors={len(errors)}")


if __name__ == "__main__":
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "fixtures", BASE)
