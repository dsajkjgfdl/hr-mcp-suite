from __future__ import annotations

from byog_graphrag.cleaners import clean_text
from byog_graphrag.models import EntityRow, RelationshipRow, TextUnitRow
from byog_graphrag.text_unit_mapper import build_org_unit_link_text_unit_id

WEIGHTS = {
    "current_org": 10.0,
    "current_org_unit": 9.5,
    "org_unit_contains": 9.25,
    "current_department": 9.0,
    "current_position": 8.0,
    "project": 7.0,
    "education": 6.0,
    "historical_work": 5.0,
}


def build_relationship_rows(
    graph: dict[str, list[dict[str, object]]],
    entity_lookup: dict[str, EntityRow],
    text_units: list[TextUnitRow] | None = None,
) -> list[RelationshipRow]:
    text_units = text_units or []
    rows: list[RelationshipRow] = []
    education_unit_ids: dict[tuple[str, str], str] = {}
    for detail in graph.get("education_details", []):
        education_key = clean_text(detail.get("education_key"))
        employee_id = clean_text(detail.get("employee_id"))
        school_name = clean_text(detail.get("school_name"))
        if education_key and employee_id and school_name:
            education_unit_ids[(employee_id, school_name)] = f"tu:education:{education_key}"

    project_unit_ids: dict[tuple[str, str], str] = {}
    for detail in graph.get("project_details", []):
        project_key = clean_text(detail.get("project_key"))
        employee_id = clean_text(detail.get("employee_id"))
        project_name = clean_text(detail.get("project_name"))
        if project_key and employee_id and project_name:
            project_unit_ids[(employee_id, project_name)] = f"tu:project:{project_key}"

    change_unit_ids: dict[str, list[str]] = {}
    for detail in graph.get("employment_change_details", []):
        change_key = clean_text(detail.get("change_key"))
        employee_id = clean_text(detail.get("employee_id"))
        if change_key and employee_id:
            change_unit_ids.setdefault(employee_id, []).append(f"tu:change:{change_key}")

    for employee in graph.get("employees", []):
        employee_id = clean_text(employee.get("employee_id"))
        employee_name = clean_text(employee.get("employee_name")) or employee_id
        if not employee_id or not employee_name:
            continue

        source = f"EMPLOYEE:{employee_name}({employee_id})"
        org_name = clean_text(employee.get("current_org_name"))
        department_name = clean_text(employee.get("current_department_name"))
        position_name = clean_text(employee.get("current_position_name"))
        org_unit_path = clean_text(employee.get("current_org_unit_path"))

        if org_name and f"ORGANIZATION:{org_name}" in entity_lookup:
            rows.append(
                RelationshipRow(
                    id=f"rel:current_org:{employee_id}",
                    source=source,
                    target=f"ORGANIZATION:{org_name}",
                    description="employee currently belongs to the organization",
                    weight=WEIGHTS["current_org"],
                    text_unit_ids=[f"tu:employee:{employee_id}"],
                )
            )

        if org_unit_path and f"ORG_UNIT:{org_unit_path}" in entity_lookup:
            rows.append(
                RelationshipRow(
                    id=f"rel:current_org_unit:{employee_id}",
                    source=source,
                    target=f"ORG_UNIT:{org_unit_path}",
                    description="employee is currently assigned to the organization unit",
                    weight=WEIGHTS["current_org_unit"],
                    text_unit_ids=[f"tu:employee:{employee_id}"],
                )
            )

        if org_name and department_name and f"DEPARTMENT:{department_name}@{org_name}" in entity_lookup:
            rows.append(
                RelationshipRow(
                    id=f"rel:current_department:{employee_id}",
                    source=source,
                    target=f"DEPARTMENT:{department_name}@{org_name}",
                    description="employee currently belongs to the department",
                    weight=WEIGHTS["current_department"],
                    text_unit_ids=sorted(set([f"tu:employee:{employee_id}", *change_unit_ids.get(employee_id, [])])),
                )
            )

        if org_name and position_name and f"POSITION:{position_name}@{org_name}" in entity_lookup:
            rows.append(
                RelationshipRow(
                    id=f"rel:current_position:{employee_id}",
                    source=source,
                    target=f"POSITION:{position_name}@{org_name}",
                    description="employee currently holds the position",
                    weight=WEIGHTS["current_position"],
                    text_unit_ids=sorted(set([f"tu:employee:{employee_id}", *change_unit_ids.get(employee_id, [])])),
                )
            )

    for link in graph.get("org_unit_links", []):
        parent_key = clean_text(link.get("parent_key")) or clean_text(link.get("parent_path"))
        child_key = clean_text(link.get("child_key")) or clean_text(link.get("child_path"))
        if not parent_key or not child_key:
            continue
        source = f"ORG_UNIT:{parent_key}"
        target = f"ORG_UNIT:{child_key}"
        if source not in entity_lookup or target not in entity_lookup:
            continue
        rows.append(
            RelationshipRow(
                id=f"rel:org_unit_contains:{parent_key}:{child_key}",
                source=source,
                target=target,
                description="organization unit contains child organization unit",
                weight=WEIGHTS["org_unit_contains"],
                text_unit_ids=[build_org_unit_link_text_unit_id(parent_key, child_key)],
            )
        )

    for record in graph.get("education_links", []):
        employee_id = clean_text(record.get("employee_id"))
        employee_name = clean_text(record.get("employee_name")) or employee_id
        school_name = clean_text(record.get("school_name"))
        major = clean_text(record.get("major"))
        degree = clean_text(record.get("degree"))
        if not employee_id or not employee_name or not school_name:
            continue
        target = f"SCHOOL:{school_name}"
        if target not in entity_lookup:
            continue

        description = "employee studied at the school"
        if major:
            description = f"{description}; major={major}"
        if degree:
            description = f"{description}; degree={degree}"

        rows.append(
            RelationshipRow(
                id=f"rel:education:{employee_id}:{school_name}",
                source=f"EMPLOYEE:{employee_name}({employee_id})",
                target=target,
                description=description,
                weight=WEIGHTS["education"],
                text_unit_ids=[education_unit_ids[(employee_id, school_name)]]
                if (employee_id, school_name) in education_unit_ids
                else [],
            )
        )

    for record in graph.get("project_links", []):
        employee_id = clean_text(record.get("employee_id"))
        employee_name = clean_text(record.get("employee_name")) or employee_id
        project_name = clean_text(record.get("project_name"))
        role_name = clean_text(record.get("role_name"))
        if not employee_id or not employee_name or not project_name:
            continue
        target = f"PROJECT:{project_name}"
        if target not in entity_lookup:
            continue

        description = "employee participated in the project"
        if role_name:
            description = f"{description}; role={role_name}"

        rows.append(
            RelationshipRow(
                id=f"rel:project:{employee_id}:{project_name}",
                source=f"EMPLOYEE:{employee_name}({employee_id})",
                target=target,
                description=description,
                weight=WEIGHTS["project"],
                text_unit_ids=[project_unit_ids[(employee_id, project_name)]]
                if (employee_id, project_name) in project_unit_ids
                else [f"tu:employee:{employee_id}"],
            )
        )

    deduped: dict[tuple[str, str, str], RelationshipRow] = {}
    for row in rows:
        family = row.id.split(":")[1]
        deduped[(row.source, row.target, family)] = row
    return list(deduped.values())
