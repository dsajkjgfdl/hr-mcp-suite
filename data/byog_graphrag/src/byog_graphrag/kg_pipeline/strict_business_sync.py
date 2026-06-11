"""Helpers for strict employee-subtree replacement in the business graph."""

from __future__ import annotations

from .models import CypherStatement, EmployeeProfile, ProfileDelta
from .neo4j_sync import build_business_graph_statements

FACT_REL_TYPES = [
    "HAS_EDUCATION",
    "HAS_WORK_EXPERIENCE",
    "HAS_PROJECT_EXPERIENCE",
    "HAS_QUALIFICATION",
    "HAS_HONOR_REWARD",
    "HAS_CONTRACT",
    "HAS_PERFORMANCE",
    "HAS_EMPLOYMENT_CHANGE",
    "HAS_TITLE",
    "HAS_SOCIAL_RELATION",
]


def build_delete_employee_subtree_statements(
    employee_ids: list[str],
) -> list[CypherStatement]:
    """Delete the employee node and all fact nodes that belong only to that employee."""
    fact_pattern = "|".join(FACT_REL_TYPES)
    statements: list[CypherStatement] = []
    for employee_id in sorted(set(employee_ids)):
        statements.append(
            CypherStatement(
                query=(
                    f"MATCH (employee:Employee {{employee_id: $employee_id}}) "
                    f"OPTIONAL MATCH (employee)-[:{fact_pattern}]->(fact) "
                    "WITH employee, collect(DISTINCT fact) AS facts "
                    "FOREACH (node IN facts | DETACH DELETE node) "
                    "DETACH DELETE employee"
                ),
                parameters={"employee_id": employee_id},
            )
        )
    return statements


def build_dimension_cleanup_statements() -> list[CypherStatement]:
    """Delete shared dimension nodes that no longer have inbound business edges."""
    return [
        CypherStatement(
            query="MATCH (school:School) WHERE NOT ()-[:AT_SCHOOL]->(school) DETACH DELETE school",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (department:Department) WHERE NOT ()-[:CURRENTLY_IN_DEPARTMENT|RELATES_TO_DEPARTMENT]->(department) DETACH DELETE department",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (position:Position) WHERE NOT ()-[:CURRENTLY_IN_POSITION|RELATES_TO_POSITION]->(position) DETACH DELETE position",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (organization:Organization) WHERE NOT ()-[:BELONGS_TO_ORGANIZATION]->(organization) DETACH DELETE organization",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (org_unit:OrgUnit) WHERE NOT (org_unit)-[:CONTAINS_ORG_UNIT*0..]->(:OrgUnit)<-[:CURRENTLY_ASSIGNED_TO_ORG_UNIT]-(:Employee) DETACH DELETE org_unit",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (qualification_type:QualificationType) WHERE NOT ()-[:OF_QUALIFICATION_TYPE]->(qualification_type) DETACH DELETE qualification_type",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (honor_type:HonorType) WHERE NOT ()-[:OF_HONOR_TYPE]->(honor_type) DETACH DELETE honor_type",
            parameters={},
        ),
        CypherStatement(
            query="MATCH (contract_type:ContractType) WHERE NOT ()-[:OF_CONTRACT_TYPE]->(contract_type) DETACH DELETE contract_type",
            parameters={},
        ),
    ]


def build_strict_business_sync_statements(
    *,
    changed_profiles: list[EmployeeProfile],
    delta: ProfileDelta,
    run_id: str,
) -> list[CypherStatement]:
    """Build a strict-sync batch: delete changed/deleted employees, rebuild changed ones, clean up dimensions."""
    changed_ids = {profile.employee_id for profile in changed_profiles}
    delete_ids = sorted(changed_ids | set(delta.deleted_employee_ids))

    statements: list[CypherStatement] = []
    statements.extend(build_delete_employee_subtree_statements(delete_ids))
    statements.extend(build_business_graph_statements(changed_profiles, run_id))
    statements.extend(build_dimension_cleanup_statements())
    return statements
