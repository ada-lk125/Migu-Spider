"""Inline the verified names in leaderboard rows and reconstruct the query index."""

from __future__ import annotations

import json

from backfill import write_csv
from sources import csv_reader, csv_rows

LEGACY_NAMES = "中文实体映射.csv"
NAME_TABLES = {
    "球队积分榜.csv": ("team", "team_id"),
    "球队统计榜.csv": ("team", "entity_id"),
    "待复核球队统计榜.csv": ("team", "entity_id"),
    "球员统计榜.csv": ("player", "entity_id"),
    "待复核球员统计榜.csv": ("player", "entity_id"),
}
NAME_FIELDS = {
    "original_name": "name_original",
    "project_entity_id": "name_project_id",
    "source_ids": "name_source_ids",
    "team_ids": "name_team_ids",
    "status": "name_status",
    "evidence": "name_evidence",
    "internal_status": "name_internal_status",
}


def columns_for(subject):
    return {"chinese_name": f"{subject}_name_zh", "aliases": f"{subject}_aliases", **NAME_FIELDS}


def entity_key(row, subject, identity):
    return row["league"], row["season"], subject, row[identity]


def inline_names(folder, names):
    index = {entity_key(row, row["subject"], "entity_id"): row for row in names}
    if len(index) != len(names):
        raise ValueError("Duplicate localized entity keys")
    assigned = set()
    for filename, (subject, identity) in NAME_TABLES.items():
        path = folder / filename
        rows = csv_rows(path)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            fields = csv_reader(handle, filename).fieldnames or []
        columns = columns_for(subject)
        for row in rows:
            key = entity_key(row, subject, identity)
            localized = index.get(key)
            if localized is None and subject == "team":
                raise ValueError(f"Missing localized club {key} in {filename}")
            if localized is not None:
                assigned.add(key)
            row.update({output: (localized or {}).get(source, "") for source, output in columns.items()})
            league = index.get((row["league"], row["season"], "league", row["league"]))
            row["league_name_zh"] = (league or {}).get("chinese_name", "")
        inserted = ["league_name_zh", *columns.values()]
        write_csv(path, list(dict.fromkeys([*fields, *inserted])), rows)
    residual = [row for key, row in index.items() if key not in assigned]
    if any(row["subject"] == "team" for row in residual):
        raise ValueError("Some localized teams have no standing or statistics row")
    return residual


def embedded_name_records(folder, residual, season=None, leagues=None):
    def applies(row):
        return (season is None or row["season"] == season) and (leagues is None or row["league"] in leagues)

    records = {entity_key(row, row["subject"], "entity_id"): row for row in residual if applies(row)}
    for filename, (subject, identity) in NAME_TABLES.items():
        if subject == "team" and filename != "球队积分榜.csv":
            continue
        columns = columns_for(subject)
        for row in csv_rows(folder / filename):
            if not applies(row) or not row.get("name_status"):
                continue
            key = entity_key(row, subject, identity)
            if key not in records:
                records[key] = {"league":row["league"], "season":row["season"], "subject":subject,
                                "entity_id":row[identity], "internal_id":row.get("internal_team_id", row.get("internal_entity_id", "")),
                                **{target:row.get(origin, "") for target, origin in columns.items()}}
    return list(records.values())


def manifest_names(folder):
    manifest = folder / "批次清单.json"
    if not manifest.is_file():
        return None
    return json.loads(manifest.read_bytes()).get("name_lookup")
