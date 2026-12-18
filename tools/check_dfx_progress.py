"""Offline consistency check for the DFX case ledger and recorded test evidence.

Run from any directory. --check-files additionally checks the local
component sources recorded in the last regression snapshot.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    by_case = {r["用例"]: r for r in rows}
    if not rows or len(by_case) != len(rows) or "" in by_case:
        raise ValueError(f"{path.name} 存在空白或重复的用例编号，或整表为空")
    return by_case


def validate(docs, check_files=False):
    sheet = load_csv(docs / "dfx-run-sheet.csv")
    ledger = load_csv(docs / "dfx-progress.csv")
    report = (docs / "dfx-progress.md").read_text(encoding="utf-8")
    baseline = (docs / "dfx-test-cases.md").read_text(encoding="utf-8")
    data = json.loads((docs / "dfx-regression.json").read_text(encoding="utf-8"))
    cases = re.findall(r"^\|(TC-DFX-\d+-\d+)\|", baseline, re.M)
    if set(sheet) != set(ledger) or Counter(cases) != Counter(ledger.keys()):
        raise ValueError("用例文档、实测空表和进度表编号不一致")
    if Counter(re.findall(r"^\|AC-\d+ · (TC-DFX-\d+-\d+)\|", report, re.M)) != Counter(cases):
        raise ValueError("进度文档中存在重复或遗漏的用例")
    counts = Counter(r["实现进度"] for r in ledger.values())
    if counts != data["counts"] or any(f"|{k}|{n}|" not in report for k, n in counts.items()):
        raise ValueError("进度分类统计不一致")
    if set(data["requirement_status"]) != {r["需求"] for r in ledger.values()}:
        raise ValueError("需求审批快照与进度表范围不一致")

    results = {(run["id"], r["case_code"]): r["status"]
               for run in data["runs"] for r in run["results"]}
    comments = defaultdict(set)
    linked = defaultdict(set)
    updates = {"TC-" + key: value for key, value in data["components"].items()
               if key.startswith("DFX-")}
    if set(updates) != {case for case, row in ledger.items() if row["本轮进度记录"]}:
        raise ValueError("本轮更新记录和证据范围不一致")
    for case, row in ledger.items():
        src = sheet[case]
        for key in ("需求", "验收项", "优先级", "主题", "场景", "环境"):
            if src[key] != row[key]:
                raise ValueError(f"{case} 与用例基线不一致的字段为 {key}")
        number, ac = case.split("-")[-2:]
        if (row["需求"], row["验收项"]) != ("REQ-DFX-" + number, f"AC-{int(ac)}"):
            raise ValueError(f"{case} 需求或验收项编号不匹配")
        if row["Cairn审批状态"] != data["requirement_status"][row["需求"]]:
            raise ValueError(f"{case} 需求审批状态与快照不符")
        if (not row["验收预期"] or row["验收预期"] != src["预期"] or not row["下一步"]
                or not row["改动或待查内容"] or row["工作项"] != data["work_item"]
                or not row["Cairn初次记录"].startswith("RCM-")):
            raise ValueError(f"{case} 缺少进度或验收依据不一致")
        comments[row["需求"]].add(row["Cairn初次记录"])
        prefix = f'|{row["验收项"]} · {case}|{row["场景"]}|{row["实现进度"]}|{row["改动或待查内容"]}|'
        if prefix not in report:
            raise ValueError(f"{case} 进度文档和 CSV 不符")
        if case in updates:
            item = updates[case]
            commits = item["commits"]
            if not commits or any(data["repositories"][repo]["head"] != sha
                                  for repo, sha in commits.items()):
                raise ValueError(f"{case} 关联提交与子仓快照不符")
            expected = {
                "证据索引": case[3:], "更新日期": item["date"],
                "本轮进度记录": item["receipt"], "实现进度": item["phase"],
                "代码复核位置": "、".join(item["files"]),
                "改动或待查内容": item["change"], "本轮验证": item["test"],
                "实机缺口": item["remaining"],
                "本轮提交": "、".join(f"{repo} {sha[:10]}" for repo, sha in commits.items()),
            }
            for key, value in expected.items():
                if not value or row[key] != value:
                    raise ValueError(f"{case} 的{key}与本轮证据不符")
            detail = f'{row["本轮验证"]}<br>{row["本轮提交"]}|{row["实机缺口"]}<br>'
            if prefix + detail not in report or not item["receipt"].startswith("RCM-"):
                raise ValueError(f"{case} 本轮进度与文档或评论记录不符")
        if row["证据索引"] == "—":
            if not row["代码复核位置"] or not row["代码复核记录"].startswith("RCM-"):
                raise ValueError(f"{case} 缺少核查记录")
        elif set(row["证据索引"].split("、")) - data["components"].keys():
            raise ValueError(f"{case} 组件证据索引无效")
        runs = row["Cairn运行"].split("、") if row["Cairn运行"] else []
        if row["用例执行"] == "未执行":
            if runs or row["实现进度"] == "回放通过":
                raise ValueError(f"{case} 未执行却记录了运行或通过")
        elif not runs or any((run, case) not in results for run in runs):
            raise ValueError(f"{case} 缺少对应运行结果")
        elif row["用例执行"] == "离线通过":
            if results[runs[-1], case] != "passed" or row["实现进度"] != "回放通过":
                raise ValueError(f"{case} 缺少通过证据或进度不符")
        else:
            raise ValueError(f"{case} 未定义的用例执行状态")
        for issue in filter(None, row["缺陷编号"].split("、")):
            linked[issue].add(case)
    if any(len(ids) != 1 for ids in comments.values()) or len(set.union(*comments.values())) != len(comments):
        raise ValueError("需求与初次进度记录未一一对应")
    if linked != {k: set(v) for k, v in data["issues"].items()}:
        raise ValueError("缺陷与用例的关联不一致")

    if check_files:
        for repo, snapshot in data["repositories"].items():
            for name, expected in snapshot["local_files_sha256"].items():
                path = docs.parent / repo / name
                if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    raise ValueError(f"{repo}/{name} 已变化，请复测后更新证据")
    return f"{len(comments)} 条需求，{len(ledger)} 个用例，{len(linked)} 个关联缺陷，{dict(counts)}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-files", action="store_true", help="同时核对本地改动文件的 SHA-256")
    try:
        print(validate(ROOT / "docs", parser.parse_args().check_files))
    except (OSError, KeyError, ValueError) as exc:
        sys.exit(f"DFX 进度检查失败，{exc}")
