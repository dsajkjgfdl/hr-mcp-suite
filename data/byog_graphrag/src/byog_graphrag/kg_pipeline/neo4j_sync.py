"""Cypher generation helpers for business and semantic graph synchronization."""

from __future__ import annotations

import hashlib
import importlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .models import CypherStatement, EmployeeProfile


@dataclass(slots=True)
class Neo4jConfig:
    """Connection settings for Neo4j synchronization."""

    uri: str
    username: str
    password: str
    database: str | None = None


def connect_neo4j(config: Neo4jConfig) -> Any:
    """Open a Neo4j driver using the optional `neo4j` package."""
    try:
        module = importlib.import_module("neo4j")
    except ImportError as exc:
        msg = "Neo4j driver is not installed. Install `neo4j` to execute graph syncs."
        raise ImportError(msg) from exc
    return module.GraphDatabase.driver(
        config.uri,
        auth=(config.username, config.password),
    )


def execute_cypher_statements(
    driver: Any,
    statements: list[CypherStatement],
    database: str | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> None:
    """Execute Cypher statements against a Neo4j session."""
    total = len(statements)
    with driver.session(database=database) as session:
        for completed, statement in enumerate(statements, start=1):
            session.run(statement.query, statement.parameters)
            if progress_callback is not None:
                progress_callback(completed, total)


def save_cypher_statements(
    statements: list[CypherStatement],
    output_path: Path,
) -> None:
    """Persist generated statements for dry-run inspection."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {"query": statement.query, "parameters": statement.parameters}
        for statement in statements
    ]
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def build_business_graph_statements(
    profiles: list[EmployeeProfile], run_id: str
) -> list[CypherStatement]:
    """Build Cypher upserts for the business-precise employee graph."""
    statements: list[CypherStatement] = []
    for profile in profiles:
        employee_parameters = _employee_parameters(profile, run_id)
        statements.append(
            _merge_node_statement(
                "employee",
                "Employee",
                "employee_id",
                employee_parameters,
            )
        )

        organization_name = _clean_text(profile.org_name)
        if organization_name:
            organization_parameters = {
                "org_name": organization_name,
                "run_id": run_id,
            }
            statements.append(
                _merge_node_statement(
                    "organization",
                    "Organization",
                    "org_name",
                    organization_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "BELONGS_TO_ORGANIZATION",
                    "organization",
                    "Organization",
                    "org_name",
                    organization_name,
                )
            )

        org_unit_parameters = _org_unit_chain_parameters(profile, run_id)
        for parameters in org_unit_parameters:
            statements.append(
                _merge_node_statement(
                    "org_unit",
                    "OrgUnit",
                    "org_unit_key",
                    parameters,
                )
            )
        for parent, child in zip(org_unit_parameters, org_unit_parameters[1:], strict=False):
            statements.append(
                _org_unit_contains_statement(
                    parent["org_unit_key"],
                    child["org_unit_key"],
                )
            )
        if org_unit_parameters:
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "CURRENTLY_ASSIGNED_TO_ORG_UNIT",
                    "org_unit",
                    "OrgUnit",
                    "org_unit_key",
                    org_unit_parameters[-1]["org_unit_key"],
                )
            )

        current_department_name = _clean_text(profile.current_department_name)
        if organization_name and current_department_name:
            department_parameters = _dimension_parameters(
                "department",
                organization_name,
                current_department_name,
                run_id,
            )
            statements.append(
                _merge_node_statement(
                    "department",
                    "Department",
                    "department_key",
                    department_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "CURRENTLY_IN_DEPARTMENT",
                    "department",
                    "Department",
                    "department_key",
                    department_parameters["department_key"],
                )
            )

        current_position_name = _clean_text(profile.current_position_name)
        if organization_name and current_position_name:
            position_parameters = _dimension_parameters(
                "position",
                organization_name,
                current_position_name,
                run_id,
            )
            statements.append(
                _merge_node_statement(
                    "position",
                    "Position",
                    "position_key",
                    position_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "CURRENTLY_IN_POSITION",
                    "position",
                    "Position",
                    "position_key",
                    position_parameters["position_key"],
                )
            )

        for record in profile.educations:
            education_parameters = _education_parameters(profile.employee_id, record, run_id)
            statements.append(
                _merge_node_statement(
                    "education",
                    "EducationExperience",
                    "education_key",
                    education_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_EDUCATION",
                    "education",
                    "EducationExperience",
                    "education_key",
                    education_parameters["education_key"],
                )
            )
            school_name = education_parameters["school_name"]
            if school_name:
                school_parameters = {
                    "school_name": school_name,
                    "school_type": education_parameters["school_type"],
                }
                statements.append(
                    _merge_node_statement(
                        "school",
                        "School",
                        "school_name",
                        school_parameters,
                    )
                )
                statements.append(
                    _relationship_statement(
                        "education",
                        "EducationExperience",
                        "education_key",
                        education_parameters["education_key"],
                        "AT_SCHOOL",
                        "school",
                        "School",
                        "school_name",
                        school_name,
                    )
                )

        for record in profile.work_experiences:
            work_parameters = _work_experience_parameters(
                profile.employee_id, record, run_id
            )
            statements.append(
                _merge_node_statement(
                    "work_experience",
                    "WorkExperience",
                    "work_experience_key",
                    work_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_WORK_EXPERIENCE",
                    "work_experience",
                    "WorkExperience",
                    "work_experience_key",
                    work_parameters["work_experience_key"],
                )
            )

        for record in profile.projects:
            project_parameters = _project_experience_parameters(
                profile.employee_id, record, run_id
            )
            statements.append(
                _merge_node_statement(
                    "project_experience",
                    "ProjectExperience",
                    "project_key",
                    project_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_PROJECT_EXPERIENCE",
                    "project_experience",
                    "ProjectExperience",
                    "project_key",
                    project_parameters["project_key"],
                )
            )

        for record in profile.qualifications:
            qualification_parameters = _qualification_parameters(
                profile.employee_id, record, run_id
            )
            statements.append(
                _merge_node_statement(
                    "qualification",
                    "Qualification",
                    "qualification_key",
                    qualification_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_QUALIFICATION",
                    "qualification",
                    "Qualification",
                    "qualification_key",
                    qualification_parameters["qualification_key"],
                )
            )
            qualification_type_name = qualification_parameters["qualification_type_name"]
            if qualification_type_name:
                qualification_type_parameters = {
                    "qualification_type_name": qualification_type_name
                }
                statements.append(
                    _merge_node_statement(
                        "qualification_type",
                        "QualificationType",
                        "qualification_type_name",
                        qualification_type_parameters,
                    )
                )
                statements.append(
                    _relationship_statement(
                        "qualification",
                        "Qualification",
                        "qualification_key",
                        qualification_parameters["qualification_key"],
                        "OF_QUALIFICATION_TYPE",
                        "qualification_type",
                        "QualificationType",
                        "qualification_type_name",
                        qualification_type_name,
                    )
                )

        for record in profile.honors:
            honor_parameters = _honor_reward_parameters(profile.employee_id, record, run_id)
            statements.append(
                _merge_node_statement(
                    "honor_reward",
                    "HonorReward",
                    "honor_reward_key",
                    honor_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_HONOR_REWARD",
                    "honor_reward",
                    "HonorReward",
                    "honor_reward_key",
                    honor_parameters["honor_reward_key"],
                )
            )
            honor_type_name = honor_parameters["honor_type_name"]
            if honor_type_name:
                honor_type_parameters = {"honor_type_name": honor_type_name}
                statements.append(
                    _merge_node_statement(
                        "honor_type",
                        "HonorType",
                        "honor_type_name",
                        honor_type_parameters,
                    )
                )
                statements.append(
                    _relationship_statement(
                        "honor_reward",
                        "HonorReward",
                        "honor_reward_key",
                        honor_parameters["honor_reward_key"],
                        "OF_HONOR_TYPE",
                        "honor_type",
                        "HonorType",
                        "honor_type_name",
                        honor_type_name,
                    )
                )

        for record in profile.contracts:
            contract_parameters = _contract_parameters(profile.employee_id, record, run_id)
            statements.append(
                _merge_node_statement(
                    "contract",
                    "Contract",
                    "contract_key",
                    contract_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_CONTRACT",
                    "contract",
                    "Contract",
                    "contract_key",
                    contract_parameters["contract_key"],
                )
            )
            contract_type_name = contract_parameters["contract_type_name"]
            if contract_type_name:
                contract_type_parameters = {"contract_type_name": contract_type_name}
                statements.append(
                    _merge_node_statement(
                        "contract_type",
                        "ContractType",
                        "contract_type_name",
                        contract_type_parameters,
                    )
                )
                statements.append(
                    _relationship_statement(
                        "contract",
                        "Contract",
                        "contract_key",
                        contract_parameters["contract_key"],
                        "OF_CONTRACT_TYPE",
                        "contract_type",
                        "ContractType",
                        "contract_type_name",
                        contract_type_name,
                    )
                )

        for record in profile.performance_records:
            performance_parameters = _performance_parameters(
                profile.employee_id, record, run_id
            )
            statements.append(
                _merge_node_statement(
                    "performance",
                    "PerformanceAssessment",
                    "performance_key",
                    performance_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_PERFORMANCE",
                    "performance",
                    "PerformanceAssessment",
                    "performance_key",
                    performance_parameters["performance_key"],
                )
            )

        for record in profile.change_records:
            change_parameters = _employment_change_parameters(
                profile.employee_id, record, run_id
            )
            statements.append(
                _merge_node_statement(
                    "employment_change",
                    "EmploymentChange",
                    "change_key",
                    change_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_EMPLOYMENT_CHANGE",
                    "employment_change",
                    "EmploymentChange",
                    "change_key",
                    change_parameters["change_key"],
                )
            )
            department_name = change_parameters["department_name"]
            if organization_name and department_name:
                department_parameters = _dimension_parameters(
                    "department",
                    organization_name,
                    department_name,
                    run_id,
                )
                statements.append(
                    _merge_node_statement(
                        "department",
                        "Department",
                        "department_key",
                        department_parameters,
                    )
                )
                statements.append(
                    _relationship_statement(
                        "employment_change",
                        "EmploymentChange",
                        "change_key",
                        change_parameters["change_key"],
                        "RELATES_TO_DEPARTMENT",
                        "department",
                        "Department",
                        "department_key",
                        department_parameters["department_key"],
                    )
                )
            position_name = change_parameters["position_name"]
            if organization_name and position_name:
                position_parameters = _dimension_parameters(
                    "position",
                    organization_name,
                    position_name,
                    run_id,
                )
                statements.append(
                    _merge_node_statement(
                        "position",
                        "Position",
                        "position_key",
                        position_parameters,
                    )
                )
                statements.append(
                    _relationship_statement(
                        "employment_change",
                        "EmploymentChange",
                        "change_key",
                        change_parameters["change_key"],
                        "RELATES_TO_POSITION",
                        "position",
                        "Position",
                        "position_key",
                        position_parameters["position_key"],
                    )
                )

        for record in profile.titles:
            title_parameters = _title_parameters(profile.employee_id, record, run_id)
            statements.append(
                _merge_node_statement(
                    "title",
                    "Title",
                    "title_key",
                    title_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_TITLE",
                    "title",
                    "Title",
                    "title_key",
                    title_parameters["title_key"],
                )
            )

        for record in profile.social_relations:
            social_relation_parameters = _social_relation_parameters(
                profile.employee_id, record, run_id
            )
            statements.append(
                _merge_node_statement(
                    "social_relation",
                    "SocialRelation",
                    "social_relation_key",
                    social_relation_parameters,
                )
            )
            statements.append(
                _relationship_statement(
                    "employee",
                    "Employee",
                    "employee_id",
                    profile.employee_id,
                    "HAS_SOCIAL_RELATION",
                    "social_relation",
                    "SocialRelation",
                    "social_relation_key",
                    social_relation_parameters["social_relation_key"],
                )
            )

    return statements


def build_semantic_graph_statements(
    output_dir: Path, run_id: str
) -> list[CypherStatement]:
    """Build Cypher statements from GraphRAG output parquets."""
    statements: list[CypherStatement] = []

    entities = _read_parquet(output_dir / "entities.parquet")
    relationships = _read_parquet(output_dir / "relationships.parquet")
    communities = _read_parquet(output_dir / "communities.parquet")
    community_reports = _read_parquet(output_dir / "community_reports.parquet")

    entity_by_title: dict[str, list[str]] = {}

    for entity in entities:
        entity_id = str(entity["id"])
        entity_by_title.setdefault(str(entity.get("title", "")), []).append(entity_id)
        statements.append(
            CypherStatement(
                query=(
                    "MERGE (entity:SemanticEntity {semantic_id: $semantic_id, run_id: $run_id}) "
                    "SET entity.title = $title, "
                    "entity.entity_type = $entity_type, "
                    "entity.description = $description, "
                    "entity.human_readable_id = $human_readable_id, "
                    "entity.frequency = $frequency, "
                    "entity.degree = $degree"
                ),
                parameters={
                    "semantic_id": entity_id,
                    "run_id": run_id,
                    "title": entity.get("title"),
                    "entity_type": entity.get("type"),
                    "description": entity.get("description"),
                    "human_readable_id": entity.get("human_readable_id"),
                    "frequency": entity.get("frequency"),
                    "degree": entity.get("degree"),
                },
            )
        )

    for relationship in relationships:
        relationship_id = str(relationship["id"])
        source_id = _first_entity_id(entity_by_title, relationship.get("source"))
        target_id = _first_entity_id(entity_by_title, relationship.get("target"))
        statements.append(
            CypherStatement(
                query=(
                    "MERGE (rel:SemanticRelation {semantic_relation_id: $semantic_relation_id, run_id: $run_id}) "
                    "SET rel.description = $description, "
                    "rel.weight = $weight, "
                    "rel.combined_degree = $combined_degree, "
                    "rel.source_title = $source_title, "
                    "rel.target_title = $target_title"
                ),
                parameters={
                    "semantic_relation_id": relationship_id,
                    "run_id": run_id,
                    "description": relationship.get("description"),
                    "weight": relationship.get("weight"),
                    "combined_degree": relationship.get("combined_degree"),
                    "source_title": relationship.get("source"),
                    "target_title": relationship.get("target"),
                },
            )
        )
        if source_id and target_id:
            statements.append(
                CypherStatement(
                    query=(
                        "MATCH (source:SemanticEntity {semantic_id: $source_id, run_id: $run_id}) "
                        "MATCH (target:SemanticEntity {semantic_id: $target_id, run_id: $run_id}) "
                        "MATCH (rel:SemanticRelation {semantic_relation_id: $semantic_relation_id, run_id: $run_id}) "
                        "MERGE (source)-[:SEM_RELATION_SOURCE]->(rel) "
                        "MERGE (rel)-[:SEM_RELATION_TARGET]->(target)"
                    ),
                    parameters={
                        "source_id": source_id,
                        "target_id": target_id,
                        "semantic_relation_id": relationship_id,
                        "run_id": run_id,
                    },
                )
            )

    for community in communities:
        semantic_community_id = f"{run_id}:{community['community']}"
        statements.append(
            CypherStatement(
                query=(
                    "MERGE (community:SemanticCommunity {semantic_community_id: $semantic_community_id, run_id: $run_id}) "
                    "SET community.community = $community, "
                    "community.level = $level, "
                    "community.parent = $parent, "
                    "community.title = $title, "
                    "community.period = $period, "
                    "community.size = $size"
                ),
                parameters={
                    "semantic_community_id": semantic_community_id,
                    "run_id": run_id,
                    "community": community.get("community"),
                    "level": community.get("level"),
                    "parent": community.get("parent"),
                    "title": community.get("title"),
                    "period": community.get("period"),
                    "size": community.get("size"),
                },
            )
        )
        for entity_id in _as_list(community.get("entity_ids")):
            statements.append(
                CypherStatement(
                    query=(
                        "MATCH (entity:SemanticEntity {semantic_id: $entity_id, run_id: $run_id}) "
                        "MATCH (community:SemanticCommunity {semantic_community_id: $semantic_community_id, run_id: $run_id}) "
                        "MERGE (entity)-[:BELONGS_TO_COMMUNITY]->(community)"
                    ),
                    parameters={
                        "entity_id": str(entity_id),
                        "semantic_community_id": semantic_community_id,
                        "run_id": run_id,
                    },
                )
            )

    for report in community_reports:
        semantic_community_id = f"{run_id}:{report['community']}"
        statements.append(
            CypherStatement(
                query=(
                    "MERGE (report:SemanticReport {semantic_report_id: $semantic_report_id, run_id: $run_id}) "
                    "SET report.community = $community, "
                    "report.level = $level, "
                    "report.title = $title, "
                    "report.summary = $summary, "
                    "report.full_content = $full_content, "
                    "report.rank = $rank, "
                    "report.rating_explanation = $rating_explanation, "
                    "report.findings_json = $findings_json, "
                    "report.full_content_json = $full_content_json, "
                    "report.period = $period, "
                    "report.size = $size"
                ),
                parameters={
                    "semantic_report_id": str(report["id"]),
                    "run_id": run_id,
                    "community": report.get("community"),
                    "level": report.get("level"),
                    "title": report.get("title"),
                    "summary": report.get("summary"),
                    "full_content": report.get("full_content"),
                    "rank": report.get("rank"),
                    "rating_explanation": report.get("rating_explanation"),
                    "findings_json": json.dumps(
                        _as_list(report.get("findings")), ensure_ascii=False
                    ),
                    "full_content_json": report.get("full_content_json"),
                    "period": report.get("period"),
                    "size": report.get("size"),
                },
            )
        )
        statements.append(
            CypherStatement(
                query=(
                    "MATCH (community:SemanticCommunity {semantic_community_id: $semantic_community_id, run_id: $run_id}) "
                    "MATCH (report:SemanticReport {semantic_report_id: $semantic_report_id, run_id: $run_id}) "
                    "MERGE (community)-[:DESCRIBED_BY_REPORT]->(report)"
                ),
                parameters={
                    "semantic_community_id": semantic_community_id,
                    "semantic_report_id": str(report["id"]),
                    "run_id": run_id,
                },
            )
        )

    return statements


def _merge_node_statement(
    variable_name: str,
    label: str,
    key_name: str,
    parameters: dict[str, Any],
) -> CypherStatement:
    assignments = ", ".join(
        f"{variable_name}.{name} = ${name}"
        for name in parameters
        if name != key_name
    )
    query = f"MERGE ({variable_name}:{label} {{{key_name}: ${key_name}}})"
    if assignments:
        query += f" SET {assignments}"
    return CypherStatement(query=query, parameters=parameters)


def _relationship_statement(
    left_variable: str,
    left_label: str,
    left_key_name: str,
    left_key_value: Any,
    relationship_type: str,
    right_variable: str,
    right_label: str,
    right_key_name: str,
    right_key_value: Any,
) -> CypherStatement:
    return CypherStatement(
        query=(
            f"MATCH ({left_variable}:{left_label} {{{left_key_name}: ${left_key_name}}}) "
            f"MATCH ({right_variable}:{right_label} {{{right_key_name}: ${right_key_name}}}) "
            f"MERGE ({left_variable})-[:{relationship_type}]->({right_variable})"
        ),
        parameters={
            left_key_name: left_key_value,
            right_key_name: right_key_value,
        },
    )


def _employee_parameters(profile: EmployeeProfile, run_id: str) -> dict[str, Any]:
    birth_date, birth_year, birth_month = _date_parts(profile.birth_date)
    hire_date, hire_year, hire_month = _date_parts(profile.hire_date)
    current_org_name = _clean_text(profile.org_name)
    current_department_name = _clean_text(profile.current_department_name)
    current_position_name = _clean_text(profile.current_position_name)
    current_center_name = _clean_text(profile.current_center_name)
    current_org_unit_name = _clean_text(profile.current_org_unit_name)
    current_org_unit_path = _clean_text(profile.current_org_path)
    return {
        "employee_id": profile.employee_id,
        "employee_name": _clean_text(profile.employee_name),
        "gender": _clean_text(profile.gender),
        "age": profile.age,
        "age_band": _clean_text(profile.age_band),
        "birth_date": birth_date,
        "birth_year": birth_year,
        "birth_month": birth_month,
        "hire_date": hire_date,
        "hire_year": hire_year,
        "hire_month": hire_month,
        "tenure_years": profile.tenure_years,
        "marital_status": _clean_text(profile.marital_status),
        "native_place": _clean_text(profile.native_place),
        "ethnicity": _clean_text(profile.ethnicity),
        "political_status": _clean_text(profile.political_status),
        "confidential_flag": _clean_text(profile.confidential_flag),
        "current_org_name": current_org_name,
        "current_department_name": current_department_name,
        "current_position_name": current_position_name,
        "current_center_name": current_center_name,
        "current_org_unit_name": current_org_unit_name,
        "current_org_unit_path": current_org_unit_path,
        "run_id": run_id,
    }


def _org_unit_chain_parameters(profile: EmployeeProfile, run_id: str) -> list[dict[str, Any]]:
    levels = [_clean_text(level) for level in profile.current_org_path_levels]
    levels = [level for level in levels if level]
    if not levels:
        current_org_path = _clean_text(profile.current_org_path)
        levels = current_org_path.split("_") if current_org_path else []

    parameters: list[dict[str, Any]] = []
    for index, name in enumerate(levels, start=1):
        full_path = "_".join(levels[:index])
        parent_path = "_".join(levels[: index - 1]) if index > 1 else None
        parameters.append(
            {
                "org_unit_key": full_path,
                "org_unit_name": name,
                "full_path": full_path,
                "level": index,
                "parent_key": parent_path,
                "parent_path": parent_path,
                "org_name": _clean_text(profile.org_name),
                "center_name": _clean_text(profile.current_center_name),
                "run_id": run_id,
            }
        )
    return parameters


def _org_unit_contains_statement(parent_key: str, child_key: str) -> CypherStatement:
    return CypherStatement(
        query=(
            "MATCH (parent:OrgUnit {org_unit_key: $parent_org_unit_key}) "
            "MATCH (child:OrgUnit {org_unit_key: $child_org_unit_key}) "
            "MERGE (parent)-[:CONTAINS_ORG_UNIT]->(child)"
        ),
        parameters={
            "parent_org_unit_key": parent_key,
            "child_org_unit_key": child_key,
        },
    )


def _dimension_parameters(
    dimension_name: str,
    org_name: str,
    display_name: str,
    run_id: str,
) -> dict[str, Any]:
    key_name = f"{dimension_name}_key"
    property_name = f"{dimension_name}_name"
    return {
        key_name: _dimension_key(org_name, display_name),
        property_name: display_name,
        "org_name": org_name,
        "run_id": run_id,
    }


def _education_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    start_date, start_year, start_month = _date_parts(record.get("入学时间"))
    end_date, end_year, end_month = _date_parts(record.get("毕业时间"))
    parameters = {
        "employee_id": employee_id,
        "start_date": start_date,
        "start_year": start_year,
        "start_month": start_month,
        "end_date": end_date,
        "end_year": end_year,
        "end_month": end_month,
        "school_name": _clean_text(record.get("毕业学校")),
        "school_type": _clean_text(record.get("学校类型")),
        "major": _clean_text(record.get("专业")),
        "degree": _clean_text(record.get("学历")),
        "degree_mode": _clean_text(record.get("学历形式")),
        "study_mode": _clean_text(record.get("学习方式")),
        "is_highest_degree": _coerce_bool(record.get("最高学历")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["education_key"] = _fact_key(
        employee_id,
        "EducationExperience",
        parameters,
        exclude={"education_key", "run_id", "record_json"},
    )
    return parameters


def _work_experience_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    start_date, start_year, start_month = _date_parts(record.get("开始时间"))
    end_date, end_year, end_month = _date_parts(record.get("结束时间"))
    parameters = {
        "employee_id": employee_id,
        "experience_type": _clean_text(record.get("经历类型")),
        "start_date": start_date,
        "start_year": start_year,
        "start_month": start_month,
        "end_date": end_date,
        "end_year": end_year,
        "end_month": end_month,
        "company_name": _clean_text(record.get("名称")),
        "role_name": _clean_text(record.get("角色")),
        "description": _clean_text(record.get("描述")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["work_experience_key"] = _fact_key(
        employee_id,
        "WorkExperience",
        parameters,
        exclude={"work_experience_key", "run_id", "record_json"},
    )
    return parameters


def _project_experience_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    start_date, start_year, start_month = _date_parts(record.get("开始时间"))
    end_date, end_year, end_month = _date_parts(record.get("结束时间"))
    parameters = {
        "employee_id": employee_id,
        "project_name": _clean_text(record.get("项目名称"))
        or _clean_text(record.get("名称")),
        "role_name": _clean_text(record.get("角色")),
        "start_date": start_date,
        "start_year": start_year,
        "start_month": start_month,
        "end_date": end_date,
        "end_year": end_year,
        "end_month": end_month,
        "description": _clean_text(record.get("描述")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["project_key"] = _fact_key(
        employee_id,
        "ProjectExperience",
        parameters,
        exclude={"project_key", "run_id", "record_json"},
    )
    return parameters


def _qualification_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    issued_at, issued_year, issued_month = _date_parts(record.get("获取时间"))
    parameters = {
        "employee_id": employee_id,
        "qualification_type_name": _clean_text(record.get("资质类型")),
        "qualification_name": _clean_text(record.get("资质名称")),
        "qualification_level": _clean_text(record.get("资质级别")),
        "issued_at": issued_at,
        "issued_year": issued_year,
        "issued_month": issued_month,
        "issuer_name": _clean_text(record.get("授予单位")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["qualification_key"] = _fact_key(
        employee_id,
        "Qualification",
        parameters,
        exclude={"qualification_key", "run_id", "record_json"},
    )
    return parameters


def _honor_reward_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    occurred_at, occurred_year, occurred_month = _date_parts(record.get("发生时间"))
    parameters = {
        "employee_id": employee_id,
        "honor_type_name": _clean_text(record.get("记录类型")),
        "occurred_at": occurred_at,
        "occurred_year": occurred_year,
        "occurred_month": occurred_month,
        "content": _clean_text(record.get("内容")),
        "level": _clean_text(record.get("级别")),
        "issuer_name": _clean_text(record.get("授予单位")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["honor_reward_key"] = _fact_key(
        employee_id,
        "HonorReward",
        parameters,
        exclude={"honor_reward_key", "run_id", "record_json"},
    )
    return parameters


def _contract_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    start_date, start_year, start_month = _date_parts(record.get("开始日期"))
    end_date, end_year, end_month = _date_parts(record.get("结束日期"))
    parameters = {
        "employee_id": employee_id,
        "contract_number": _clean_text(record.get("合同编号")),
        "contract_type_name": _clean_text(record.get("合同类别")),
        "start_date": start_date,
        "start_year": start_year,
        "start_month": start_month,
        "end_date": end_date,
        "end_year": end_year,
        "end_month": end_month,
        "contract_term": _clean_text(record.get("合同期限")),
        "contract_status": _clean_text(record.get("合同状态")),
        "party_a_name": _clean_text(record.get("甲方单位")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["contract_key"] = _fact_key(
        employee_id,
        "Contract",
        parameters,
        exclude={"contract_key", "run_id", "record_json"},
    )
    return parameters


def _performance_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    parameters = {
        "employee_id": employee_id,
        "assessment_year": _clean_text(record.get("考核年份")),
        "assessment_year_int": _extract_year_int(record.get("考核年份")),
        "assessment_result": _clean_text(record.get("考核结果")),
        "manager_score": record.get("主管评价"),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["performance_key"] = _fact_key(
        employee_id,
        "PerformanceAssessment",
        parameters,
        exclude={"performance_key", "run_id", "record_json"},
    )
    return parameters


def _employment_change_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    start_date, start_year, start_month = _date_parts(record.get("开始日期"))
    end_date, end_year, end_month = _date_parts(record.get("结束日期"))
    parameters = {
        "employee_id": employee_id,
        "change_type": _clean_text(record.get("变动类型")),
        "change_reason": _clean_text(record.get("变动原因")),
        "start_date": start_date,
        "start_year": start_year,
        "start_month": start_month,
        "end_date": end_date,
        "end_year": end_year,
        "end_month": end_month,
        "department_name": _clean_text(record.get("部门")),
        "position_name": _clean_text(record.get("职位")),
        "employment_status": _clean_text(record.get("用工关系状态")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["change_key"] = _fact_key(
        employee_id,
        "EmploymentChange",
        parameters,
        exclude={"change_key", "run_id", "record_json"},
    )
    return parameters


def _title_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    parameters = {
        "employee_id": employee_id,
        "title_name": _clean_text(record.get("职称内容")),
        "title_level": _clean_text(record.get("职称级别")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["title_key"] = _fact_key(
        employee_id,
        "Title",
        parameters,
        exclude={"title_key", "run_id", "record_json"},
    )
    return parameters


def _social_relation_parameters(
    employee_id: str, record: dict[str, Any], run_id: str
) -> dict[str, Any]:
    parameters = {
        "employee_id": employee_id,
        "name": _clean_text(record.get("姓名")),
        "relationship_to_employee": _clean_text(record.get("与本人关系")),
        "company_name": _clean_text(record.get("工作单位")),
        "phone_number": _clean_text(record.get("联系电话")),
        "run_id": run_id,
        "record_json": _record_json(record),
    }
    parameters["social_relation_key"] = _fact_key(
        employee_id,
        "SocialRelation",
        parameters,
        exclude={"social_relation_key", "run_id", "record_json"},
    )
    return parameters


def _record_json(record: dict[str, Any]) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True)


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return str(value)


def _coerce_bool(value: Any) -> bool | None:
    if value in (None, ""):
        return None
    if value in (True, 1, "1", "true", "True", "是"):
        return True
    if value in (False, 0, "0", "false", "False", "否"):
        return False
    return None


def _date_parts(value: Any) -> tuple[str | None, int | None, int | None]:
    normalized = _normalize_date(value)
    if not normalized or len(normalized) != 10 or normalized[4] != "-":
        return normalized, None, None
    return normalized, int(normalized[:4]), int(normalized[5:7])


def _normalize_date(value: Any) -> str | None:
    text = _clean_text(value)
    if not text:
        return None
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return text


def _extract_year_int(value: Any) -> int | None:
    text = _clean_text(value)
    if not text:
        return None
    digits = "".join(character for character in text if character.isdigit())
    if len(digits) < 4:
        return None
    return int(digits[:4])


def _dimension_key(org_name: str, display_name: str) -> str:
    return f"{org_name}::{display_name}"


def _fact_key(
    employee_id: str,
    label: str,
    properties: dict[str, Any],
    *,
    exclude: set[str],
) -> str:
    payload = {
        key: properties[key]
        for key in sorted(properties)
        if key not in exclude
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]
    return f"{employee_id}:{label}:{digest}"


def _read_parquet(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    dataframe = pd.read_parquet(path)
    return [dict(row) for row in dataframe.to_dict(orient="records")]


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if hasattr(value, "tolist"):
        return value.tolist()
    return [value]


def _first_entity_id(entity_by_title: dict[str, list[str]], title: Any) -> str | None:
    ids = entity_by_title.get(str(title), [])
    if not ids:
        return None
    return ids[0]

