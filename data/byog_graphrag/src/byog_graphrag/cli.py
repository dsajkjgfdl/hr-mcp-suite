from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import pandas as pd

from byog_graphrag.config import ProjectPaths, load_project_settings
from byog_graphrag.entity_mapper import build_entity_lookup, build_entity_rows
from byog_graphrag.exporter import (
    finalize_export_tables,
    mirror_parquet_tables_to_csv,
    write_export_tables,
)
from byog_graphrag.neo4j_reader import read_graph_evidence
from byog_graphrag.relationship_mapper import build_relationship_rows
from byog_graphrag.strict_update import run_strict_update
from byog_graphrag.text_unit_mapper import build_text_units
from byog_graphrag.validators import (
    validate_export_tables,
    validate_phase_two_tables,
    write_validation_report,
)
from byog_graphrag.kg_pipeline.mysql_source import (
    MySQLConfig,
    MySQLEmployeeSource,
    connect_mysql,
)
from byog_graphrag.kg_pipeline.neo4j_sync import (
    Neo4jConfig,
    connect_neo4j,
    execute_cypher_statements,
    save_cypher_statements,
)
from byog_graphrag.kg_pipeline.strict_business_sync import (
    build_strict_business_sync_statements,
)
from byog_graphrag.kg_pipeline.workflow import (
    load_snapshot,
    prepare_profile_artifacts_from_mysql,
)

DEFAULT_MYSQL_PASSWORD_ENV_NAMES = ("HR_MYSQL_PASSWORD",)
DEFAULT_NEO4J_PASSWORD_ENV_NAMES = ("BYOG_NEO4J_PASSWORD",)
NEO4J_PROGRESS_INTERVAL = 1000


def _cli_log(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)


def _neo4j_progress_callback(completed: int, total: int) -> None:
    if (
        completed == 1
        or completed == total
        or completed % NEO4J_PROGRESS_INTERVAL == 0
    ):
        _cli_log(f"neo4j_cypher_progress={completed}/{total}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="byog-graphrag")
    subparsers = parser.add_subparsers(dest="command", required=True)

    export = subparsers.add_parser("export")
    export.add_argument("--root", type=Path, required=True)

    verify = subparsers.add_parser("verify")
    verify.add_argument("--root", type=Path, required=True)

    mirror_csv = subparsers.add_parser("mirror-csv")
    mirror_csv.add_argument("--root", type=Path, required=True)
    mirror_csv.add_argument("--tables", nargs="+", required=True)

    strict_update = subparsers.add_parser("strict-update")
    strict_update.add_argument("--root", type=Path, required=True)
    strict_update.add_argument("--delta-path", type=Path, required=True)

    prepare = subparsers.add_parser("prepare-profiles")
    prepare.add_argument("--root", type=Path, required=True)
    _add_mysql_args(prepare)
    _add_profile_artifact_args(prepare)
    prepare.add_argument("--run-id")
    prepare.add_argument("--employee-id", action="append", default=[])

    strict_business = subparsers.add_parser("sync-business-neo4j-strict")
    strict_business.add_argument("--root", type=Path, required=True)
    _add_mysql_args(strict_business)
    _add_neo4j_args(strict_business)
    _add_profile_artifact_args(strict_business)
    strict_business.add_argument("--run-id", default=_default_run_id())
    strict_business.add_argument("--employee-id", action="append", default=[])
    strict_business.add_argument("--dry-run", action="store_true")
    strict_business.add_argument("--statements-out", type=Path)

    strict_all = subparsers.add_parser("strict-sync-all")
    strict_all.add_argument("--root", type=Path, required=True)
    _add_mysql_args(strict_all)
    _add_neo4j_args(strict_all)
    strict_all.add_argument("--run-id", default=_default_run_id())
    strict_all.add_argument("--delta-path", type=Path)
    strict_all.add_argument("--employee-id", action="append", default=[])
    strict_all.add_argument("--dry-run", action="store_true")
    strict_all.add_argument("--statements-out", type=Path)

    return parser


def _run_export(root: Path) -> int:
    settings = load_project_settings(root)
    if settings.neo4j is None:
        raise RuntimeError("Neo4j settings are required for export")

    graph = read_graph_evidence(settings.neo4j, settings.flags)
    text_units = build_text_units(graph)
    entities = build_entity_rows(graph, text_units)
    entity_lookup = build_entity_lookup(entities)
    relationships = build_relationship_rows(graph, entity_lookup, text_units)
    entities_df, relationships_df, text_units_df = finalize_export_tables(
        entities,
        relationships,
        text_units,
    )
    write_export_tables(settings.paths.root, entities_df, relationships_df, text_units_df)
    return 0


def _run_verify(root: Path) -> int:
    paths = ProjectPaths.from_root(root)
    entities_df = pd.read_parquet(paths.entities_path)
    relationships_df = pd.read_parquet(paths.relationships_path)
    if paths.text_units_path.exists():
        text_units_df = pd.read_parquet(paths.text_units_path)
        report = validate_phase_two_tables(entities_df, relationships_df, text_units_df)
    else:
        report = validate_export_tables(entities_df, relationships_df)
    write_validation_report(paths.root, report)
    return 0 if report.ok else 1


def _run_mirror_csv(root: Path, tables: list[str]) -> int:
    mirror_parquet_tables_to_csv(root.resolve(), tables)
    return 0


def _run_strict_update(root: Path, delta_path: Path) -> int:
    run_strict_update(root.resolve(), delta_path.resolve())
    return 0


def _run_prepare_profiles(args: argparse.Namespace) -> int:
    _load_env_file(args.root / ".env")
    paths = _hr_artifact_paths(args.root)
    result = _prepare_profiles(
        args,
        output_dir=args.output_dir or paths.input_dir,
        metadata_path=args.metadata_path or paths.metadata_path,
        snapshot_path=args.snapshot_path or paths.snapshot_path,
        incremental_output_dir=args.delta_output_dir or paths.delta_input_dir,
        incremental_metadata_path=(
            args.delta_metadata_path or paths.delta_metadata_path
        ),
        delta_path=args.delta_path,
        run_id=args.run_id,
    )
    print(f"profiles={len(result.profiles)}")
    print(f"changed={len(result.delta.changed_employee_ids)}")
    print(f"deleted={len(result.delta.deleted_employee_ids)}")
    return 0


def _run_sync_business_strict(args: argparse.Namespace) -> int:
    _load_env_file(args.root / ".env")
    paths = _hr_artifact_paths(args.root)
    delta_path = _resolve_delta_path(args.root, args.delta_path)

    _cli_log("stage=prepare_profiles start")
    result = _prepare_profiles(
        args,
        output_dir=paths.input_dir,
        metadata_path=paths.metadata_path,
        snapshot_path=paths.snapshot_path,
        incremental_output_dir=paths.delta_input_dir,
        incremental_metadata_path=paths.delta_metadata_path,
        delta_path=delta_path,
        run_id=args.run_id,
    )
    _cli_log(
        "stage=prepare_profiles done "
        f"profiles={len(result.profiles)} "
        f"changed={len(result.delta.changed_employee_ids)} "
        f"deleted={len(result.delta.deleted_employee_ids)}"
    )

    _cli_log("stage=build_strict_business_cypher start")
    statements = build_strict_business_sync_statements(
        changed_profiles=result.changed_profiles,
        delta=result.delta,
        run_id=args.run_id,
    )
    _cli_log(
        f"stage=build_strict_business_cypher done statements={len(statements)}"
    )

    if args.statements_out:
        _cli_log(f"stage=save_cypher_statements start path={args.statements_out}")
        save_cypher_statements(statements, args.statements_out)
        _cli_log(f"stage=save_cypher_statements done path={args.statements_out}")

    if args.dry_run:
        _cli_log("stage=execute_neo4j_cypher skipped dry_run=true")
        print(f"strict_business_statements={len(statements)}")
        print(f"delta_path={delta_path}")
        return 0

    neo4j_config = _neo4j_config_from_args(args)
    _cli_log(
        "stage=connect_neo4j start "
        f"uri={neo4j_config.uri} database={neo4j_config.database or ''}"
    )
    driver = connect_neo4j(neo4j_config)
    _cli_log("stage=connect_neo4j done")
    try:
        _cli_log(
            "stage=execute_neo4j_cypher start "
            f"statements={len(statements)} "
            f"progress_interval={NEO4J_PROGRESS_INTERVAL}"
        )
        execute_cypher_statements(
            driver,
            statements,
            database=neo4j_config.database,
            progress_callback=_neo4j_progress_callback,
        )
        _cli_log(f"stage=execute_neo4j_cypher done statements={len(statements)}")
    finally:
        close = getattr(driver, "close", None)
        if callable(close):
            close()

    print(f"strict_business_statements={len(statements)}")
    print(f"delta_path={delta_path}")
    return 0


def _run_strict_sync_all(args: argparse.Namespace) -> int:
    _cli_log("stage=strict_sync_all start")
    exit_code = _run_sync_business_strict(args)
    if exit_code != 0:
        _cli_log(f"stage=strict_sync_all failed exit_code={exit_code}")
        return exit_code
    if args.dry_run:
        _cli_log("stage=strict_sync_all done dry_run=true")
        return exit_code

    delta_path = _resolve_delta_path(args.root, args.delta_path)
    _cli_log(f"stage=strict_update start delta_path={delta_path}")
    strict_update_exit_code = _run_strict_update(args.root, delta_path)
    if strict_update_exit_code != 0:
        _cli_log(f"stage=strict_update failed exit_code={strict_update_exit_code}")
        _cli_log(f"stage=strict_sync_all failed exit_code={strict_update_exit_code}")
        return strict_update_exit_code
    _cli_log("stage=strict_update done")
    _cli_log("stage=strict_sync_all done")
    return strict_update_exit_code


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "export":
        return _run_export(args.root)
    if args.command == "verify":
        return _run_verify(args.root)
    if args.command == "mirror-csv":
        return _run_mirror_csv(args.root, args.tables)
    if args.command == "strict-update":
        return _run_strict_update(args.root, args.delta_path)
    if args.command == "prepare-profiles":
        return _run_prepare_profiles(args)
    if args.command == "sync-business-neo4j-strict":
        return _run_sync_business_strict(args)
    if args.command == "strict-sync-all":
        return _run_strict_sync_all(args)

    parser.error(f"Unknown command: {args.command}")
    return 2


def _add_mysql_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mysql-host")
    parser.add_argument("--mysql-port", type=int)
    parser.add_argument("--mysql-user")
    parser.add_argument("--mysql-password")
    parser.add_argument("--mysql-password-env")
    parser.add_argument("--mysql-database")


def _add_neo4j_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--neo4j-uri")
    parser.add_argument("--neo4j-user")
    parser.add_argument("--neo4j-password")
    parser.add_argument("--neo4j-password-env")
    parser.add_argument("--neo4j-database")


def _add_profile_artifact_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--metadata-path", type=Path)
    parser.add_argument("--snapshot-path", type=Path)
    parser.add_argument("--delta-output-dir", type=Path)
    parser.add_argument("--delta-metadata-path", type=Path)
    parser.add_argument("--delta-path", type=Path)


class _HrArtifactPaths:
    def __init__(self, root: Path) -> None:
        hr_root = root.resolve() / "hr_agent"
        cache_dir = hr_root / "cache"
        input_dir = hr_root / "input"
        self.hr_root = hr_root
        self.input_dir = input_dir
        self.metadata_path = input_dir / "metadata.jsonl"
        self.snapshot_path = cache_dir / "profile_snapshot.json"
        self.delta_path = cache_dir / "profile_delta.json"
        self.delta_input_dir = cache_dir / "incremental_input"
        self.delta_metadata_path = cache_dir / "incremental_metadata.jsonl"


def _hr_artifact_paths(root: Path) -> _HrArtifactPaths:
    return _HrArtifactPaths(root)


def _resolve_delta_path(root: Path, delta_path: Path | None) -> Path:
    if delta_path is not None:
        return delta_path
    return _hr_artifact_paths(root).delta_path


def _prepare_profiles(
    args: argparse.Namespace,
    *,
    output_dir: Path,
    metadata_path: Path,
    snapshot_path: Path,
    incremental_output_dir: Path,
    incremental_metadata_path: Path,
    delta_path: Path | None,
    run_id: str | None,
):
    mysql_config = _mysql_config_from_args(args)
    previous_snapshot = load_snapshot(snapshot_path)
    connection = connect_mysql(mysql_config)
    try:
        source = MySQLEmployeeSource(connection)
        return prepare_profile_artifacts_from_mysql(
            source=source,
            output_dir=output_dir,
            metadata_path=metadata_path,
            snapshot_path=snapshot_path,
            previous_snapshot=previous_snapshot,
            incremental_output_dir=incremental_output_dir,
            incremental_metadata_path=incremental_metadata_path,
            delta_path=delta_path,
            run_id=run_id,
            employee_ids=args.employee_id or None,
        )
    finally:
        close = getattr(connection, "close", None)
        if callable(close):
            close()


def _mysql_config_from_args(args: argparse.Namespace) -> MySQLConfig:
    return MySQLConfig(
        host=args.mysql_host or os.getenv("HR_MYSQL_HOST") or "127.0.0.1",
        port=args.mysql_port or _env_int("HR_MYSQL_PORT", 3306),
        user=args.mysql_user or os.getenv("HR_MYSQL_USER") or "root",
        password=_resolve_secret(
            args.mysql_password,
            args.mysql_password_env,
            "MySQL",
            DEFAULT_MYSQL_PASSWORD_ENV_NAMES,
        ),
        database=args.mysql_database or os.getenv("HR_MYSQL_DATABASE") or "test",
    )


def _neo4j_config_from_args(args: argparse.Namespace) -> Neo4jConfig:
    uri = args.neo4j_uri or os.getenv("BYOG_NEO4J_URI")
    user = args.neo4j_user or os.getenv("BYOG_NEO4J_USERNAME")
    if not uri or not user:
        raise ValueError("Neo4j URI and user are required unless running in --dry-run mode.")
    return Neo4jConfig(
        uri=uri,
        username=user,
        password=_resolve_secret(
            args.neo4j_password,
            args.neo4j_password_env,
            "Neo4j",
            DEFAULT_NEO4J_PASSWORD_ENV_NAMES,
        ),
        database=args.neo4j_database or os.getenv("BYOG_NEO4J_DATABASE"),
    )


def _resolve_secret(
    direct: str | None,
    env_name: str | None,
    label: str,
    default_env_names: tuple[str, ...],
) -> str:
    if direct:
        return direct
    env_candidates: list[str] = []
    if env_name:
        env_candidates.append(env_name)
    env_candidates.extend(name for name in default_env_names if name not in env_candidates)
    for candidate in env_candidates:
        value = os.getenv(candidate)
        if value:
            return value
    env_hint = ", ".join(env_candidates)
    raise ValueError(
        f"{label} password is required. Use the direct flag or one of: {env_hint}."
    )


def _load_env_file(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[key] = value


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {value!r}.") from exc


def _default_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


if __name__ == "__main__":
    raise SystemExit(main())
