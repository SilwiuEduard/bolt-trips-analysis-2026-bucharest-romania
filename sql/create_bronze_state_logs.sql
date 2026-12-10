-- Bronze layer: external table in BigQuery over the Parquet files in Azure Blob Storage (container `bronze`).
-- The data itself stays in Azure; this statement only (re)creates the table definition.
-- Run it in the BigQuery console when the table is missing (e.g. after a table expiration).
-- The dataset `bronze_bolt_trips_silviu` must have "Default table expiration" = Never.

-- State logs (one file per ISO week: state_logs_2026_Wxx.parquet)
CREATE OR REPLACE EXTERNAL TABLE `woven-howl-489214-k5.bronze_bolt_trips_silviu.bronze_state_logs_silviu_raw`
(
  created INT64,
  state STRING,
  driver_uuid STRING,
  vehicle_uuid STRING,
  lat FLOAT64,
  lng FLOAT64,
  active_order FLOAT64,
  active_categories_main_id INT64,
  active_categories_main_name STRING,
  active_categories_main_group STRING,
  active_categories_main_selected BOOL,
  active_categories_main_opt_out_disabled BOOL,
  active_categories_list STRING,
  active_order_order_id FLOAT64,
  active_order_order_reference STRING,
  active_order_pickup_address STRING,
  active_order_destination_address STRING,
  ingestion_timestamp STRING
)
WITH CONNECTION `azure-eastus2.azure_bolttrips_conn`
OPTIONS (
  format = 'PARQUET',
  uris = ['azure://bolttrips.blob.core.windows.net/bronze/state_logs_*.parquet']
);
