from __future__ import annotations

from dataclasses import dataclass


HEADQUARTERS_ORG_NAME = "福建火炬电子科技股份有限公司（本部）"


@dataclass(frozen=True)
class TermAlias:
    label: str
    search_terms: tuple[str, ...]
    score_terms: tuple[str, ...]
    employee_filter_dimensions: tuple[str, ...] = ()
    canonical_values: tuple[str, ...] = ()


TERM_ALIASES: dict[str, TermAlias] = {
    "股份": TermAlias(
        label="Organization",
        search_terms=(HEADQUARTERS_ORG_NAME, "福建火炬电子科技股份有限公司"),
        score_terms=(HEADQUARTERS_ORG_NAME, "福建火炬电子科技股份有限公司"),
        employee_filter_dimensions=("subsidiaries",),
        canonical_values=(HEADQUARTERS_ORG_NAME,),
    ),
    "股份公司": TermAlias(
        label="Organization",
        search_terms=(HEADQUARTERS_ORG_NAME, "福建火炬电子科技股份有限公司"),
        score_terms=(HEADQUARTERS_ORG_NAME, "福建火炬电子科技股份有限公司"),
        employee_filter_dimensions=("subsidiaries",),
        canonical_values=(HEADQUARTERS_ORG_NAME,),
    ),
    "高工": TermAlias(
        label="Title",
        search_terms=("高级工程师", "高级"),
        score_terms=("高级工程师",),
        employee_filter_dimensions=("titles",),
        canonical_values=("高级工程师",),
    ),
}


def employee_filter_alias_values(dimension: str, source: str) -> tuple[str, ...]:
    alias = term_alias(source)
    if alias is None or dimension not in alias.employee_filter_dimensions:
        return ()
    return alias.canonical_values


def term_alias(source: str) -> TermAlias | None:
    return TERM_ALIASES.get(source.strip())
