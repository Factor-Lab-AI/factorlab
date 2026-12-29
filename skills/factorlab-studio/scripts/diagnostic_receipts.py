"""Build an attributable delivery note from four already verified diagnosis receipts."""

from __future__ import annotations

from acceptance import same_json
from verify_project import SHA256, require


def _digest(value: object) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def _releases(value: object) -> bool:
    return isinstance(value, dict) and bool(value) and all(
        isinstance(k, str) and k and _digest(v) for k, v in value.items()
    )


def _check_studio(record: dict, scope: str, verified: dict) -> None:
    require(record.get("scope") == scope and all(
        record.get(k) == verified[k] for k in ("project_id", "run_id", "source_sha256")
    ), "RUN_MISMATCH", scope)
    require(_releases(record.get("releases")) and record["releases"].keys() == verified["releases"].keys(),
            "RELEASE_MISMATCH", scope)
    require(all(type(record.get(k)) is int for k in ("events", "nav_rows", "fills", "traced_fills"))
            and record["events"] == record["nav_rows"] > 0
            and record["fills"] == record["traced_fills"] == verified["fills"], "REPLAY_MISMATCH", scope)


def receipt_summary(index: dict, verified: dict, preflight: dict, published: dict) -> str:
    """Check the common bindings while reporting each value only from its owning file."""
    require(all(isinstance(item, dict) for item in (index, verified, preflight, published)),
            "INVALID_RECEIPT", "diagnose")
    project = index.get("project_id")
    rid = index.get("run_id")
    runs = index.get("runs")
    require(isinstance(project, str) and bool(project) and _digest(rid)
            and isinstance(runs, dict) and rid in runs
            and all(_digest(k) and _digest(v) for k, v in runs.items()), "RUN_MISMATCH", "index")
    source = verified.get("source_sha256")
    releases = verified.get("releases")
    fills = verified.get("fills")
    require(verified.get("project_id") == project and verified.get("run_id") == rid
            and _digest(source) and _releases(releases), "RUN_MISMATCH", "verify")
    require(type(fills) is int and fills >= 0, "INVALID_FILL_COUNT", "verify")

    _check_studio(preflight, "preflight", verified)
    _check_studio(published, "published", verified)
    require(preflight["events"] == published["events"], "REPLAY_MISMATCH", "preflight")
    require(same_json(published["releases"], releases), "RELEASE_MISMATCH", "published")
    match = "相同" if same_json(preflight["releases"], releases) else "不同"
    return "\n".join((
        "artifacts/current.json 仅作索引，已核对项目标识、当前运行编号及对应的 runs 索引项。",
        f"verify.json 精确验证了运行编号 {rid}，来源摘要 {source}，正式发布摘要共 {len(releases)} 项，成交 {fills} 笔。",
        "published.json 的运行编号、来源摘要、发布摘要和成交笔数与正式验证相符。"
        f"该文件记录 {published['events']} 个事件、{published['nav_rows']} 条净值和 {published['traced_fills']} 笔追溯成交。",
        f"preflight.json 来自隔离重算，运行编号与正式版相同，两套发布摘要{match}。",
    ))
