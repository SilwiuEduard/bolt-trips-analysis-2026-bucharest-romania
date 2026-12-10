-- Bronze layer: external table in BigQuery over the Parquet files in Azure Blob Storage (container `bronze`).
-- The data itself stays in Azure; this statement only (re)creates the table definition.
-- Run it in the BigQuery console when the table is missing (e.g. after a table expiration).
-- The dataset `bronze_bolt_trips_silviu` must have "Default table expiration" = Never.

-- Orders (one file per ISO week: orders_2026_Wxx.parquet)
CREATE OR REPLACE EXTERNAL TABLE `woven-howl-489214-k5.bronze_bolt_trips_silviu.bronze_orders_silviu_raw`
(
  order_reference STRING,
  driver_name STRING,
  payment_method STRING,
  driver_uuid STRING,
  driver_phone STRING,
  partner_uuid STRING,
  payment_confirmed_timestamp FLOAT64,
  order_created_timestamp FLOAT64,
  order_status STRING,
  driver_cancelled_reason STRING,
  vehicle_model STRING,
  vehicle_license_plate STRING,
  price_review_reason STRING,
  pickup_address STRING,
  destination_address STRING,
  ride_distance FLOAT64,
  road_distance_at_matching FLOAT64,
  order_accepted_timestamp FLOAT64,
  order_cancelled_timestamp FLOAT64,
  order_no_show_timestamp FLOAT64,
  order_pickup_timestamp FLOAT64,
  order_drop_off_timestamp FLOAT64,
  order_finished_timestamp FLOAT64,
  order_stops STRING,
  is_scheduled BOOL,
  is_optional BOOL,
  predicted_ride_distance FLOAT64,
  order_price_commission FLOAT64,
  order_price_booking_fee FLOAT64,
  order_price_cancellation_fee FLOAT64,
  order_price_cash_discount FLOAT64,
  order_price_in_app_discount FLOAT64,
  order_price_tip FLOAT64,
  order_price_toll_fee FLOAT64,
  order_price_ride_price FLOAT64,
  order_price_net_earnings FLOAT64,
  category_info_name STRING,
  category_info_seats INT64,
  category_info_vehicle_type STRING,
  ingestion_timestamp STRING
)
WITH CONNECTION `azure-eastus2.azure_bolttrips_conn`
OPTIONS (
  format = 'PARQUET',
  uris = ['azure://bolttrips.blob.core.windows.net/bronze/orders_*.parquet']
);
