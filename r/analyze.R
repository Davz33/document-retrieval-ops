# Retrieval batch summary.
# Usage: Rscript r/analyze.R .demo-output/batch.tsv

args <- commandArgs(trailingOnly = TRUE)
path <- if (length(args) >= 1) args[[1]] else ".demo-output/batch.tsv"
if (!file.exists(path)) {
  stop(paste("missing", path, "- run python -m document_retrieval_ops --batch --export-tsv first"))
}

rows <- read.delim(path, stringsAsFactors = FALSE)
cat("queries:", nrow(rows), "\n")
if ("status" %in% names(rows)) {
  print(table(rows$status))
}
if ("confidence" %in% names(rows)) {
  conf <- as.numeric(rows$confidence)
  cat("mean confidence:", round(mean(conf, na.rm = TRUE), 3), "\n")
}
