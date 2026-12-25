# Lindenhof search desk in R Shiny.
# Run from the repo root: shiny::runApp("r")

library(shiny)

tsv_path <- ".demo-output/batch.tsv"

ui <- page_sidebar(
  title = "Lindenhof batch hits (R)",
  sidebar = sidebar(
    selectInput("status", "Outcome", choices = c("all", "hit", "miss")),
    helpText("Reads .demo-output/batch.tsv from --export-tsv.")
  ),
  tableOutput("batch")
)

server <- function(input, output, session) {
  output$batch <- renderTable({
    if (!file.exists(tsv_path)) {
      return(data.frame(note = "run --batch --export-tsv first"))
    }
    rows <- read.delim(tsv_path, stringsAsFactors = FALSE)
    if (!identical(input$status, "all") && "status" %in% names(rows)) {
      rows <- rows[rows$status == input$status, , drop = FALSE]
    }
    rows
  })
}

shinyApp(ui, server)
