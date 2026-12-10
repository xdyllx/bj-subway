#!/usr/bin/env python3
"""抓取北京地铁官网数据，生成 docs/data.json 与 docs/tt/*.json（逐班时刻表）。"""
import json
import re
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
SCHEDULE_SRC = ROOT.parent / "beijing-subway-schedule" / "train_schedule_all"
UA = {"User-Agent": "Mozilla/5.0"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_time(s):
    """'5:09' -> 分钟数(自0点)；无效返回 None。"""
    if not s or s == "——":
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})$", s.strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h >= 24:
        h -= 24  # 末班车常有 24:xx 表示次日0点前
    return h * 60 + mi


def main():
    timeinfos = get("https://www.bjsubway.com/api/guanwang/v2/getTimeinfos")
    headways = json.loads((ROOT / "headways.json").read_text(encoding="utf-8"))["lines"]

    lines = {}
    for ln in timeinfos["data"]:
        code = ln["lineCode"]
        stations = []
        for st in ln["flTimes"]:
            # up = 终点方向(upDestName)，down = 起点方向(downStartName)。
            # 官方语义：up 列是「往 upDestName 方向」在本站的首/末班通过时间。
            s = {
                "code": st["stationCode"],
                "name": st["stationName"],
                "dest": st["upDestName"],       # A方向终点（开往）
                "destB": st["downDestName"],    # B方向终点（开往）
                "first": parse_time(st["upFirstTime"]),
                "last": parse_time(st["upLastTime"]),
                "firstB": parse_time(st["downFirstTime"]),
                "lastB": parse_time(st["downLastTime"]),
            }
            if s["first"] is not None:
                stations.append(s)
        if not stations:
            continue
        hw = headways.get(code, {"weekday": {"peak": 5, "daytime": 8}})
        lines[code] = {
            "name": ln["lineName"],
            "color": "#" + ln["lineRgbColor"],
            "headways": hw,
            # 方向标签：A = 开往 upDestName，B = 开往 downDestName
            "dirA": stations[0]["dest"],
            "dirB": stations[0]["destB"],
            "stations": stations,
        }

    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "lines": lines}
    dest = ROOT / "docs" / "data.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"OK: {len(lines)} lines -> {dest} ({dest.stat().st_size // 1024} KB)")
    build_timetables(lines)


def build_timetables(lines):
    """从上游 beijing-subway-schedule 生成逐站逐班到站时刻表 docs/tt/{code}.json。"""
    if not SCHEDULE_SRC.exists():
        print(f"WARN: 上游时刻表缺失（{SCHEDULE_SRC}），跳过，继续用间隔推算")
        return
    tt_dir = ROOT / "docs" / "tt"
    tt_dir.mkdir(exist_ok=True)
    for f in tt_dir.glob("*.json"):
        f.unlink()

    name2code = {l["name"]: code for code, l in lines.items()}
    for kind, fname in [("weekday", "schedule_weekday.json"), ("weekend", "schedule_weekend.json")]:
        up = json.loads((SCHEDULE_SRC / fname).read_text(encoding="utf-8"))
        for up_name, dirs in up.items():
            code = name2code.get(up_name)
            if not code:
                continue
            line = lines[code]
            result = {}
            for direction, trains in dirs.items():
                side = map_direction(line, trains)
                if not side:
                    continue
                for seq in trains.values():
                    for st_name, tm in seq:
                        m = parse_time(tm)
                        if m is None:
                            continue  # 6号线越行/待避标记等
                        result.setdefault(side, {}).setdefault(st_name, []).append(m)
            for side in result:
                for st_name in result[side]:
                    result[side][st_name] = sorted(set(result[side][st_name]))
            if result:
                suffix = "" if kind == "weekday" else "_we"
                out = tt_dir / f"{code}{suffix}.json"
                out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    count = len(list(tt_dir.glob("*.json")))
    total_kb = sum(f.stat().st_size for f in tt_dir.glob("*.json")) // 1024
    print(f"OK: 时刻表 {count} 个文件 -> {tt_dir} ({total_kb} KB)")


def map_direction(line, trains):
    """上游某方向 -> 'A'/'B'。站序走向优先（环线终点标签有歧义），分裂时用终点众数仲裁。"""
    idx = {s["name"]: i for i, s in enumerate(line["stations"])}
    signs = []
    for seq in trains.values():
        deltas = []
        prev = None
        for st_name, _ in seq:
            i = idx.get(st_name)
            if i is not None and prev is not None:
                deltas.append(i - prev)
            if i is not None:
                prev = i
        if deltas and sum(deltas) != 0:
            signs.append(1 if sum(deltas) > 0 else -1)
    if not signs:
        return None
    by_seq = "A" if signs.count(1) > len(signs) / 2 else "B"
    # 站序走向一致（少数派 <= 20%）时直接采用
    if min(signs.count(1), signs.count(-1)) <= len(signs) * 0.2:
        return by_seq
    # 分裂时用终点站众数仲裁
    dests = Counter(seq[-1][0] for seq in trains.values() if seq)
    if dests:
        mode_dest = dests.most_common(1)[0][0]
        if mode_dest == line["dirA"]:
            return "A"
        if mode_dest == line["dirB"]:
            return "B"
    return by_seq


if __name__ == "__main__":
    main()
