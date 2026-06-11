from __future__ import annotations

from byog_graphrag.cleaners import clean_text
from byog_graphrag.models import EntityRow, TextUnitRow


def _parse_text_unit_text(text: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for chunk in text.split("; "):
        if "=" not in chunk:
            continue
        key, value = chunk.split("=", 1)
        pairs[key] = value
    return pairs


def build_entity_rows(
    graph: dict[str, list[dict[str, object]]],
    text_units: list[TextUnitRow] | None = None,
) -> list[EntityRow]:
    text_units = text_units or []
    rows: list[EntityRow] = []
    school_unit_ids: dict[str, list[str]] = {}
    project_unit_ids: dict[str, list[str]] = {}
    organization_unit_ids: dict[str, list[str]] = {}
    org_unit_text_unit_ids: dict[str, list[str]] = {}
    department_unit_ids: dict[str, list[str]] = {}
    position_unit_ids: dict[str, list[str]] = {}
    employee_unit_ids: dict[str, list[str]] = {}

    for row in text_units:
        document_id = row.document_id or ""
        if ":" in document_id:
            parts = document_id.split(":")
            if len(parts) == 3:
                employee_id = parts[2]
                employee_unit_ids.setdefault(employee_id, []).append(row.id)
        payload = _parse_text_unit_text(row.text)
        school_name = payload.get("school_name")
        if school_name:
            school_unit_ids.setdefault(school_name, []).append(row.id)
        project_name = payload.get("project_name")
        if project_name:
            project_unit_ids.setdefault(project_name, []).append(row.id)
        current_org = payload.get("current_org")
        if current_org:
            organization_unit_ids.setdefault(current_org, []).append(row.id)
        current_department = payload.get("current_department")
        if current_department:
            department_unit_ids.setdefault(current_department, []).append(row.id)
        current_position = payload.get("current_position")
        if current_position:
            position_unit_ids.setdefault(current_position, []).append(row.id)
        current_org_path = payload.get("current_org_path")
        if current_org_path:
            org_unit_text_unit_ids.setdefault(current_org_path, []).append(row.id)

    for employee in graph.get("employees", []):
        employee_id = clean_text(employee.get("employee_id"))
        if not employee_id:
            continue
        employee_name = clean_text(employee.get("employee_name")) or employee_id
        title = f"EMPLOYEE:{employee_name}({employee_id})"
        description_parts = [
            f"employee_id={employee_id}",
        ]

        gender = clean_text(employee.get("gender"))
        if gender:
            description_parts.append(f"gender={gender}")

        age_band = clean_text(employee.get("age_band"))
        if age_band:
            description_parts.append(f"age_band={age_band}")

        hire_year = employee.get("hire_year")
        if hire_year:
            description_parts.append(f"hire_year={hire_year}")

        current_org = clean_text(employee.get("current_org_name"))
        if current_org:
            description_parts.append(f"current_org={current_org}")

        current_department = clean_text(employee.get("current_department_name"))
        if current_department:
            description_parts.append(f"current_department={current_department}")

        current_position = clean_text(employee.get("current_position_name"))
        if current_position:
            description_parts.append(f"current_position={current_position}")

        current_center = clean_text(employee.get("current_center_name"))
        if current_center:
            description_parts.append(f"current_center={current_center}")

        current_org_unit = clean_text(employee.get("current_org_unit_name"))
        if current_org_unit:
            description_parts.append(f"current_org_unit={current_org_unit}")

        current_org_path = clean_text(employee.get("current_org_unit_path"))
        if current_org_path:
            description_parts.append(f"current_org_path={current_org_path}")

        employee_text_unit_ids = employee_unit_ids.get(employee_id, [])

        rows.append(
            EntityRow(
                id=f"emp:{employee_id}",
                title=title,
                type="EMPLOYEE",
                description="; ".join(description_parts),
                text_unit_ids=sorted(set(employee_text_unit_ids)),
            )
        )

    for organization in graph.get("organizations", []):
        org_name = clean_text(organization.get("org_name"))
        if org_name:
            rows.append(
                EntityRow(
                    id=f"org:{org_name}",
                    title=f"ORGANIZATION:{org_name}",
                    type="ORGANIZATION",
                    description=f"organization_name={org_name}",
                    text_unit_ids=sorted(set(organization_unit_ids.get(org_name, []))),
                )
            )

    for department in graph.get("departments", []):
        org_name = clean_text(department.get("org_name"))
        department_name = clean_text(department.get("department_name"))
        if org_name and department_name:
            rows.append(
                EntityRow(
                    id=f"dept:{org_name}::{department_name}",
                    title=f"DEPARTMENT:{department_name}@{org_name}",
                    type="DEPARTMENT",
                    description=f"department_name={department_name}; parent_org={org_name}",
                    text_unit_ids=sorted(set(department_unit_ids.get(department_name, []))),
                )
            )

    for org_unit in graph.get("org_units", []):
        org_unit_key = clean_text(org_unit.get("org_unit_key")) or clean_text(
            org_unit.get("full_path")
        )
        org_unit_name = clean_text(org_unit.get("org_unit_name"))
        full_path = clean_text(org_unit.get("full_path")) or org_unit_key
        if org_unit_key and org_unit_name and full_path:
            rows.append(
                EntityRow(
                    id=f"orgunit:{org_unit_key}",
                    title=f"ORG_UNIT:{full_path}",
                    type="ORG_UNIT",
                    description=(
                        f"org_unit_name={org_unit_name}; full_path={full_path}; "
                        f"level={org_unit.get('level')}"
                    ),
                    text_unit_ids=sorted(set(org_unit_text_unit_ids.get(full_path, []))),
                )
            )

    for position in graph.get("positions", []):
        org_name = clean_text(position.get("org_name"))
        position_name = clean_text(position.get("position_name"))
        if org_name and position_name:
            rows.append(
                EntityRow(
                    id=f"pos:{org_name}::{position_name}",
                    title=f"POSITION:{position_name}@{org_name}",
                    type="POSITION",
                    description=f"position_name={position_name}; parent_org={org_name}",
                    text_unit_ids=sorted(set(position_unit_ids.get(position_name, []))),
                )
            )

    for school in graph.get("schools", []):
        school_name = clean_text(school.get("school_name"))
        school_type = clean_text(school.get("school_type"))
        if school_name:
            description = f"school_name={school_name}"
            if school_type:
                description = f"{description}; school_type={school_type}"
            rows.append(
                EntityRow(
                    id=f"school:{school_name}",
                    title=f"SCHOOL:{school_name}",
                    type="SCHOOL",
                    description=description,
                    text_unit_ids=sorted(set(school_unit_ids.get(school_name, []))),
                )
            )

    for project in graph.get("projects", []):
        project_name = clean_text(project.get("project_name"))
        if project_name:
            rows.append(
                EntityRow(
                    id=f"project:{project_name}",
                    title=f"PROJECT:{project_name}",
                    type="PROJECT",
                    description=f"project_name={project_name}",
                    text_unit_ids=sorted(set(project_unit_ids.get(project_name, []))),
                )
            )

    deduped: dict[str, EntityRow] = {}
    for row in rows:
        deduped[row.title] = row
    return list(deduped.values())


def build_entity_lookup(rows: list[EntityRow]) -> dict[str, EntityRow]:
    return {row.title: row for row in rows}
