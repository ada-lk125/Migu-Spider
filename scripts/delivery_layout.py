"""Publish one verified snapshot with separate teacher and audit views."""

from __future__ import annotations

import csv
from contextlib import contextmanager
import fcntl
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from metrics import CHINESE
from sources import EVIDENCE, LEADERBOARD_ENTITIES, ROOT, csv_rows, digest, leaderboard_columns

TEACHER = "当前交付"
AUDIT = "审核资料"
MANIFEST = "批次清单.json"
ATTACHMENTS = frozenset((*LEADERBOARD_ENTITIES, "验收报告.md"))
TEACHER_REVIEW_METRICS = {
    "球队统计榜.csv": {"team_possession", "team_successful_interceptions", "team_successful_clearances"},
    "球员统计榜.csv": {"player_goals", "player_assists", "player_key_passes"},
}


def complete_batch(folder):
    resolved = folder.resolve()
    if resolved.name not in {TEACHER, AUDIT}:
        return resolved
    if (resolved.parent / MANIFEST).is_file():
        return resolved.parent
    audit = resolved.parent / AUDIT
    if (audit / MANIFEST).is_file():
        return audit
    return resolved


def active_batch():
    return complete_batch(ROOT / TEACHER)


def batch_revision(folder):
    manifest = folder / MANIFEST
    return digest(manifest) if manifest.is_file() else None


def copy_batch(source, dest):
    for item in source.iterdir():
        if item.is_file() and item.name != ".DS_Store":
            shutil.copy2(item, dest / item.name)


def localize_teacher_tables(stage):
    for name in LEADERBOARD_ENTITIES:
        path = stage / name
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            fields = next(reader)
            rows = list(reader)
        if any(len(row) != len(fields) for row in rows):
            raise ValueError(f"Unexpected number of fields in {name}")
        columns = leaderboard_columns(name)
        translated = fields if all(field in columns.values() for field in fields) else [columns[field] for field in fields]
        if len(set(translated)) != len(fields):
            raise ValueError(f"Duplicate translated columns in {name}")
        kept = [index for index in range(len(fields)) if not rows or any(row[index].strip() for row in rows)]
        if translated == fields and len(kept) == len(fields):
            continue
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([translated[index] for index in kept])
            writer.writerows([row[index] for index in kept] for row in rows)


def export_teacher_statistics(stage, teacher):
    added = {}
    for name, metrics in TEACHER_REVIEW_METRICS.items():
        approved = csv_rows(stage / name)
        review = [row for row in csv_rows(stage / f"待复核{name}") if row["metric"] in metrics]
        rows = approved + review
        keys = {(row["league"], row["season"], row["metric"], row["entity_id"]) for row in rows}
        if len(keys) != len(rows):
            raise ValueError(f"Duplicate statistics in the teacher attachment: {name}")
        fields = list(dict.fromkeys(field for row in rows for field in row))
        fields.insert(fields.index("metric"), "metric_name")
        with (teacher / name).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows({**row, "metric_name": CHINESE[row["metric"]]} for row in rows)
        added[name] = len(review)
    localize_teacher_tables(teacher)
    return added


def _prepare_views(stage):
    (stage / ".DS_Store").unlink(missing_ok=True)
    files = {path.name for path in stage.iterdir() if path.is_file()}
    if not ATTACHMENTS <= files or MANIFEST not in files:
        raise ValueError("Teacher attachments or batch manifest are missing")
    localize_teacher_tables(stage)
    notes = ROOT / AUDIT / "来源与口径.md"
    if notes.is_file() and notes.name not in files:
        shutil.copy2(notes, stage / notes.name)
        files.add(notes.name)

    teacher = stage / TEACHER
    teacher.mkdir()
    for name in ATTACHMENTS - TEACHER_REVIEW_METRICS.keys():
        os.link(stage / name, teacher / name)
    added = export_teacher_statistics(stage, teacher)

    report = stage / "验收报告.md"
    contents = report.read_text(encoding="utf-8")
    for field in ("team_name_zh", "team_aliases"):
        contents = contents.replace(f"`{field}`", f"`{leaderboard_columns('球队积分榜.csv')[field]}`")
    contents = re.sub(r"(?<=\]\()([^()/]+\.(?:csv|json|md))(?=\))",
                      lambda match: f"../{AUDIT}/{match[1]}" if match[1] in files - ATTACHMENTS else match[1], contents)
    for target in re.findall(r"\]\(\.\./审核资料/([^()]+)\)", contents):
        if target not in files - ATTACHMENTS:
            raise ValueError(f"Missing audit attachment referenced in report: {target}")
    description = (f"随表提交的待核数据包括 {added['球员统计榜.csv']:,} 条球员记录和 "
                   f"{added['球队统计榜.csv']:,} 条球队记录。"
                   "逐行保留原有的「数据核验状态」和来源。成功拦截与成功解围采用普通拦截、普通解围的口径。")
    if "\n随表提交的待核数据包括 " in contents:
        contents = re.sub(r"(?m)^随表提交的待核数据包括 .*", description, contents)
    else:
        contents = contents.replace("## 交付范围\n", f"## 交付范围\n\n{description}\n", 1)
    report.write_text(contents, encoding="utf-8")

    audit = stage / AUDIT
    audit.mkdir()
    for name in sorted(files):
        os.link(stage / name, audit / name)

    manifest_file = stage / MANIFEST
    manifest = json.loads(manifest_file.read_bytes())
    manifest["outputs"] = {name: digest(stage / name) for name in sorted(files - {MANIFEST})}
    manifest["teacher_outputs"] = {name: digest(teacher / name) for name in sorted(ATTACHMENTS)}
    manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


@contextmanager
def publication_lock(root=ROOT):
    with (root / ".交付发布锁").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def verify_files(folder, checksums):
    for name, expected in checksums.items():
        if digest(folder / name) != expected:
            raise ValueError(f"Published file hash differs: {name}")


def replace_delivery_views(root, teacher, audit, validate):
    """Install verified directory trees and restore both previous views on failure."""
    views = ((root / TEACHER, teacher), (root / AUDIT, audit))
    for public, staged in views:
        if not staged.is_dir() or staged.is_symlink():
            raise ValueError(f"Expected staged directory: {staged}")
        if public.exists() and not public.is_dir():
            raise ValueError(f"Expected delivery directory: {public}")
    with tempfile.TemporaryDirectory(prefix=".正在切换交付-", dir=root) as work:
        backup = Path(work)
        moved = []
        installed = []
        try:
            for public, staged in views:
                if public.exists() or public.is_symlink():
                    previous = backup / public.name
                    public.rename(previous)
                    moved.append((public, previous))
                staged.rename(public)
                installed.append((public, staged))
            validate()
        except BaseException:
            for public, staged in reversed(installed):
                public.rename(staged)
            for public, previous in reversed(moved):
                previous.rename(public)
            raise


def publish(stage, expected_revision):
    manifest = _prepare_views(stage)
    with publication_lock():
        if batch_revision(active_batch()) != expected_revision:
            raise ValueError("Current delivery changed while the new snapshot was being verified")
        audit = stage / AUDIT
        if EVIDENCE.is_dir():
            shutil.copytree(EVIDENCE, audit / EVIDENCE.name)

        def validate():
            verify_files(ROOT / TEACHER, manifest["teacher_outputs"])
            verify_files(ROOT / AUDIT, manifest["outputs"])

        replace_delivery_views(ROOT, stage / TEACHER, audit, validate)
    return ROOT
