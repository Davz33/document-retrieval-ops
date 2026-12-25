from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd
from shiny import reactive, render
from shiny.express import input, ui

from document_retrieval_ops.dashboard_theme import DASHBOARD_CSS
from document_retrieval_ops.loop import load_catalog
from document_retrieval_ops.workbench import (
    batch_metrics,
    catalog_size,
    record_types,
    rows_to_csv,
    search_rows,
)
from document_retrieval_ops.workbench_charts import workbench_boards

ui.page_opts(title="Lindenhof records search", fillable=False)
ui.tags.style(DASHBOARD_CSS)
ui.tags.style(".shiny-page, .bslib-page-sidebar { background: var(--canvas); color: var(--text); }")

SIZE = catalog_size()
METRICS = batch_metrics()
CATALOG = load_catalog()
TYPES = ["all", *record_types()]

with ui.layout_sidebar():
    with ui.sidebar(title="Search"):
        ui.input_text("query", "Query", value="signed contracts kept")
        ui.input_select("record_type", "Record type", TYPES)
        ui.input_slider("top_k", "Hits", min=1, max=15, value=8)
        ui.input_slider("min_confidence", "Min confidence", min=0, max=1, value=0, step=0.05)
        ui.markdown(
            "Okapi BM25 over the local corpus. MultiReQA found BM25 a strong "
            "retrieval baseline; this desk keeps that lexical path."
        )

        @render.download_button(filename="search-hits.csv", label="Download hits")
        def download_hits():
            yield rows_to_csv(hits())

    ui.h2("Lindenhof Records Office — search desk")
    ui.p(
        f"Batch close: hit rate {METRICS['hit_rate']} on {METRICS['queries']} fixture queries. "
        "Misses stay on the HTML batch report with the miss reason."
    )
    ui.HTML(
        '<section class="workbench-kpis kpis">'
        f'<div class="kpi"><div class="label">Documents</div><div class="value">{SIZE["documents"]}</div></div>'
        f'<div class="kpi"><div class="label">Passages</div><div class="value">{SIZE["passages"]}</div></div>'
        f'<div class="kpi hits"><div class="label">Batch hit rate</div><div class="value">{METRICS["hit_rate"]}</div></div>'
        "</section>"
    )

    @reactive.calc
    def hits() -> list[dict[str, str]]:
        query = (input.query() or "").strip()
        if not query:
            return []
        floor = float(input.min_confidence() or 0)
        return search_rows(
            query,
            top_k=int(input.top_k()),
            record_type=input.record_type(),
            min_confidence=floor if floor > 0 else None,
        )

    @render.ui
    def live_boards():
        query = (input.query() or "").strip()
        floor = float(input.min_confidence() or 0)
        rows = hits() if query else []
        return ui.HTML(
            workbench_boards(
                rows,
                query=query,
                top_k=int(input.top_k()),
                record_type=input.record_type(),
                min_confidence=floor,
                catalog=CATALOG,
            )
        )

    @render.data_frame
    def hit_table():
        query = (input.query() or "").strip()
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
        slim = [
            {
                "citation": row.get("citation", ""),
                "doc_id": row.get("doc_id", ""),
                "score": row.get("score", ""),
                "confidence": row.get("confidence", ""),
                "snippet": row.get("snippet", ""),
            }
            for row in rows
        ]
        return render.DataGrid(pd.DataFrame(slim), filters=True, height="480px")
