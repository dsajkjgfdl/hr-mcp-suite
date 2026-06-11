from __future__ import annotations

from neo4j import GraphDatabase

from byog_graphrag.config import ExportFlags, Neo4jSettings

EMPLOYEE_QUERY = """
MATCH (e:Employee)
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  e.gender AS gender,
  e.age_band AS age_band,
  e.hire_year AS hire_year,
  e.current_org_name AS current_org_name,
  e.current_department_name AS current_department_name,
  e.current_position_name AS current_position_name,
  e.current_center_name AS current_center_name,
  e.current_org_unit_name AS current_org_unit_name,
  e.current_org_unit_path AS current_org_unit_path
"""

ORGANIZATION_QUERY = """
MATCH (o:Organization)
RETURN o.org_name AS org_name
"""

DEPARTMENT_QUERY = """
MATCH (d:Department)
RETURN d.org_name AS org_name, d.department_name AS department_name
"""

ORG_UNIT_QUERY = """
MATCH (ou:OrgUnit)
RETURN
  ou.org_unit_key AS org_unit_key,
  ou.org_unit_name AS org_unit_name,
  ou.full_path AS full_path,
  ou.level AS level,
  ou.parent_key AS parent_key,
  ou.parent_path AS parent_path,
  ou.org_name AS org_name,
  ou.center_name AS center_name
"""

ORG_UNIT_LINK_QUERY = """
MATCH (parent:OrgUnit)-[:CONTAINS_ORG_UNIT]->(child:OrgUnit)
RETURN
  parent.org_unit_key AS parent_key,
  parent.full_path AS parent_path,
  child.org_unit_key AS child_key,
  child.full_path AS child_path
"""

POSITION_QUERY = """
MATCH (p:Position)
RETURN p.org_name AS org_name, p.position_name AS position_name
"""

SCHOOL_QUERY = """
MATCH (s:School)
RETURN s.school_name AS school_name, s.school_type AS school_type
"""

EDUCATION_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_EDUCATION]->(ed:EducationExperience)-[:AT_SCHOOL]->(s:School)
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  ed.education_key AS education_key,
  s.school_name AS school_name,
  s.school_type AS school_type,
  ed.major AS major,
  ed.degree AS degree,
  ed.start_date AS start_date,
  ed.end_date AS end_date,
  ed.is_highest_degree AS is_highest_degree
"""

WORK_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_WORK_EXPERIENCE]->(w:WorkExperience)
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  w.work_experience_key AS work_experience_key,
  w.company_name AS company_name,
  w.role_name AS role_name,
  w.experience_type AS experience_type,
  w.start_date AS start_date,
  w.end_date AS end_date,
  w.description AS description
"""

PROJECT_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_PROJECT_EXPERIENCE]->(p:ProjectExperience)
WHERE p.project_name IS NOT NULL
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  p.project_key AS project_key,
  p.project_name AS project_name,
  p.role_name AS role_name,
  p.start_date AS start_date,
  p.end_date AS end_date,
  p.description AS description
"""

EMPLOYMENT_CHANGE_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_EMPLOYMENT_CHANGE]->(c:EmploymentChange)
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  c.change_key AS change_key,
  c.change_type AS change_type,
  c.change_reason AS change_reason,
  c.department_name AS department_name,
  c.position_name AS position_name,
  c.employment_status AS employment_status,
  c.start_date AS start_date,
  c.end_date AS end_date
"""

QUALIFICATION_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_QUALIFICATION]->(q:Qualification)
RETURN
  e.employee_id AS employee_id,
  q.qualification_key AS qualification_key,
  q.qualification_type_name AS qualification_type_name,
  q.qualification_name AS qualification_name,
  q.qualification_level AS qualification_level,
  q.issued_at AS issued_at,
  q.issuer_name AS issuer_name
"""

TITLE_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_TITLE]->(t:Title)
RETURN
  e.employee_id AS employee_id,
  t.title_key AS title_key,
  t.title_name AS title_name,
  t.title_level AS title_level
"""

HONOR_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_HONOR_REWARD]->(h:HonorReward)
RETURN
  e.employee_id AS employee_id,
  h.honor_reward_key AS honor_reward_key,
  h.honor_type_name AS honor_type_name,
  h.content AS content,
  h.occurred_at AS occurred_at,
  h.issuer_name AS issuer_name
"""

CONTRACT_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_CONTRACT]->(c:Contract)
RETURN
  e.employee_id AS employee_id,
  c.contract_key AS contract_key,
  c.contract_type_name AS contract_type_name,
  c.contract_term AS contract_term,
  c.contract_status AS contract_status,
  c.start_date AS start_date,
  c.end_date AS end_date
"""

PERFORMANCE_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_PERFORMANCE]->(p:PerformanceAssessment)
RETURN
  e.employee_id AS employee_id,
  p.performance_key AS performance_key,
  p.assessment_year AS assessment_year,
  p.assessment_result AS assessment_result
"""

SOCIAL_RELATION_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_SOCIAL_RELATION]->(s:SocialRelation)
RETURN
  e.employee_id AS employee_id,
  s.social_relation_key AS social_relation_key,
  s.name AS name,
  s.relationship_to_employee AS relationship_to_employee,
  s.company_name AS company_name,
  s.phone_number AS phone_number
"""

EDUCATION_LINK_QUERY = """
MATCH (e:Employee)-[:HAS_EDUCATION]->(ed:EducationExperience)-[:AT_SCHOOL]->(s:School)
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  s.school_name AS school_name,
  ed.major AS major,
  ed.degree AS degree
"""

PROJECT_QUERY = """
MATCH (:Employee)-[:HAS_PROJECT_EXPERIENCE]->(p:ProjectExperience)
WHERE p.project_name IS NOT NULL
RETURN DISTINCT p.project_name AS project_name
"""

PROJECT_LINK_QUERY = """
MATCH (e:Employee)-[:HAS_PROJECT_EXPERIENCE]->(p:ProjectExperience)
WHERE p.project_name IS NOT NULL
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  p.project_name AS project_name,
  p.role_name AS role_name
"""


SCOPED_EMPLOYEE_QUERY = """
MATCH (e:Employee)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  e.gender AS gender,
  e.age_band AS age_band,
  e.hire_year AS hire_year,
  e.current_org_name AS current_org_name,
  e.current_department_name AS current_department_name,
  e.current_position_name AS current_position_name,
  e.current_center_name AS current_center_name,
  e.current_org_unit_name AS current_org_unit_name,
  e.current_org_unit_path AS current_org_unit_path
"""

SCOPED_ORGANIZATION_QUERY = """
MATCH (e:Employee)
WHERE e.employee_id IN $employee_ids
  AND e.current_org_name IS NOT NULL
RETURN DISTINCT e.current_org_name AS org_name
"""

SCOPED_DEPARTMENT_QUERY = """
MATCH (e:Employee)
WHERE e.employee_id IN $employee_ids
  AND e.current_org_name IS NOT NULL
  AND e.current_department_name IS NOT NULL
RETURN DISTINCT
  e.current_org_name AS org_name,
  e.current_department_name AS department_name
UNION
MATCH (e:Employee)-[:HAS_EMPLOYMENT_CHANGE]->(c:EmploymentChange)
WHERE e.employee_id IN $employee_ids
  AND e.current_org_name IS NOT NULL
  AND c.department_name IS NOT NULL
RETURN DISTINCT
  e.current_org_name AS org_name,
  c.department_name AS department_name
"""

SCOPED_ORG_UNIT_QUERY = """
MATCH (e:Employee)-[:CURRENTLY_ASSIGNED_TO_ORG_UNIT]->(leaf:OrgUnit)
WHERE e.employee_id IN $employee_ids
MATCH (root:OrgUnit)-[:CONTAINS_ORG_UNIT*0..]->(leaf)
RETURN DISTINCT
  root.org_unit_key AS org_unit_key,
  root.org_unit_name AS org_unit_name,
  root.full_path AS full_path,
  root.level AS level,
  root.parent_key AS parent_key,
  root.parent_path AS parent_path,
  root.org_name AS org_name,
  root.center_name AS center_name
"""

SCOPED_ORG_UNIT_LINK_QUERY = """
MATCH (e:Employee)-[:CURRENTLY_ASSIGNED_TO_ORG_UNIT]->(leaf:OrgUnit)
WHERE e.employee_id IN $employee_ids
MATCH (parent:OrgUnit)-[:CONTAINS_ORG_UNIT]->(child:OrgUnit)-[:CONTAINS_ORG_UNIT*0..]->(leaf)
RETURN DISTINCT
  parent.org_unit_key AS parent_key,
  parent.full_path AS parent_path,
  child.org_unit_key AS child_key,
  child.full_path AS child_path
"""

SCOPED_POSITION_QUERY = """
MATCH (e:Employee)
WHERE e.employee_id IN $employee_ids
  AND e.current_org_name IS NOT NULL
  AND e.current_position_name IS NOT NULL
RETURN DISTINCT
  e.current_org_name AS org_name,
  e.current_position_name AS position_name
UNION
MATCH (e:Employee)-[:HAS_EMPLOYMENT_CHANGE]->(c:EmploymentChange)
WHERE e.employee_id IN $employee_ids
  AND e.current_org_name IS NOT NULL
  AND c.position_name IS NOT NULL
RETURN DISTINCT
  e.current_org_name AS org_name,
  c.position_name AS position_name
"""

SCOPED_SCHOOL_QUERY = """
MATCH (e:Employee)-[:HAS_EDUCATION]->(:EducationExperience)-[:AT_SCHOOL]->(s:School)
WHERE e.employee_id IN $employee_ids
RETURN DISTINCT
  s.school_name AS school_name,
  s.school_type AS school_type
"""

SCOPED_PROJECT_QUERY = """
MATCH (e:Employee)-[:HAS_PROJECT_EXPERIENCE]->(p:ProjectExperience)
WHERE e.employee_id IN $employee_ids
  AND p.project_name IS NOT NULL
RETURN DISTINCT p.project_name AS project_name
"""

SCOPED_EDUCATION_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_EDUCATION]->(ed:EducationExperience)-[:AT_SCHOOL]->(s:School)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  ed.education_key AS education_key,
  s.school_name AS school_name,
  s.school_type AS school_type,
  ed.major AS major,
  ed.degree AS degree,
  ed.start_date AS start_date,
  ed.end_date AS end_date,
  ed.is_highest_degree AS is_highest_degree
"""

SCOPED_WORK_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_WORK_EXPERIENCE]->(w:WorkExperience)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  w.work_experience_key AS work_experience_key,
  w.company_name AS company_name,
  w.role_name AS role_name,
  w.experience_type AS experience_type,
  w.start_date AS start_date,
  w.end_date AS end_date,
  w.description AS description
"""

SCOPED_PROJECT_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_PROJECT_EXPERIENCE]->(p:ProjectExperience)
WHERE e.employee_id IN $employee_ids
  AND p.project_name IS NOT NULL
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  p.project_key AS project_key,
  p.project_name AS project_name,
  p.role_name AS role_name,
  p.start_date AS start_date,
  p.end_date AS end_date,
  p.description AS description
"""

SCOPED_EMPLOYMENT_CHANGE_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_EMPLOYMENT_CHANGE]->(c:EmploymentChange)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  c.change_key AS change_key,
  c.change_type AS change_type,
  c.change_reason AS change_reason,
  c.department_name AS department_name,
  c.position_name AS position_name,
  c.employment_status AS employment_status,
  c.start_date AS start_date,
  c.end_date AS end_date
"""

SCOPED_QUALIFICATION_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_QUALIFICATION]->(q:Qualification)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  q.qualification_key AS qualification_key,
  q.qualification_type_name AS qualification_type_name,
  q.qualification_name AS qualification_name,
  q.qualification_level AS qualification_level,
  q.issued_at AS issued_at,
  q.issuer_name AS issuer_name
"""

SCOPED_TITLE_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_TITLE]->(t:Title)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  t.title_key AS title_key,
  t.title_name AS title_name,
  t.title_level AS title_level
"""

SCOPED_HONOR_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_HONOR_REWARD]->(h:HonorReward)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  h.honor_reward_key AS honor_reward_key,
  h.honor_type_name AS honor_type_name,
  h.content AS content,
  h.occurred_at AS occurred_at,
  h.issuer_name AS issuer_name
"""

SCOPED_CONTRACT_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_CONTRACT]->(c:Contract)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  c.contract_key AS contract_key,
  c.contract_type_name AS contract_type_name,
  c.contract_term AS contract_term,
  c.contract_status AS contract_status,
  c.start_date AS start_date,
  c.end_date AS end_date
"""

SCOPED_PERFORMANCE_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_PERFORMANCE]->(p:PerformanceAssessment)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  p.performance_key AS performance_key,
  p.assessment_year AS assessment_year,
  p.assessment_result AS assessment_result
"""

SCOPED_SOCIAL_RELATION_DETAIL_QUERY = """
MATCH (e:Employee)-[:HAS_SOCIAL_RELATION]->(s:SocialRelation)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  s.social_relation_key AS social_relation_key,
  s.name AS name,
  s.relationship_to_employee AS relationship_to_employee,
  s.company_name AS company_name,
  s.phone_number AS phone_number
"""

SCOPED_EDUCATION_LINK_QUERY = """
MATCH (e:Employee)-[:HAS_EDUCATION]->(ed:EducationExperience)-[:AT_SCHOOL]->(s:School)
WHERE e.employee_id IN $employee_ids
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  s.school_name AS school_name,
  ed.major AS major,
  ed.degree AS degree
"""

SCOPED_PROJECT_LINK_QUERY = """
MATCH (e:Employee)-[:HAS_PROJECT_EXPERIENCE]->(p:ProjectExperience)
WHERE e.employee_id IN $employee_ids
  AND p.project_name IS NOT NULL
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  p.project_name AS project_name,
  p.role_name AS role_name
"""


def _run_query(
    session,
    query: str,
    parameters: dict[str, object] | None = None,
) -> list[dict[str, object]]:
    return [dict(record) for record in session.run(query, parameters or {})]


def read_graph_evidence(
    settings: Neo4jSettings,
    flags: ExportFlags | None = None,
) -> dict[str, list[dict[str, object]]]:
    flags = flags or ExportFlags()
    driver = GraphDatabase.driver(settings.uri, auth=(settings.username, settings.password))
    try:
        with driver.session(database=settings.database) as session:
            payload = {
                "employees": _run_query(session, EMPLOYEE_QUERY),
                "organizations": _run_query(session, ORGANIZATION_QUERY),
                "departments": _run_query(session, DEPARTMENT_QUERY),
                "org_units": _run_query(session, ORG_UNIT_QUERY),
                "org_unit_links": _run_query(session, ORG_UNIT_LINK_QUERY),
                "positions": _run_query(session, POSITION_QUERY),
                "schools": _run_query(session, SCHOOL_QUERY),
                "projects": _run_query(session, PROJECT_QUERY),
                "education_links": _run_query(session, EDUCATION_LINK_QUERY),
                "project_links": _run_query(session, PROJECT_LINK_QUERY),
                "education_details": _run_query(session, EDUCATION_DETAIL_QUERY),
                "work_details": _run_query(session, WORK_DETAIL_QUERY),
                "project_details": _run_query(session, PROJECT_DETAIL_QUERY),
                "employment_change_details": _run_query(session, EMPLOYMENT_CHANGE_DETAIL_QUERY),
                "qualification_details": _run_query(session, QUALIFICATION_DETAIL_QUERY),
                "title_details": _run_query(session, TITLE_DETAIL_QUERY),
                "honor_details": _run_query(session, HONOR_DETAIL_QUERY),
            }
            payload["contract_details"] = (
                _run_query(session, CONTRACT_DETAIL_QUERY) if flags.include_contract_details else []
            )
            payload["performance_details"] = (
                _run_query(session, PERFORMANCE_DETAIL_QUERY)
                if flags.include_performance_details
                else []
            )
            payload["social_relation_details"] = (
                _run_query(session, SOCIAL_RELATION_DETAIL_QUERY)
                if flags.include_social_relations
                else []
            )
            return payload
    finally:
        driver.close()


def read_graph_evidence_for_employee_ids(
    settings: Neo4jSettings,
    employee_ids: list[str],
    flags: ExportFlags | None = None,
) -> dict[str, list[dict[str, object]]]:
    if not employee_ids:
        return {
            "employees": [],
            "organizations": [],
            "departments": [],
            "org_units": [],
            "org_unit_links": [],
            "positions": [],
            "schools": [],
            "projects": [],
            "education_links": [],
            "project_links": [],
            "education_details": [],
            "work_details": [],
            "project_details": [],
            "employment_change_details": [],
            "qualification_details": [],
            "title_details": [],
            "honor_details": [],
            "contract_details": [],
            "performance_details": [],
            "social_relation_details": [],
        }

    flags = flags or ExportFlags()
    parameters = {"employee_ids": employee_ids}
    driver = GraphDatabase.driver(settings.uri, auth=(settings.username, settings.password))
    try:
        with driver.session(database=settings.database) as session:
            payload = {
                "employees": _run_query(session, SCOPED_EMPLOYEE_QUERY, parameters),
                "organizations": _run_query(
                    session, SCOPED_ORGANIZATION_QUERY, parameters
                ),
                "departments": _run_query(session, SCOPED_DEPARTMENT_QUERY, parameters),
                "org_units": _run_query(session, SCOPED_ORG_UNIT_QUERY, parameters),
                "org_unit_links": _run_query(
                    session, SCOPED_ORG_UNIT_LINK_QUERY, parameters
                ),
                "positions": _run_query(session, SCOPED_POSITION_QUERY, parameters),
                "schools": _run_query(session, SCOPED_SCHOOL_QUERY, parameters),
                "projects": _run_query(session, SCOPED_PROJECT_QUERY, parameters),
                "education_links": _run_query(
                    session, SCOPED_EDUCATION_LINK_QUERY, parameters
                ),
                "project_links": _run_query(
                    session, SCOPED_PROJECT_LINK_QUERY, parameters
                ),
                "education_details": _run_query(
                    session, SCOPED_EDUCATION_DETAIL_QUERY, parameters
                ),
                "work_details": _run_query(
                    session, SCOPED_WORK_DETAIL_QUERY, parameters
                ),
                "project_details": _run_query(
                    session, SCOPED_PROJECT_DETAIL_QUERY, parameters
                ),
                "employment_change_details": _run_query(
                    session, SCOPED_EMPLOYMENT_CHANGE_DETAIL_QUERY, parameters
                ),
                "qualification_details": _run_query(
                    session, SCOPED_QUALIFICATION_DETAIL_QUERY, parameters
                ),
                "title_details": _run_query(
                    session, SCOPED_TITLE_DETAIL_QUERY, parameters
                ),
                "honor_details": _run_query(
                    session, SCOPED_HONOR_DETAIL_QUERY, parameters
                ),
            }
            payload["contract_details"] = (
                _run_query(session, SCOPED_CONTRACT_DETAIL_QUERY, parameters)
                if flags.include_contract_details
                else []
            )
            payload["performance_details"] = (
                _run_query(session, SCOPED_PERFORMANCE_DETAIL_QUERY, parameters)
                if flags.include_performance_details
                else []
            )
            payload["social_relation_details"] = (
                _run_query(session, SCOPED_SOCIAL_RELATION_DETAIL_QUERY, parameters)
                if flags.include_social_relations
                else []
            )
            return payload
    finally:
        driver.close()
