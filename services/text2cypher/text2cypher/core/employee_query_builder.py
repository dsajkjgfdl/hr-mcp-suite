from __future__ import annotations

from text2cypher.core.employee_query_models import EmployeeQueryStatement


CURRENT_EMPLOYEE_SCOPE = """(
    (e)-[:CURRENTLY_IN_DEPARTMENT]->(:Department)
    OR (e)-[:CURRENTLY_IN_POSITION]->(:Position)
  )"""


FILTER_FRAGMENTS = {
    "titles": """EXISTS {
      MATCH (e)-[:HAS_TITLE]->(t:Title)
      WHERE t.title_name IN $titles
    }""",
    "departments": """EXISTS {
      MATCH (e)-[:CURRENTLY_ASSIGNED_TO_ORG_UNIT]->(leaf:OrgUnit)
      MATCH (target:OrgUnit)-[:CONTAINS_ORG_UNIT*0..]->(leaf)
      WHERE target.org_unit_name IN $departments
    }""",
    "positions": """EXISTS {
      MATCH (e)-[:CURRENTLY_IN_POSITION]->(p:Position)
      WHERE p.position_name IN $positions
    }""",
    "subsidiaries": "e.current_org_name IN $subsidiaries",
    "majors": """EXISTS {
      MATCH (e)-[:HAS_EDUCATION]->(ed:EducationExperience)
      WHERE ed.major IN $majors
    }""",
    "projects": """EXISTS {
      MATCH (e)-[:HAS_PROJECT_EXPERIENCE]->(pe:ProjectExperience)
      WHERE pe.project_name IN $projects
    }""",
    "performance_ratings": """EXISTS {
      MATCH (pa:PerformanceAssessment)
      WHERE pa.employee_id = e.employee_id
      WITH pa
      ORDER BY coalesce(pa.assessment_year_int, -1) DESC, pa.performance_key DESC
      LIMIT 1
      WITH pa
      WHERE pa.assessment_result IN $performance_ratings
      RETURN pa
    }""",
    "schools": """EXISTS {
      MATCH (e)-[:HAS_EDUCATION]->(ed:EducationExperience)
      WHERE ed.school_name IN $schools
    }""",
}


EVIDENCE_SUBQUERIES = {
    "titles": """CALL {
  WITH e
  MATCH (e)-[:HAS_TITLE]->(matched_title:Title)
  WHERE matched_title.title_name IN $titles
  RETURN collect(DISTINCT matched_title.title_name) AS matched_titles
}""",
    "departments": """CALL {
  WITH e
  MATCH (e)-[:CURRENTLY_ASSIGNED_TO_ORG_UNIT]->(leaf:OrgUnit)
  MATCH (target:OrgUnit)-[:CONTAINS_ORG_UNIT*0..]->(leaf)
  WHERE target.org_unit_name IN $departments
  RETURN collect(DISTINCT target.org_unit_name) AS matched_departments
}""",
    "positions": """CALL {
  WITH e
  MATCH (e)-[:CURRENTLY_IN_POSITION]->(matched_position:Position)
  WHERE matched_position.position_name IN $positions
  RETURN collect(DISTINCT matched_position.position_name) AS matched_positions
}""",
    "majors": """CALL {
  WITH e
  MATCH (e)-[:HAS_EDUCATION]->(matched_major:EducationExperience)
  WHERE matched_major.major IN $majors
  RETURN collect(DISTINCT matched_major.major) AS matched_majors
}""",
    "projects": """CALL {
  WITH e
  MATCH (e)-[:HAS_PROJECT_EXPERIENCE]->(matched_project:ProjectExperience)
  WHERE matched_project.project_name IN $projects
  RETURN collect(DISTINCT matched_project.project_name) AS matched_projects
}""",
    "performance_ratings": """CALL {
  WITH e
  MATCH (matched_performance:PerformanceAssessment)
  WHERE matched_performance.employee_id = e.employee_id
  WITH matched_performance
  ORDER BY coalesce(matched_performance.assessment_year_int, -1) DESC,
    matched_performance.performance_key DESC
  LIMIT 1
  WITH matched_performance
  WHERE matched_performance.assessment_result IN $performance_ratings
  RETURN collect(matched_performance.assessment_result) AS matched_performance_ratings
}""",
    "schools": """CALL {
  WITH e
  MATCH (e)-[:HAS_EDUCATION]->(matched_school:EducationExperience)
  WHERE matched_school.school_name IN $schools
  RETURN collect(DISTINCT matched_school.school_name) AS matched_schools
}""",
}


class EmployeePresetCypherBuilder:
    def build_page_query(
        self,
        *,
        selected_values: dict[str, list[str]],
        offset: int,
        limit: int,
    ) -> EmployeeQueryStatement:
        filters = [FILTER_FRAGMENTS[dimension] for dimension in selected_values]
        where = "\n  AND ".join([CURRENT_EMPLOYEE_SCOPE, *filters])
        cypher = f"""MATCH (e:Employee)
WHERE {where}
RETURN DISTINCT e.employee_id AS employee_id
ORDER BY employee_id
SKIP $offset
LIMIT $fetch_limit"""
        parameters = {
            dimension: list(values)
            for dimension, values in selected_values.items()
        }
        parameters.update({"offset": offset, "fetch_limit": limit + 1})
        return EmployeeQueryStatement(cypher=cypher, parameters=parameters)

    def build_card_query(
        self,
        *,
        employee_ids: list[str],
        selected_values: dict[str, list[str]],
    ) -> EmployeeQueryStatement:
        subqueries = [
            """CALL {
  WITH e
  OPTIONAL MATCH (e)-[:HAS_TITLE]->(title:Title)
  RETURN collect(DISTINCT title.title_name) AS titles
}"""
        ]
        evidence_entries: list[str] = []
        for dimension in selected_values:
            if dimension == "subsidiaries":
                evidence_entries.append(
                    "subsidiaries: CASE WHEN e.current_org_name IN $subsidiaries "
                    "THEN [e.current_org_name] ELSE [] END"
                )
                continue
            subqueries.append(EVIDENCE_SUBQUERIES[dimension])
            evidence_entries.append(f"{dimension}: matched_{dimension}")

        evidence_map = "{" + ", ".join(evidence_entries) + "}"
        cypher = f"""MATCH (e:Employee)
WHERE e.employee_id IN $employee_ids
{chr(10).join(subqueries)}
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS name,
  e.current_org_name AS current_subsidiary,
  e.current_department_name AS current_department,
  e.current_position_name AS current_position,
  titles,
  {evidence_map} AS matched_evidence
ORDER BY employee_id"""
        parameters = {
            dimension: list(values)
            for dimension, values in selected_values.items()
        }
        parameters["employee_ids"] = list(employee_ids)
        return EmployeeQueryStatement(cypher=cypher, parameters=parameters)
