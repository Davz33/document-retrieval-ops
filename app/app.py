from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd
from shiny import reactive, render
from shiny.express import input, ui

from document_retrieval_ops.dashboard_theme import DASHBOARD_CSS, WORKBENCH_CSS
from document_retrieval_ops.loop import load_catalog
from document_retrieval_ops.workbench import (
    batch_metrics,
    catalog_size,
    page_count,
    query_suggestions,
    record_types,
    rows_to_csv,
    search_facets,
    search_rows,
    search_total,
)
from document_retrieval_ops.workbench_charts import workbench_signal_band, workbench_summary
from document_retrieval_ops.workbench_panels import (
    excerpt_panel,
    facet_panel,
    pager_html,
    pinned_panel,
    suggestion_panel,
)

ui.page_opts(title="Lindenhof records search", fillable=False)
ui.tags.style(DASHBOARD_CSS)
ui.tags.style(WORKBENCH_CSS)

SIZE = catalog_size()
METRICS = batch_metrics()
CATALOG = load_catalog()
TYPES = ["all", *record_types()]

pinned_state = reactive.value([])


def _pinned_citations() -> set[str]:
    return {str(pin["citation"]) for pin in pinned_state()}


with ui.layout_sidebar():
    with ui.sidebar(title="Desk controls", open={"desktop": "open", "mobile": "closed"}):
        with ui.div(class_="desk-group"):
            ui.tags.p(ui.tags.span("01"), "Find", class_="desk-group-title")
            ui.input_text("query", "Query", value="signed contracts kept")
            ui.input_select("record_type", "Record type", TYPES)
            ui.input_slider("min_confidence", "Min confidence", min=0, max=1, value=0, step=0.05)
        with ui.div(class_="desk-group"):
            ui.tags.p(ui.tags.span("02"), "Read", class_="desk-group-title")
            ui.input_slider("top_k", "Hits per page", min=1, max=15, value=8)
            ui.input_slider("context", "Excerpt words each side", min=4, max=24, value=10, step=1)
            ui.input_select("suggestion", "Suggestions", choices=[""])
            ui.input_action_button("apply_suggestion", "Apply suggestion", width="100%")
            ui.input_numeric("page", "Page", value=1, min=1, step=1)
            with ui.layout_columns(col_widths=[1, 1]):
                ui.input_action_button("prev_page", "Prev", width="100%")
                ui.input_action_button("next_page", "Next", width="100%")
        with ui.div(class_="desk-group"):
            ui.tags.p(ui.tags.span("03"), "Hold & export", class_="desk-group-title")
            ui.input_select("pin_pick", "Pin a hit", choices=[""])
            ui.input_action_button("pin_hit", "Pin selected hit", width="100%")
            ui.input_select("unpin_pick", "Pinned citation", choices=[""])
            ui.input_action_button("unpin_hit", "Remove from pins", width="100%")
            ui.input_action_button("clear_pins", "Clear all pins", width="100%")
            ui.input_checkbox("pinned_only", "Show pinned hits only", value=False)
        ui.markdown(
            "Okapi BM25 over the local corpus. MultiReQA found BM25 a strong "
            "retrieval baseline; this desk keeps that lexical path."
        )

        @render.download_button(filename="search-hits.csv", label="Download hits")
        def download_hits():
            yield rows_to_csv(hits(), pinned=_pinned_citations())

    ui.HTML(
        '<header class="masthead">'
        '<div class="masthead-top">'
        '<span class="masthead-brand"><span class="seal">LR</span>Lindenhof Records Office · Basel</span>'
        '<span class="masthead-date">Search desk · lexical BM25 · public corpus</span>'
        "</div>"
        '<div class="masthead-grid">'
        "<div>"
        "<h1>Lindenhof records <em>search</em></h1>"
        '<p class="lede">Type a query to pull cited passages from the stacks. '
        "Check the excerpt, pin what holds up, then download the rows.</p>"
        "</div>"
        '<dl class="desk-ledger">'
        f'<div><dt>Documents</dt><dd>{SIZE["documents"]}</dd></div>'
        f'<div><dt>Passages</dt><dd>{SIZE["passages"]}</dd></div>'
        f'<div><dt>Batch hit rate</dt><dd>{METRICS["hit_rate"]}<small> on {METRICS["queries"]} queries</small></dd></div>'
        "</dl>"
        "</div>"
        "</header>"
    )

    @reactive.calc
    def active_query() -> str:
        return (input.query() or "").strip()

    @reactive.calc
    def floor_value() -> float:
        return float(input.min_confidence() or 0)

    @reactive.calc
    def context_words() -> int:
        return int(input.context() or 10)

    @reactive.calc
    def page_size() -> int:
        return max(int(input.top_k() or 8), 1)

    @reactive.calc
    def total_hits() -> int:
        query = active_query()
        if not query:
            return 0
        floor = floor_value()
        return search_total(
            query,
            record_type=input.record_type(),
            min_confidence=floor if floor > 0 else None,
        )

    @reactive.calc
    def total_pages() -> int:
        return page_count(total_hits(), page_size())

    @reactive.calc
    def current_page() -> int:
        want = int(input.page() or 1)
        pages = total_pages()
        if pages <= 0:
            return 1
        return min(max(want, 1), pages)

    @reactive.calc
    def current_rows() -> list[dict[str, str]]:
        query = active_query()
        if not query:
            return []
        floor = floor_value()
        return search_rows(
            query,
            top_k=page_size(),
            record_type=input.record_type(),
            min_confidence=floor if floor > 0 else None,
            context=context_words(),
            page=current_page(),
            page_size=page_size(),
        )

    @reactive.calc
    def hits() -> list[dict[str, str]]:
        rows = current_rows()
        if input.pinned_only():
            marked = _pinned_citations()
            rows = [row for row in rows if row.get("citation") in marked]
        return rows

    @reactive.effect
    @reactive.event(input.query, input.record_type, input.min_confidence, input.top_k)
    def _reset_page():
        ui.update_numeric("page", value=1)

    @reactive.effect
    @reactive.event(input.prev_page)
    def _prev_page():
        ui.update_numeric("page", value=max(current_page() - 1, 1))

    @reactive.effect
    @reactive.event(input.next_page)
    def _next_page():
        pages = total_pages()
        if pages > 0:
            ui.update_numeric("page", value=min(current_page() + 1, pages))

    @reactive.calc
    def suggestions() -> dict[str, object]:
        query = active_query()
        if not query:
            return {"terms": [], "rewrites": []}
        return query_suggestions(query)

    @reactive.effect
    def _suggestion_choices():
        rewrites = [str(item) for item in suggestions().get("rewrites", [])]
        choices = {"": "No rewrite"} | {text: text for text in rewrites}
        ui.update_select("suggestion", choices=choices, selected="")

    @reactive.effect
    @reactive.event(input.apply_suggestion)
    def _apply_suggestion():
        picked = (input.suggestion() or "").strip()
        if picked:
            ui.update_text("query", value=picked)

    @reactive.effect
    def _pin_choices():
        choices = {"": "Pick a citation"}
        for row in current_rows():
            citation = row.get("citation", "")
            if citation:
                choices[citation] = citation
        ui.update_select("pin_pick", choices=choices, selected="")

    @reactive.effect
    def _unpin_choices():
        choices = {"": "Pick a pinned citation"}
        for pin in pinned_state():
            choices[str(pin["citation"])] = str(pin["citation"])
        ui.update_select("unpin_pick", choices=choices, selected="")

    @reactive.effect
    @reactive.event(input.pin_hit)
    def _pin_hit():
        picked = (input.pin_pick() or "").strip()
        if not picked:
            return
        if any(str(pin["citation"]) == picked for pin in pinned_state()):
            return
        match = next((row for row in current_rows() if row.get("citation") == picked), None)
        if match is None:
            return
        added = {
            "citation": picked,
            "query": active_query(),
            "score": match.get("score", ""),
            "confidence": match.get("confidence", ""),
            "snippet": match.get("snippet", ""),
        }
        pinned_state.set([*pinned_state(), added])

    @reactive.effect
    @reactive.event(input.unpin_hit)
    def _unpin_hit():
        picked = (input.unpin_pick() or "").strip()
        if not picked:
            return
        pinned_state.set([pin for pin in pinned_state() if str(pin["citation"]) != picked])

    @reactive.effect
    @reactive.event(input.clear_pins)
    def _clear_pins():
        pinned_state.set([])

    @render.ui
    def live_summary():
        query = active_query()
        floor = floor_value()
        rows = hits() if query else []
        return ui.HTML(
            workbench_summary(
                rows,
                query=query,
                top_k=page_size(),
                record_type=input.record_type(),
                min_confidence=floor,
                catalog=CATALOG,
            )
        )


    @render.ui
    def facet_box():
        query = active_query()
        if not query:
            return ui.HTML("")
        floor = floor_value()
        facets = search_facets(
            query,
            record_type=input.record_type(),
            min_confidence=floor if floor > 0 else None,
        )
        return ui.HTML(
            facet_panel(facets, total_hits(), active_record_type=input.record_type())
        )

    with ui.div(class_="results-grid"):
        with ui.div(class_="results-main"):

            @render.ui
            def excerpt_box():
                query = active_query()
                rows = hits() if query else []
                label = (
                    f"page {current_page()} of {max(total_pages(), 1)} · "
                    f"{context_words()} words each side"
                )
                return ui.HTML(
                    excerpt_panel(rows, query, _pinned_citations(), label, catalog=CATALOG)
                )


            @render.ui
            def pager():
                query = active_query()
                if not query:
                    return ui.HTML("")
                return ui.HTML(
                    pager_html(current_page(), total_pages(), total_hits(), page_size())
                )


        with ui.div(class_="results-rail"):

            @render.ui
            def pinned_box():
                return ui.HTML(pinned_panel(pinned_state()))

            @render.ui
            def suggestion_box():
                query = active_query()
                if not query:
                    return ui.HTML("")
                return ui.HTML(suggestion_panel(suggestions(), query))


    @render.ui
    def signal_band():
        query = active_query()
        floor = floor_value()
        rows = hits() if query else []
        return ui.HTML(
            workbench_signal_band(
                rows,
                query=query,
                top_k=page_size(),
                record_type=input.record_type(),
                min_confidence=floor,
            )
        )


    with ui.div(class_="desk-table-block"):
        ui.tags.div(
            ui.tags.h2("Result grid"),
            ui.tags.span("sortable columns · all hits on this page"),
            class_="wb-card-head",
        )

        @render.data_frame
        def hit_table():
            query = active_query()
            if not query:
                return render.DataGrid(
                    pd.DataFrame({"note": ["Type a query to search the records desk."]})
                )
            rows = hits()
            if not rows:
                return render.DataGrid(
                    pd.DataFrame(
                        {
                            "note": [
                                "No hits for this query at the current type and confidence filters."
                            ]
                        }
                    )
                )
            marked = _pinned_citations()
            slim = [
                {
                    "citation": row.get("citation", ""),
                    "doc_id": row.get("doc_id", ""),
                    "score": row.get("score", ""),
                    "confidence": row.get("confidence", ""),
                    "snippet": row.get("snippet", ""),
                    "pinned": "yes" if row.get("citation") in marked else "no",
                }
                for row in rows
            ]
            return render.DataGrid(pd.DataFrame(slim), filters=True, height="420px")
