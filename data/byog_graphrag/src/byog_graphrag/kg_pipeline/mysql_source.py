"""MySQL extraction and in-memory aggregation for the HR demo dataset."""

from __future__ import annotations

import importlib
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .models import EmployeeProfile

MYSQL_TABLES = [
    "employee_info",
    "education",
    "work_experience",
    "qualification",
    "honor_reward",
    "social_relation",
    "employee_contract",
    "performance",
    "employee_change",
    "employee_department",
]
OPTIONAL_MYSQL_TABLES = set(MYSQL_TABLES) - {"employee_info"}

CURRENT_EMPLOYMENT_END_DATE_PREFIX = "2199"
TERMINAL_EMPLOYMENT_STATUSES = frozenset(
    {
        "离职",
        "辞职",
        "辞退",
        "退休",
        "实习终止",
        "返聘终止",
    }
)


def _normalized_text(value: Any, default: str = "未填写") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or default
    return str(value)


def _sorted_records(
    records: list[dict[str, Any]], time_keys: list[str]
) -> list[dict[str, Any]]:
    def sort_key(record: dict[str, Any]) -> tuple[str, ...]:
        return tuple(_normalized_text(record.get(key), "") for key in time_keys)

    return sorted(records, key=sort_key)


def _coerce_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _latest_non_empty_value(
    records: list[dict[str, Any]], field_name: str
) -> str | None:
    for record in reversed(records):
        value = _normalized_text(record.get(field_name), "")
        if value:
            return value
    return None


def _first_record(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    return records[0] if records else None


def _org_path_levels(record: dict[str, Any] | None) -> list[str]:
    if not record:
        return []

    levels: list[str] = []
    for index in range(1, 7):
        value = _normalized_text(record.get(f"架构层级{index}"), "")
        if value:
            levels.append(value)

    if levels:
        return levels

    org_path = _normalized_text(record.get("组织架构"), "")
    return [part.strip() for part in org_path.split("_") if part.strip()]


def _is_missing_table_error(error: Exception) -> bool:
    text = str(error).lower()
    return "1146" in text or "doesn't exist" in text or "does not exist" in text


def _is_current_employment_change(record: dict[str, Any]) -> bool:
    end_date = _normalized_text(record.get("结束日期"), "")
    employment_status = _normalized_text(record.get("用工关系状态"), "")
    return (
        end_date.startswith(CURRENT_EMPLOYMENT_END_DATE_PREFIX)
        and employment_status not in TERMINAL_EMPLOYMENT_STATUSES
    )


@dataclass(slots=True)
class MySQLConfig:
    """Connection settings for the HR MySQL source."""

    host: str = "127.0.0.1"
    port: int = 3306
    user: str = "root"
    password: str = ""
    database: str = "test"
    charset: str = "utf8mb4"


def connect_mysql(config: MySQLConfig) -> Any:
    """Open a DB-API compatible MySQL connection using an optional driver."""
    for module_name in ("pymysql", "mysql.connector"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        if module_name == "pymysql":
            return module.connect(
                host=config.host,
                port=config.port,
                user=config.user,
                password=config.password,
                database=config.database,
                charset=config.charset,
                cursorclass=module.cursors.DictCursor,
            )
        return module.connect(
            host=config.host,
            port=config.port,
            user=config.user,
            password=config.password,
            database=config.database,
            charset=config.charset,
        )

    msg = (
        "No MySQL driver is installed. Install `pymysql` or `mysql-connector-python` "
        "to use the MySQL extraction commands."
    )
    raise ImportError(msg)


class MySQLEmployeeSource:
    """Read the HR demo tables and assemble employee profiles."""

    def __init__(self, connection: Any):
        self.connection = connection

    def fetch_rows_by_table(
        self, employee_ids: list[str] | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        """Fetch source rows from the configured HR tables."""
        return {
            table_name: self._fetch_table(table_name, employee_ids)
            for table_name in MYSQL_TABLES
        }

    def fetch_profiles(
        self, employee_ids: list[str] | None = None
    ) -> list[EmployeeProfile]:
        """Fetch rows and aggregate them into canonical employee profiles."""
        return assemble_profiles_from_rows(self.fetch_rows_by_table(employee_ids))

    def _fetch_table(
        self, table_name: str, employee_ids: list[str] | None = None
    ) -> list[dict[str, Any]]:
        query = f"SELECT * FROM `{table_name}`"
        params: list[str] = []
        if employee_ids:
            placeholders = ", ".join(["%s"] * len(employee_ids))
            query += f" WHERE `员工编号` IN ({placeholders})"
            params.extend(employee_ids)

        cursor = self.connection.cursor()
        try:
            try:
                cursor.execute(query, params)
            except Exception as exc:
                if table_name in OPTIONAL_MYSQL_TABLES and _is_missing_table_error(exc):
                    return []
                raise
            rows = cursor.fetchall()
            if not rows:
                return []
            if isinstance(rows[0], dict):
                return [dict(row) for row in rows]
            columns = [description[0] for description in cursor.description]
            return [dict(zip(columns, row, strict=False)) for row in rows]
        finally:
            close = getattr(cursor, "close", None)
            if callable(close):
                close()


def assemble_profiles_from_rows(
    rows_by_table: dict[str, list[dict[str, Any]]],
) -> list[EmployeeProfile]:
    """Group source rows by employee and build stable employee profiles."""
    employee_rows = rows_by_table.get("employee_info", [])
    grouped_rows: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for table_name, rows in rows_by_table.items():
        if table_name == "employee_info":
            continue
        for row in rows:
            employee_id = _normalized_text(row.get("员工编号"), "")
            if employee_id:
                grouped_rows[employee_id][table_name].append(dict(row))

    profiles: list[EmployeeProfile] = []
    for employee_row in sorted(
        employee_rows, key=lambda row: _normalized_text(row.get("员工编号"), "")
    ):
        employee_id = _normalized_text(employee_row.get("员工编号"), "")
        if not employee_id:
            continue

        grouped = grouped_rows[employee_id]
        titles: list[dict[str, Any]] = []
        highest_title = _normalized_text(employee_row.get("最高职称内容"), "")
        highest_level = _normalized_text(employee_row.get("最高职称级别"), "")
        if highest_title:
            titles.append(
                {
                    "职称级别": highest_level,
                    "职称内容": highest_title,
                }
            )

        work_rows = _sorted_records(
            [dict(row) for row in grouped.get("work_experience", [])],
            ["开始时间", "结束时间"],
        )
        work_experiences = [
            row
            for row in work_rows
            if "项目" not in _normalized_text(row.get("经历类型"), "")
        ]
        projects = [
            row
            for row in work_rows
            if "项目" in _normalized_text(row.get("经历类型"), "")
        ]

        change_records = _sorted_records(
            [dict(row) for row in grouped.get("employee_change", [])],
            ["开始日期", "结束日期"],
        )
        current_change_records = [
            record for record in change_records if _is_current_employment_change(record)
        ]
        department_snapshot = _first_record(
            [dict(row) for row in grouped.get("employee_department", [])]
        )
        org_path_levels = _org_path_levels(department_snapshot)
        current_org_path = _normalized_text(
            department_snapshot.get("组织架构") if department_snapshot else None,
            "",
        )
        current_org_unit_name = _normalized_text(
            department_snapshot.get("末级部门") if department_snapshot else None,
            "",
        ) or (org_path_levels[-1] if org_path_levels else None)

        profiles.append(
            EmployeeProfile(
                employee_id=employee_id,
                employee_name=_normalized_text(employee_row.get("员工姓名"), ""),
                org_name=_normalized_text(
                    employee_row.get("组织")
                    or (department_snapshot.get("组织") if department_snapshot else None),
                    "",
                ),
                gender=_normalized_text(employee_row.get("性别")),
                age=employee_row.get("年龄"),
                age_band=_normalized_text(employee_row.get("年龄分段")),
                birth_date=_normalized_text(employee_row.get("出生日期")),
                hire_date=_normalized_text(employee_row.get("入司日期")),
                tenure_years=_coerce_float(employee_row.get("司龄_年_")),
                marital_status=_normalized_text(employee_row.get("婚姻状况")),
                native_place=_normalized_text(employee_row.get("籍贯")),
                ethnicity=_normalized_text(employee_row.get("民族")),
                political_status=_normalized_text(employee_row.get("政治面貌")),
                confidential_flag=employee_row.get("是否涉密"),
                current_department_name=_latest_non_empty_value(
                    current_change_records, "部门"
                ),
                current_position_name=_latest_non_empty_value(
                    current_change_records, "职位"
                ),
                current_center_name=_normalized_text(
                    department_snapshot.get("中心") if department_snapshot else None,
                    "",
                ),
                current_org_path=current_org_path,
                current_org_unit_name=current_org_unit_name,
                current_org_path_levels=org_path_levels,
                educations=_sorted_records(
                    [dict(row) for row in grouped.get("education", [])],
                    ["入学时间", "毕业时间"],
                ),
                work_experiences=work_experiences,
                titles=titles,
                qualifications=_sorted_records(
                    [dict(row) for row in grouped.get("qualification", [])],
                    ["获取时间"],
                ),
                honors=_sorted_records(
                    [dict(row) for row in grouped.get("honor_reward", [])],
                    ["发生时间"],
                ),
                social_relations=_sorted_records(
                    [dict(row) for row in grouped.get("social_relation", [])],
                    ["姓名"],
                ),
                contracts=_sorted_records(
                    [dict(row) for row in grouped.get("employee_contract", [])],
                    ["开始日期", "结束日期"],
                ),
                performance_records=_sorted_records(
                    [dict(row) for row in grouped.get("performance", [])],
                    ["考核年份"],
                ),
                change_records=change_records,
                projects=projects,
            )
        )

    return profiles


def dump_profiles_json(profiles: list[EmployeeProfile]) -> str:
    """Serialize canonical profiles for debugging and diffing."""
    return json.dumps(
        [profile.to_snapshot_payload() for profile in profiles],
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
    )
