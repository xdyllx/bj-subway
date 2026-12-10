#!/usr/bin/env python3
"""从 Beijing-Subway-Tools 的 JSON5 数据生成 docs/tt/*.json（与既有前端格式兼容）。

用法：先跑 build.py（生成 data.json），再跑本脚本（覆盖 docs/tt/）。
"""
import json
import re
from pathlib import Path

import json5

ROOT = Path(__file__).parent
SRC = ROOT.parent / "Beijing-Subway-Tools" / "data" / "beijing"

# 上游文件名（不含 .json5）-> 官方 lineCode
LINE_FILES = {
    "line1": "01", "line2": "02", "line3": "03", "line4": "04", "line5": "05",
    "line6": "06", "line7": "07", "line8": "08", "line9": "09", "line10": "10",
    "line11": "11", "line12": "12", "line13": "13", "line14": "14", "line15": "15",
    "line16": "16", "line17": "17", "line18": "73", "line19": "19",
    "changping-line": "94", "fangshan-line": "95", "xijiao-line": "89",
    "yanfang-line": "92", "line-s1": "91", "yizhuang-line": "96",
    "capital-airport-express": "98", "daxing-airport-express": "88",
}


def parse_json5(text):
    return json5.loads(text)


def to_min(hhmm):
    h, m = hhmm.split(":")
    v = int(h) * 60 + int(m)
    return v - 1440 if v >= 1440 else v


def expand_delta(arr):
    out = []
    for item in arr:
        if isinstance(item, list):
            n, sub = item
            out.extend(expand_delta(sub) * n)
        else:
            out.append(item)
    return out


def schedule_times(spec):
    if "trains" in spec:  # simple format：显式时刻列表
        return [to_min(t) for t in spec["trains"]]
    t = to_min(spec["first_train"])
    out = [t]
    for d in expand_delta(spec["delta"]):
        t += d  # delta 逐班累加
        out.append(t)
    return out


def station_key(name):
    return re.sub(r"\(\d+号线\)", "", name)


def resolve_tt(data, st_name, up_dir, group):
    """某站某方向某日期组 -> 排序去重后的到站分钟列表；处理 derive_from。"""
    node = data.get("timetable", {}).get(st_name, {}).get(up_dir, {}).get(group)
    if node is None:
        return []
    times = []
    if "derive_from" in node:
        d = node["derive_from"]
        base = resolve_tt(data, d.get("station", st_name), d["name"], group)
        off = d.get("offset", 0)
        times.extend(t + off for t in base)
    for spec in node.get("schedule", []):
        times.extend(schedule_times(spec))
    return sorted(set(times))


def convert_line(our_line, data):
    """-> {日期组: {'A': {站: [分钟]}, 'B': {站: [分钟]}}，方向按上游 reversed 标记。"""
    our_sts = {s["name"] for s in our_line["stations"]}
    up_dirs = data.get("train_routes", {})
    # 日期组归并：weekday ⊆ 工作日 -> 平日；周六/周日 -> 周末（合并）；否则落平日
    wd_group = None
    we_groups = []
    for gname, g in data.get("date_groups", {}).items():
        days = set(g.get("weekday", []))
        if days and days <= {1, 2, 3, 4, 5}:
            wd_group = wd_group or gname
        elif days and days <= {6, 7}:
            we_groups.append(gname)
    if not wd_group:
        return {}
    groups = {"工作日": [wd_group], "双休日": we_groups or [wd_group]}
    out = {}
    for our_group, src_groups in groups.items():
        sides = {"A": {}, "B": {}}
        for up_dir, route_cfg in up_dirs.items():
            side = "B" if route_cfg.get("reversed") else "A"
            for st in data["stations"]:
                key = station_key(st["name"])
                if key not in our_sts:
                    continue
                times = []
                for g in src_groups:
                    times.extend(resolve_tt(data, st["name"], up_dir, g))
                if times:
                    cur = sides[side].setdefault(key, [])
                    sides[side][key] = sorted(set(cur + times))
        out[our_group] = {s: v for s, v in sides.items() if v}
    return out


def convert_all():
    ours = json.loads((ROOT / "docs" / "data.json").read_text(encoding="utf-8"))
    tt_dir = ROOT / "docs" / "tt"
    tt_dir.mkdir(exist_ok=True)
    for f in tt_dir.glob("*.json"):
        f.unlink()  # 清空旧文件，避免新旧数据源混杂
    count = 0
    for fname, code in sorted(LINE_FILES.items()):
        f = SRC / f"{fname}.json5"
        if not f.exists() or code not in ours["lines"]:
            print(f"skip: {fname} (文件缺失或无官方线路 {code})")
            continue
        data = parse_json5(f.read_text(encoding="utf-8"))
        converted = convert_line(ours["lines"][code], data)
        for group, suffix in [("工作日", ""), ("双休日", "_we")]:
            out = converted.get(group) or {}
            if not out:
                continue
            (tt_dir / f"{code}{suffix}.json").write_text(
                json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            count += 1
    print(f"OK: {count} 个时刻表文件 -> {tt_dir}")


if __name__ == "__main__":
    convert_all()
