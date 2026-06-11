"""Profile rendering, snapshotting, and incremental diff helpers."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import EmployeeProfile, ProfileDelta, ProfileDeltaDocument


def build_profile_snapshot(profiles: list[EmployeeProfile]) -> dict[str, Any]:
    """Build a stable employee snapshot with canonical profile hashes."""
    employees: dict[str, dict[str, Any]] = {}
    for profile in profiles:
        payload = profile.to_snapshot_payload()
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        employees[profile.employee_id] = {
            "employee_name": profile.employee_name,
            "document_title": f"employee_{profile.employee_id}.txt",
            "profile_hash": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
            "profile_payload": payload,
        }
    return {"employees": employees}


def detect_profile_delta(
    current_snapshot: dict[str, Any], previous_snapshot: dict[str, Any] | None
) -> ProfileDelta:
    """Compare two employee snapshots and report changed, deleted, and unchanged ids."""
    previous_employees = (previous_snapshot or {}).get("employees", {})
    current_employees = current_snapshot.get("employees", {})

    changed_employee_ids: list[str] = []
    unchanged_employee_ids: list[str] = []

    for employee_id, current_entry in sorted(current_employees.items()):
        previous_entry = previous_employees.get(employee_id)
        if previous_entry is None:
            changed_employee_ids.append(employee_id)
            continue
        if previous_entry.get("profile_hash") != current_entry.get("profile_hash"):
            changed_employee_ids.append(employee_id)
            continue
        unchanged_employee_ids.append(employee_id)

    deleted_employee_ids = sorted(
        employee_id
        for employee_id in previous_employees
        if employee_id not in current_employees
    )

    return ProfileDelta(
        changed_employee_ids=sorted(changed_employee_ids),
        deleted_employee_ids=deleted_employee_ids,
        unchanged_employee_ids=sorted(unchanged_employee_ids),
    )


def render_employee_profile(profile: EmployeeProfile) -> str:
    """Render a canonical employee profile text file for GraphRAG ingestion."""
    lines = [
        "文档类型：employee_profile",
        f"员工编号：{profile.employee_id}",
        f"员工姓名：{_text(profile.employee_name)}",
        f"所属组织：{_text(profile.org_name)}",
        f"性别：{_text(profile.gender)}",
        f"年龄：{_text(profile.age)}",
        f"年龄分段：{_text(profile.age_band)}",
        f"出生日期：{_text(profile.birth_date)}",
        f"入司日期：{_text(profile.hire_date)}",
        f"司龄年数：{_text(_format_float(profile.tenure_years))}",
        f"婚姻状况：{_text(profile.marital_status)}",
        f"籍贯：{_text(profile.native_place)}",
        f"民族：{_text(profile.ethnicity)}",
        f"政治面貌：{_text(profile.political_status)}",
        f"是否涉密：{_text(profile.confidential_flag)}",
        f"当前中心：{_text(profile.current_center_name)}",
        f"当前组织架构：{_text(profile.current_org_path)}",
        f"当前末级组织单元：{_text(profile.current_org_unit_name)}",
        f"教育经历数量：{len(profile.educations)}",
        f"工作经历数量：{len(profile.work_experiences)}",
        f"职称数量：{len(profile.titles)}",
        f"职业资格数量：{len(profile.qualifications)}",
        f"项目经历数量：{len(profile.projects)}",
        "",
        "事实清单：",
        (
            "事实：员工属于组织；"
            f"员工编号={profile.employee_id}；组织名称={_text(profile.org_name)}"
        ),
    ]
    if profile.current_org_path:
        lines.append(
            "事实：员工当前组织架构；"
            f"员工编号={profile.employee_id}；"
            f"组织名称={_text(profile.org_name)}；"
            f"中心={_text(profile.current_center_name)}；"
            f"组织架构={_text(profile.current_org_path)}；"
            f"末级组织单元={_text(profile.current_org_unit_name)}；"
            f"层级路径={'/'.join(profile.current_org_path_levels)}"
        )

    _extend_fact_lines(
        lines,
        profile.educations,
        "教育经历",
        "教育经历",
        {
            "开始日期": "入学时间",
            "结束日期": "毕业时间",
            "学校": "毕业学校",
            "学校类型": "学校类型",
            "专业": "专业",
            "学历": "学历",
            "学历形式": "学历形式",
            "学习方式": "学习方式",
            "最高学历标记": "最高学历",
        },
    )
    _extend_fact_lines(
        lines,
        profile.work_experiences,
        "工作经历",
        "工作经历",
        {
            "开始日期": "开始时间",
            "结束日期": "结束时间",
            "单位名称": "名称",
            "任职职务": "角色",
            "工作描述": "描述",
        },
        item_label_key="经历类型",
    )
    _extend_fact_lines(
        lines,
        profile.titles,
        "职称",
        "职称信息",
        {
            "职称级别": "职称级别",
            "职称内容": "职称内容",
        },
    )
    _extend_fact_lines(
        lines,
        profile.qualifications,
        "职业资格",
        "职业资格",
        {
            "获取时间": "获取时间",
            "授予单位": "授予单位",
            "资质名称": "资质名称",
            "资质级别": "资质级别",
        },
        item_label_key="资质类型",
    )
    _extend_fact_lines(
        lines,
        profile.projects,
        "项目经历",
        "项目经历",
        {
            "项目名称": "项目名称",
            "担任角色": "角色",
            "开始时间": "开始时间",
            "结束时间": "结束时间",
            "主要职责": "描述",
        },
    )
    _extend_fact_lines(
        lines,
        profile.honors,
        "荣誉奖惩",
        "荣誉奖惩",
        {
            "发生时间": "发生时间",
            "内容": "内容",
            "级别": "级别",
            "授予单位": "授予单位",
        },
        item_label_key="记录类型",
    )
    _extend_fact_lines(
        lines,
        profile.social_relations,
        "社会关系",
        "社会关系",
        {
            "姓名": "姓名",
            "与本人关系": "与本人关系",
            "工作单位": "工作单位",
            "联系电话": "联系电话",
        },
    )
    _extend_fact_lines(
        lines,
        profile.contracts,
        "合同",
        "合同信息",
        {
            "开始日期": "开始日期",
            "结束日期": "结束日期",
            "合同编号": "合同编号",
            "合同类别": "合同类别",
            "合同期限": "合同期限",
            "合同状态": "合同状态",
            "甲方单位": "甲方单位",
        },
    )
    _extend_fact_lines(
        lines,
        profile.performance_records,
        "绩效记录",
        "绩效记录",
        {
            "考核年份": "考核年份",
            "考核结果": "考核结果",
            "主管评价": "主管评价",
        },
    )
    _extend_fact_lines(
        lines,
        profile.change_records,
        "人事变动",
        "人事变动",
        {
            "开始日期": "开始日期",
            "结束日期": "结束日期",
            "变动类型": "变动类型",
            "变动原因": "变动原因",
            "部门": "部门",
            "用工关系状态": "用工关系状态",
            "职位": "职位",
        },
    )

    return "\n".join(lines) + "\n"


def write_profile_delta(
    delta: ProfileDelta,
    output_path: Path,
    *,
    run_id: str,
    snapshot_path: Path,
    previous_snapshot_path: Path | None = None,
) -> ProfileDeltaDocument:
    """Write the employee delta document for downstream strict update consumers."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    document = ProfileDeltaDocument(
        run_id=run_id,
        changed_employee_ids=sorted(delta.changed_employee_ids),
        deleted_employee_ids=sorted(delta.deleted_employee_ids),
        unchanged_employee_ids=sorted(delta.unchanged_employee_ids),
        snapshot_path=str(snapshot_path),
        previous_snapshot_path=str(previous_snapshot_path) if previous_snapshot_path else None,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
    output_path.write_text(
        json.dumps(document.to_payload(), ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return document


def write_profile_artifacts(
    profiles: list[EmployeeProfile],
    output_dir: Path,
    metadata_path: Path,
    snapshot_path: Path,
) -> dict[str, Any]:
    """Write employee profile texts, metadata JSONL, and the current snapshot."""
    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_rows: list[dict[str, Any]] = []

    for profile in profiles:
        file_path = output_dir / f"employee_{profile.employee_id}.txt"
        file_path.write_text(render_employee_profile(profile), encoding="utf-8-sig")
        metadata_rows.append(
            {
                "employee_id": profile.employee_id,
                "employee_name": profile.employee_name,
                "org_names": profile.org_name,
                "doc_type": "employee_profile",
                "source": "mysql",
                "education_count": len(profile.educations),
                "work_count": len(profile.work_experiences),
                "title_count": len(profile.titles),
                "certificate_count": len(profile.qualifications),
                "project_count": len(profile.projects),
                "output_file": str(file_path),
            }
        )

    metadata_path.write_text(
        "\n".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) for row in metadata_rows
        )
        + ("\n" if metadata_rows else ""),
        encoding="utf-8",
    )
    snapshot = build_profile_snapshot(profiles)
    snapshot_path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return snapshot


def _extend_fact_lines(
    lines: list[str],
    records: list[dict[str, Any]],
    empty_label: str,
    default_item_label: str,
    field_mapping: dict[str, str],
    item_label_key: str | None = None,
) -> None:
    if not records:
        lines.append(f"事实：员工没有{empty_label}信息。")
        return

    for index, record in enumerate(records, start=1):
        item_label = default_item_label
        if item_label_key:
            item_label = _text(record.get(item_label_key), default_item_label)
        segments = [f"事实：{item_label}", f"序号={index}"]
        for output_key, input_key in field_mapping.items():
            segments.append(f"{output_key}={_text(record.get(input_key))}")
        lines.append("；".join(segments))


def _text(value: Any, default: str = "未填写") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or default
    return str(value)


def _format_float(value: float | None) -> str | None:
    if value is None:
        return None
    return f"{value:.2f}"
