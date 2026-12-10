-- Weekly snapshot of the full Silver orders view, kept for comparisons (e.g. before / after a pipeline change).
-- __WEEK__ is replaced by the workflow with the extracted ISO week (e.g. 2026_W50), the same label as the Bronze files.
-- Written to silver/history/ so it never mixes with the latest export (silver/silver_orders_*.csv) read by Power BI.
EXPORT DATA WITH CONNECTION `woven-howl-489214-k5.azure-eastus2.azure_bolttrips_conn`
OPTIONS(
  uri='azure://bolttrips.blob.core.windows.net/silver/history/silver_orders___WEEK___*.csv',
  format='CSV',
  overwrite=true,
  header=true
) AS
SELECT * FROM `woven-howl-489214-k5.silver_bolt_trips_silviu.silver_orders`;
