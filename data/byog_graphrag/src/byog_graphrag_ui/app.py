from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

from .config import LabSettings, resolve_lab_settings
from .context_view import build_context_sections
from .history import LatestQueryStore
from .query_service import QueryMode, QueryResult, build_graph_backend
from .state import ActiveQueryState, LabSessionState
from .streaming import QueryStreamEvent, start_query_worker

EXAMPLE_QUESTIONS = {
    "自定义问题": "",
    "Local: 员工教育背景": "老王1366当前所在部门、岗位和教育背景是什么？",
    "Local: 员工项目经历": "老王1366的教育和项目轨迹是什么？",
    "Global: 人才群体": "哪些人才群体与福建火炬电子科技股份有限公司关联最紧密？",
}


@dataclass(slots=True)
class PageModel:
    mode: str = QueryMode.LOCAL.value
    latest_result: QueryResult | None = None
    is_running: bool = False


def build_page_model() -> PageModel:
    return PageModel()


def _get_lab_state() -> LabSessionState:
    if "lab_state" not in st.session_state:
        st.session_state["lab_state"] = LabSessionState()
    if "query_text" not in st.session_state:
        st.session_state["query_text"] = ""
    if "draft_answer" not in st.session_state:
        st.session_state["draft_answer"] = ""
    if "selected_example" not in st.session_state:
        st.session_state["selected_example"] = "自定义问题"
    return st.session_state["lab_state"]


def _missing_data_paths(settings: LabSettings) -> list[str]:
    checks = [
        settings.settings_path,
        settings.entities_path,
        settings.relationships_path,
        settings.text_units_path,
        settings.lancedb_dir,
    ]
    return [str(path) for path in checks if not path.exists()]


@st.cache_resource(show_spinner=False)
def _get_backend(dataset_root: str):
    settings = resolve_lab_settings()
    if str(settings.dataset_root) != dataset_root:
        raise RuntimeError("Dataset root mismatch while building GraphRAG backend.")
    return asyncio.run(build_graph_backend(settings))


def _consume_query_events(lab_state: LabSessionState) -> None:
    active = lab_state.active_query
    if active is None:
        return

    while not active.result_queue.empty():
        event: QueryStreamEvent = active.result_queue.get_nowait()
        if event.kind == "chunk":
            st.session_state["draft_answer"] += str(event.value)
            continue
        if event.kind == "result":
            result = event.value
            if isinstance(result, QueryResult):
                if result.answer != st.session_state["draft_answer"]:
                    result.answer = st.session_state["draft_answer"]  # type: ignore[misc]
                lab_state.latest_store.set(result)
            lab_state.active_query = None
            continue
        if event.kind == "error":
            message = f"{type(event.value).__name__}: {event.value}"
            result = QueryResult(
                question=active.question,
                mode=QueryMode(active.mode),
                answer=st.session_state["draft_answer"],
                status="error",
                context_data={},
                context_counts={},
            )
            lab_state.latest_store.set(result)
            st.session_state["last_error"] = message
            lab_state.active_query = None


def _render_entities(rows: list[dict[str, Any]]) -> None:
    if not rows:
        st.info("No entity records.")
        return
    for row in rows:
        title = str(row.get("title") or row.get("id") or "Untitled entity")
        description = str(row.get("description") or "")
        with st.container(border=True):
            st.markdown(f"**{title}**")
            if description:
                st.caption(description)
            meta = {
                key: value
                for key, value in row.items()
                if key not in {"title", "description"}
            }
            if meta:
                st.json(meta, expanded=False)


def _render_relationships(rows: list[dict[str, Any]]) -> None:
    if not rows:
        st.info("No relationship records.")
        return
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _render_sources(rows: list[dict[str, Any]]) -> None:
    if not rows:
        st.info("No source records.")
        return
    for row in rows:
        source_id = str(row.get("id") or "source")
        text = str(row.get("text") or "")
        with st.container(border=True):
            st.markdown(f"**{source_id}**")
            st.code(text or "(empty source text)", language="text")


def _render_generic_rows(rows: list[dict[str, Any]]) -> None:
    if not rows:
        st.info("No records.")
        return
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _render_context(result: QueryResult | None) -> None:
    if result is None:
        st.info("No latest result yet.")
        return

    sections = build_context_sections(result.context_data)
    tabs = st.tabs([section.title for section in sections])
    for tab, section in zip(tabs, sections):
        with tab:
            if section.key == "entities":
                _render_entities(section.rows)
            elif section.key == "relationships":
                _render_relationships(section.rows)
            elif section.key == "sources":
                _render_sources(section.rows)
            else:
                _render_generic_rows(section.rows)


def _start_query(lab_state: LabSessionState, backend, question: str, mode: QueryMode) -> None:
    st.session_state["draft_answer"] = ""
    st.session_state.pop("last_error", None)
    active = ActiveQueryState(question=question, mode=mode.value)
    active.worker = start_query_worker(
        backend=backend,
        mode=mode,
        question=question,
        cancel_event=active.cancel_event,
        result_queue=active.result_queue,
    )
    lab_state.active_query = active


def run_app() -> None:
    st.set_page_config(page_title="BYOG GraphRAG Query Lab", layout="wide")
    settings = resolve_lab_settings()
    lab_state = _get_lab_state()
    _consume_query_events(lab_state)

    if lab_state.active_query is not None:
        st_autorefresh(interval=800, key="query-refresh")

    st.title("BYOG GraphRAG Query Lab")
    st.caption(f"Dataset root: `{settings.dataset_root}`")

    missing = _missing_data_paths(settings)
    if missing:
        st.error("GraphRAG dataset is not ready.")
        st.json({"missing_paths": missing}, expanded=True)
        return

    backend = _get_backend(str(settings.dataset_root))

    left_col, right_col = st.columns([1.1, 0.9], gap="large")

    with left_col:
        st.subheader("Query")
        selected_example = st.selectbox(
            "Example questions",
            options=list(EXAMPLE_QUESTIONS.keys()),
            key="selected_example",
        )
        if selected_example != "自定义问题" and EXAMPLE_QUESTIONS[selected_example]:
            st.session_state["query_text"] = EXAMPLE_QUESTIONS[selected_example]

        mode_value = st.segmented_control(
            "Mode",
            options=[QueryMode.LOCAL.value, QueryMode.GLOBAL.value],
            default=QueryMode.LOCAL.value,
            key="mode_value",
        )
        question = st.text_area(
            "Question",
            key="query_text",
            height=140,
            placeholder="输入一个 local 或 global 测试问题",
        )

        button_cols = st.columns(3)
        run_clicked = button_cols[0].button(
            "Run",
            type="primary",
            use_container_width=True,
            disabled=lab_state.active_query is not None or not question.strip(),
        )
        stop_clicked = button_cols[1].button(
            "Stop",
            use_container_width=True,
            disabled=lab_state.active_query is None,
        )
        clear_clicked = button_cols[2].button(
            "Clear",
            use_container_width=True,
        )

        if run_clicked:
            _start_query(lab_state, backend, question.strip(), QueryMode(mode_value))
            st.rerun()

        if stop_clicked and lab_state.active_query is not None:
            lab_state.active_query.cancel_event.set()

        if clear_clicked:
            lab_state.latest_store = LatestQueryStore()
            lab_state.active_query = None
            st.session_state["draft_answer"] = ""
            st.session_state.pop("last_error", None)
            st.session_state["query_text"] = ""
            st.session_state["selected_example"] = "自定义问题"
            st.rerun()

        if lab_state.active_query is not None:
            st.info(
                f"Running `{lab_state.active_query.mode}` query for: {lab_state.active_query.question}"
            )
        else:
            st.success("Idle")

        if "last_error" in st.session_state:
            st.error(st.session_state["last_error"])

        st.subheader("Streaming Answer")
        live_answer = st.session_state.get("draft_answer", "")
        st.markdown(
            live_answer if live_answer.strip() else "_Waiting for streamed output..._"
        )

    with right_col:
        st.subheader("Latest Result")
        latest = lab_state.latest_store.get()
        if latest is None:
            st.info("No latest result yet.")
        else:
            metrics = st.columns(4)
            metrics[0].metric("Mode", latest.mode.value)
            metrics[1].metric("Status", latest.status)
            metrics[2].metric("Entities", latest.context_counts.get("entities", 0))
            metrics[3].metric("Sources", latest.context_counts.get("sources", 0))
            st.markdown(f"**Question**: {latest.question}")
            st.markdown(f"**Answer**: {latest.answer or '(empty)'}")

        st.subheader("Raw Context")
        _render_context(latest)
