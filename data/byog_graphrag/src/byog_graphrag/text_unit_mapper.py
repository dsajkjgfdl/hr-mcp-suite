from __future__ import annotations

from byog_graphrag.cleaners import clean_text
from byog_graphrag.models import TextUnitRow


def _token_count(text: str) -> int:
    return len(text.split())


def build_org_unit_link_text_unit_id(parent_key: str, child_key: str) -> str:
    return f"tu:org_unit_link:{parent_key}:{child_key}"


def build_text_units(graph: dict[str, list[dict[str, object]]]) -> list[TextUnitRow]:
    rows: list[TextUnitRow] = []

    for employee in graph.get("employees", []):
        employee_id = clean_text(employee.get("employee_id"))
        employee_name = clean_text(employee.get("employee_name")) or employee_id
        if not employee_id:
            continue
        text = "; ".join(
            part
            for part in [
                f"employee_id={employee_id}",
                f"employee_name={employee_name}",
                f"gender={clean_text(employee.get('gender'))}" if clean_text(employee.get("gender")) else None,
                f"age_band={clean_text(employee.get('age_band'))}" if clean_text(employee.get("age_band")) else None,
                f"hire_year={employee.get('hire_year')}" if employee.get("hire_year") else None,
                f"current_org={clean_text(employee.get('current_org_name'))}" if clean_text(employee.get("current_org_name")) else None,
                f"current_department={clean_text(employee.get('current_department_name'))}" if clean_text(employee.get("current_department_name")) else None,
                f"current_position={clean_text(employee.get('current_position_name'))}" if clean_text(employee.get("current_position_name")) else None,
                f"current_center={clean_text(employee.get('current_center_name'))}" if clean_text(employee.get("current_center_name")) else None,
                f"current_org_unit={clean_text(employee.get('current_org_unit_name'))}" if clean_text(employee.get("current_org_unit_name")) else None,
                f"current_org_path={clean_text(employee.get('current_org_unit_path'))}" if clean_text(employee.get("current_org_unit_path")) else None,
            ]
            if part
        )
        rows.append(
            TextUnitRow(
                id=f"tu:employee:{employee_id}",
                human_readable_id=len(rows),
                text=text,
                n_tokens=_token_count(text),
                document_id=f"doc:employee:{employee_id}",
            )
        )

    for education in graph.get("education_details", []):
        education_key = clean_text(education.get("education_key"))
        employee_id = clean_text(education.get("employee_id"))
        if not education_key or not employee_id:
            continue
        text = "; ".join(
            part
            for part in [
                f"employee_id={employee_id}",
                f"school_name={clean_text(education.get('school_name'))}" if clean_text(education.get("school_name")) else None,
                f"school_type={clean_text(education.get('school_type'))}" if clean_text(education.get("school_type")) else None,
                f"major={clean_text(education.get('major'))}" if clean_text(education.get("major")) else None,
                f"degree={clean_text(education.get('degree'))}" if clean_text(education.get("degree")) else None,
                f"start_date={clean_text(education.get('start_date'))}" if clean_text(education.get("start_date")) else None,
                f"end_date={clean_text(education.get('end_date'))}" if clean_text(education.get("end_date")) else None,
                f"is_highest_degree={education.get('is_highest_degree')}",
            ]
            if part
        )
        rows.append(
            TextUnitRow(
                id=f"tu:education:{education_key}",
                human_readable_id=len(rows),
                text=text,
                n_tokens=_token_count(text),
                document_id=f"doc:education:{employee_id}",
            )
        )

    for project in graph.get("project_details", []):
        project_key = clean_text(project.get("project_key"))
        employee_id = clean_text(project.get("employee_id"))
        if not project_key or not employee_id:
            continue
        text = "; ".join(
            part
            for part in [
                f"employee_id={employee_id}",
                f"project_name={clean_text(project.get('project_name'))}" if clean_text(project.get("project_name")) else None,
                f"role_name={clean_text(project.get('role_name'))}" if clean_text(project.get("role_name")) else None,
                f"start_date={clean_text(project.get('start_date'))}" if clean_text(project.get("start_date")) else None,
                f"end_date={clean_text(project.get('end_date'))}" if clean_text(project.get("end_date")) else None,
                f"description={clean_text(project.get('description'))}" if clean_text(project.get("description")) else None,
            ]
            if part
        )
        rows.append(
            TextUnitRow(
                id=f"tu:project:{project_key}",
                human_readable_id=len(rows),
                text=text,
                n_tokens=_token_count(text),
                document_id=f"doc:project:{employee_id}",
            )
        )

    for change in graph.get("employment_change_details", []):
        change_key = clean_text(change.get("change_key"))
        employee_id = clean_text(change.get("employee_id"))
        if not change_key or not employee_id:
            continue
        text = "; ".join(
            part
            for part in [
                f"employee_id={employee_id}",
                f"change_type={clean_text(change.get('change_type'))}" if clean_text(change.get("change_type")) else None,
                f"change_reason={clean_text(change.get('change_reason'))}" if clean_text(change.get("change_reason")) else None,
                f"department_name={clean_text(change.get('department_name'))}" if clean_text(change.get("department_name")) else None,
                f"position_name={clean_text(change.get('position_name'))}" if clean_text(change.get("position_name")) else None,
                f"employment_status={clean_text(change.get('employment_status'))}" if clean_text(change.get("employment_status")) else None,
                f"start_date={clean_text(change.get('start_date'))}" if clean_text(change.get("start_date")) else None,
                f"end_date={clean_text(change.get('end_date'))}" if clean_text(change.get("end_date")) else None,
            ]
            if part
        )
        rows.append(
            TextUnitRow(
                id=f"tu:change:{change_key}",
                human_readable_id=len(rows),
                text=text,
                n_tokens=_token_count(text),
                document_id=f"doc:change:{employee_id}",
            )
        )

    for qualification in graph.get("qualification_details", []):
        qualification_key = clean_text(qualification.get("qualification_key"))
        employee_id = clean_text(qualification.get("employee_id"))
        if qualification_key and employee_id:
            text = "; ".join(
                part
                for part in [
                    f"employee_id={employee_id}",
                    f"qualification_type={clean_text(qualification.get('qualification_type_name'))}" if clean_text(qualification.get("qualification_type_name")) else None,
                    f"qualification_name={clean_text(qualification.get('qualification_name'))}" if clean_text(qualification.get("qualification_name")) else None,
                    f"qualification_level={clean_text(qualification.get('qualification_level'))}" if clean_text(qualification.get("qualification_level")) else None,
                    f"issued_at={clean_text(qualification.get('issued_at'))}" if clean_text(qualification.get("issued_at")) else None,
                    f"issuer_name={clean_text(qualification.get('issuer_name'))}" if clean_text(qualification.get("issuer_name")) else None,
                ]
                if part
            )
            rows.append(
                TextUnitRow(
                    id=f"tu:qualification:{qualification_key}",
                    human_readable_id=len(rows),
                    text=text,
                    n_tokens=_token_count(text),
                    document_id=f"doc:qualification:{employee_id}",
                )
            )

    for title in graph.get("title_details", []):
        title_key = clean_text(title.get("title_key"))
        employee_id = clean_text(title.get("employee_id"))
        if title_key and employee_id:
            text = "; ".join(
                part
                for part in [
                    f"employee_id={employee_id}",
                    f"title_name={clean_text(title.get('title_name'))}" if clean_text(title.get("title_name")) else None,
                    f"title_level={clean_text(title.get('title_level'))}" if clean_text(title.get("title_level")) else None,
                ]
                if part
            )
            rows.append(
                TextUnitRow(
                    id=f"tu:title:{title_key}",
                    human_readable_id=len(rows),
                    text=text,
                    n_tokens=_token_count(text),
                    document_id=f"doc:title:{employee_id}",
                )
            )

    for honor in graph.get("honor_details", []):
        honor_key = clean_text(honor.get("honor_reward_key"))
        employee_id = clean_text(honor.get("employee_id"))
        if honor_key and employee_id:
            text = "; ".join(
                part
                for part in [
                    f"employee_id={employee_id}",
                    f"honor_type={clean_text(honor.get('honor_type_name'))}" if clean_text(honor.get("honor_type_name")) else None,
                    f"content={clean_text(honor.get('content'))}" if clean_text(honor.get("content")) else None,
                    f"occurred_at={clean_text(honor.get('occurred_at'))}" if clean_text(honor.get("occurred_at")) else None,
                    f"issuer_name={clean_text(honor.get('issuer_name'))}" if clean_text(honor.get("issuer_name")) else None,
                ]
                if part
            )
            rows.append(
                TextUnitRow(
                    id=f"tu:honor:{honor_key}",
                    human_readable_id=len(rows),
                    text=text,
                    n_tokens=_token_count(text),
                    document_id=f"doc:honor:{employee_id}",
                )
            )

    for contract in graph.get("contract_details", []):
        contract_key = clean_text(contract.get("contract_key"))
        employee_id = clean_text(contract.get("employee_id"))
        if contract_key and employee_id:
            text = "; ".join(
                part
                for part in [
                    f"employee_id={employee_id}",
                    f"contract_type={clean_text(contract.get('contract_type_name'))}" if clean_text(contract.get("contract_type_name")) else None,
                    f"contract_term={clean_text(contract.get('contract_term'))}" if clean_text(contract.get("contract_term")) else None,
                    f"contract_status={clean_text(contract.get('contract_status'))}" if clean_text(contract.get("contract_status")) else None,
                    f"start_date={clean_text(contract.get('start_date'))}" if clean_text(contract.get("start_date")) else None,
                    f"end_date={clean_text(contract.get('end_date'))}" if clean_text(contract.get("end_date")) else None,
                ]
                if part
            )
            rows.append(
                TextUnitRow(
                    id=f"tu:contract:{contract_key}",
                    human_readable_id=len(rows),
                    text=text,
                    n_tokens=_token_count(text),
                    document_id=f"doc:contract:{employee_id}",
                )
            )

    for performance in graph.get("performance_details", []):
        performance_key = clean_text(performance.get("performance_key"))
        employee_id = clean_text(performance.get("employee_id"))
        if performance_key and employee_id:
            text = "; ".join(
                part
                for part in [
                    f"employee_id={employee_id}",
                    f"assessment_year={clean_text(performance.get('assessment_year'))}" if clean_text(performance.get("assessment_year")) else None,
                    f"assessment_result={clean_text(performance.get('assessment_result'))}" if clean_text(performance.get("assessment_result")) else None,
                ]
                if part
            )
            rows.append(
                TextUnitRow(
                    id=f"tu:performance:{performance_key}",
                    human_readable_id=len(rows),
                    text=text,
                    n_tokens=_token_count(text),
                    document_id=f"doc:performance:{employee_id}",
                )
            )

    for link in graph.get("org_unit_links", []):
        parent_key = clean_text(link.get("parent_key")) or clean_text(
            link.get("parent_path")
        )
        child_key = clean_text(link.get("child_key")) or clean_text(
            link.get("child_path")
        )
        if not parent_key or not child_key:
            continue
        parent_path = clean_text(link.get("parent_path")) or parent_key
        child_path = clean_text(link.get("child_path")) or child_key
        text = "; ".join(
            [
                "relationship_type=org_unit_containment",
                f"parent_org_unit={parent_key}",
                f"child_org_unit={child_key}",
                f"parent_path={parent_path}",
                f"child_path={child_path}",
            ]
        )
        rows.append(
            TextUnitRow(
                id=build_org_unit_link_text_unit_id(parent_key, child_key),
                human_readable_id=len(rows),
                text=text,
                n_tokens=_token_count(text),
                document_id=f"doc:org_unit_link:{parent_key}:{child_key}",
            )
        )

    return rows
