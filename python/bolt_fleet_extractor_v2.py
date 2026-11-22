#!/usr/bin/env python3
"""
bolt_fleet_extractor_v2.py (Bolt Fleet Integration API v2)
==========================================================
Extractor dedicat pentru noul API Bolt Fleet v2 (OAuth 2.0).
- Suporta noul gateway: https://node.bolt.eu/fleet-integration-gateway-v2
- Autentificare OIDC automata cu gestionare token si refresh la 10 minute
- Suporta endpoint-urile v2:
    * /fleetIntegration/v2/getCompanies
    * /fleetIntegration/v2/getRideHistory (inlocuieste /getFleetOrders)
    * /fleetIntegration/v2/getDrivers
    * /fleetIntegration/v2/getVehicles
    * /fleetIntegration/v2/getOnlineDrivers
- Format strict ISO 8601 (YYYY-MM-DDTHH:mm:ssZ)
- Rate limiting automat (maxim 2 req/s conform specificatiei Bolt v2)
- Salvare date in format Bronze (JSON brut, Parquet unificat, CSV)
- Upload optional in Azure Blob Storage
"""

from __future__ import annotations

from dotenv import load_dotenv
load_dotenv()

import argparse
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import requests
from azure.storage.blob import BlobServiceClient

try:
    import pandas as pd
except ImportError:
    raise SystemExit("Lipseste pandas. Ruleaza: pip install pandas pyarrow python-dotenv requests azure-storage-blob")

TOKEN_URL = "https://oidc.bolt.eu/token"
BASE_URL_V2 = "https://node.bolt.eu/fleet-integration-gateway-v2/fleetIntegration/v2"
SCOPE = "fleet-integration:api"

MAX_LIMIT_DEFAULT = 1000
TOKEN_SAFETY_MARGIN_S = 60
RATE_LIMIT_DELAY_S = 0.55  # Bolt v2 are limita de 2 cereri / secunda

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("bolt_v2")


@dataclass
class BoltAuthV2:
    client_id: str
    client_secret: str
    _token: str | None = field(default=None, init=False, repr=False)
    _expires_at: float = field(default=0.0, init=False, repr=False)

    def _fetch_token(self) -> None:
        log.info("Obtinere token OIDC v2 de la %s", TOKEN_URL)
        resp = requests.post(
            TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
                "scope": SCOPE,
            },
            timeout=30,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Autentificare v2 esuata ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        self._token = data["access_token"]
        self._expires_at = time.time() + data.get("expires_in", 600) - TOKEN_SAFETY_MARGIN_S
        log.info("Token v2 obtinut cu succes (valabil %d secunde).", data.get("expires_in", 600))

    @property
    def token(self) -> str:
        if self._token is None or time.time() >= self._expires_at:
            self._fetch_token()
        return self._token  # type: ignore[return-value]


class BoltFleetClientV2:
    def __init__(self, auth: BoltAuthV2, max_retries: int = 5):
        self.auth = auth
        self.max_retries = max_retries
        self.session = requests.Session()

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        url = f"{BASE_URL_V2}{path}"
        for attempt in range(1, self.max_retries + 1):
            headers = {
                "Authorization": f"Bearer {self.auth.token}",
                "Content-Type": "application/json",
            }
            try:
                resp = self.session.request(
                    method,
                    url,
                    headers=headers,
                    data=json.dumps(body) if body is not None else None,
                    timeout=60,
                )
            except requests.RequestException as e:
                log.warning("Exceptie retea la cererea %s %s: %s (incercarea %d/%d)", method, path, e, attempt, self.max_retries)
                time.sleep(2 ** attempt)
                continue

            # Daca tokenul a expirat neasteptat, regeneram si reincercam
            if resp.status_code == 401 and attempt == 1:
                log.warning("Primit 401 Unauthorized, reincerc cu token proaspat...")
                self.auth._token = None
                continue

            # Gestionare rate-limit (HTTP 429 sau cod intern Bolt)
            if resp.status_code in (429, 500, 502, 503, 504):
                sleep_sec = 2 ** attempt
                log.warning("Serverul a raspuns cu status %d la %s. Astept %d secunde...", resp.status_code, path, sleep_sec)
                time.sleep(sleep_sec)
                continue

            try:
                payload = resp.json()
            except Exception:
                raise RuntimeError(f"Raspuns invalid (non-JSON): {resp.text[:300]}")

            # Verificare erori logice din API Bolt
            if payload.get("code") != 0:
                code = payload.get("code")
                msg = payload.get("message")
                err_details = payload.get("validation_errors", "")
                # Cod 1005 = TOO_MANY_REQUESTS
                if code == 1005:
                    sleep_sec = 2 ** attempt
                    log.warning("Rate limit Bolt depasit (cod 1005). Astept %d secunde...", sleep_sec)
                    time.sleep(sleep_sec)
                    continue
                raise RuntimeError(f"Eroare API Bolt ({code} - {msg}): {err_details}")

            return payload

        raise RuntimeError(f"Cererea {method} {path} a esuat dupa {self.max_retries} incercari.")

    def get_companies(self) -> list[dict]:
        """Apeleaza POST /getCompanies si returneaza lista de companii active."""
        payload = self._request("POST", "/getCompanies", {})
        companies = payload.get("data", {}).get("companies", [])
        return companies

    def _paginate(self, path: str, base_body: dict, data_key: str, max_limit: int = MAX_LIMIT_DEFAULT) -> list[dict]:
        results: list[dict] = []
        offset = 0
        while True:
            body = {**base_body, "limit": max_limit, "offset": offset}
            payload = self._request("POST", path, body)
            data = payload.get("data", {})
            batch = data.get(data_key, []) or []
            results.extend(batch)
            log.info("    %s: +%d (total %d)", data_key, len(batch), len(results))

            # Daca am primit mai putine decat limita, s-au terminat paginile
            if len(batch) < max_limit:
                break
            offset += max_limit
            time.sleep(RATE_LIMIT_DELAY_S)
        return results

    def get_ride_history(self, company_id: int, start_iso: str, end_iso: str, order_states: list[str] | None = None) -> list[dict]:
        """
        Extrage istoricul curselor (inlocuieste /getFleetOrders din v1).
        start_iso si end_iso trebuie sa fie in format strict YYYY-MM-DDTHH:mm:ssZ
        """
        body: dict[str, Any] = {
            "company_id": company_id,
            "start_datetime": start_iso,
            "end_datetime": end_iso,
        }
        if order_states:
            body["order_states"] = order_states
        return self._paginate("/getRideHistory", body, "orders", MAX_LIMIT_DEFAULT)

    def get_drivers(self, company_id: int) -> list[dict]:
        """Extrage toti soferii flotei."""
        body = {"company_id": company_id}
        return self._paginate("/getDrivers", body, "drivers", MAX_LIMIT_DEFAULT)

    def get_vehicles(self, company_id: int) -> list[dict]:
        """Extrage toate vehiculele flotei."""
        body = {"company_id": company_id}
        return self._paginate("/getVehicles", body, "vehicles", MAX_LIMIT_DEFAULT)

    def get_online_drivers(self, company_id: int) -> list[dict]:
        """Extrage starea in timp real a soferilor activi/online."""
        payload = self._request("POST", "/getOnlineDrivers", {"company_id": company_id})
        return payload.get("data", {}).get("drivers", [])


def format_iso_strict(dt: datetime) -> str:
    """Formateaza data in formatul cerut strict de Bolt API v2: YYYY-MM-DDTHH:mm:ssZ"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_raw_dataframe(records: list[dict], run_ts: str) -> pd.DataFrame:
    """
    Aplatizeaza JSON-ul pastrand campurile brute si normalizeaza tipurile de date
    pentru compatibilitate garantata Parquet / BigQuery / Power BI.
    """
    if not records:
        return pd.DataFrame()

    df = pd.json_normalize(records, sep="_")

    # Fortam coloanele numerice/financiare la float64
    for col in df.columns:
        if (
            any(col.endswith(sfx) for sfx in ("_distance_km", "_seconds", "_rating", "_distance", "_timestamp", "_price", "_fee", "_total", "_tip"))
            or any(col.startswith(pfx) for pfx in ("price_", "order_price_"))
        ):
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    # Convertim obiectele complexe imbricate (ex: 'stops') in JSON string
    for col in df.columns:
        if df[col].apply(lambda v: isinstance(v, (list, dict))).any():
            df[col] = df[col].apply(lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)

    df["ingestion_timestamp"] = run_ts
    return df


def save_df(df: pd.DataFrame, file_prefix: str, out_dir: Path) -> None:
    if df is None or df.empty:
        return

    csv_path = out_dir / f"{file_prefix}.csv"
    parquet_path = out_dir / f"{file_prefix}.parquet"

    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    try:
        df.to_parquet(parquet_path, index=False)
    except Exception as e:
        log.warning("Nu am putut salva Parquet: %s", e)

    log.info("  Salvat %s (%d randuri, %d coloane)", csv_path.name, len(df), df.shape[1])


def save_raw(records: list[dict], name: str, raw_dir: Path) -> None:
    if not records:
        return
    (raw_dir / f"{name}.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def load_credentials_v2(fleet_dir: Path) -> tuple[str, str]:
    """Incarca cheile v2 (BOLT_CLIENT_IDv2 / BOLT_CLIENT_SECRETv2) din myKey.env sau mediul de rulare."""
    env_path = fleet_dir / "myKey.env"
    creds: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                creds[k.strip()] = v.strip()

    # Prioritate chei v2
    cid = creds.get("BOLT_CLIENT_IDv2") or os.environ.get("BOLT_CLIENT_IDv2")
    secret = creds.get("BOLT_CLIENT_SECRETv2") or os.environ.get("BOLT_CLIENT_SECRETv2")

    if not cid or not secret:
        # Fallback la cheile standard daca nu sunt gasite cu sufix v2
        cid = creds.get("BOLT_CLIENT_ID") or os.environ.get("BOLT_CLIENT_ID")
        secret = creds.get("BOLT_CLIENT_SECRET") or os.environ.get("BOLT_CLIENT_SECRET")

    if not cid or not secret:
        raise SystemExit(f"Nu gasesc credentialele v2 (BOLT_CLIENT_IDv2, BOLT_CLIENT_SECRETv2) in {env_path}")
    return cid, secret


def upload_to_azure_bronze(local_file_path: Path, blob_name: str) -> None:
    """Incarca un fisier local direct in containerul Bronze din Azure Blob Storage."""
    connect_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    container_name = "bronze"

    if not connect_str:
        return

    if not local_file_path.exists():
        return

    try:
        blob_service_client = BlobServiceClient.from_connection_string(connect_str)
        blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob_name)

        log.info("Incarcare %s in Azure container '%s'...", blob_name, container_name)
        with open(local_file_path, "rb") as data:
            blob_client.upload_blob(data, overwrite=True)
        log.info("[OK] Incarcat cu succes in Azure: %s", blob_name)
    except Exception as e:
        log.error("Eroare la incarcarea in Azure: %s", e)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Bolt Fleet Raw Extractor v2 (OAuth 2.0)")
    p.add_argument("--fleet", default=".", help="Folderul proiectului / flotei")
    p.add_argument("--start", help="Data start YYYY-MM-DD")
    p.add_argument("--end", help="Data end YYYY-MM-DD")
    p.add_argument("--backfill-weekly", action="store_true", help="Extrage automat saptamana cu saptamana (Luni-Duminica)")
    p.add_argument("--snapshot-online", action="store_true", help="Extrage si un snapshot cu soferii online in acest moment")
    return p.parse_args()


def extract_v2_period(client: BoltFleetClientV2, company_id: int, start_dt: datetime, end_dt: datetime) -> tuple[list, dict, dict]:
    start_iso = format_iso_strict(start_dt)
    end_iso = format_iso_strict(end_dt)

    log.info("Preluare comenzi v2 pentru compania %d intre %s si %s...", company_id, start_iso, end_iso)
    orders = client.get_ride_history(company_id, start_iso, end_iso)

    time.sleep(RATE_LIMIT_DELAY_S)
    drivers = client.get_drivers(company_id)
    drivers_dict = {d.get("uuid") or d.get("driver_uuid") or id(d): d for d in drivers}

    time.sleep(RATE_LIMIT_DELAY_S)
    vehicles = client.get_vehicles(company_id)
    vehicles_dict = {v.get("uuid") or id(v): v for v in vehicles}

    return orders, drivers_dict, vehicles_dict


def main() -> None:
    args = parse_args()
    fleet_dir = Path(args.fleet).expanduser().resolve()
    cid, secret = load_credentials_v2(fleet_dir)
    client = BoltFleetClientV2(BoltAuthV2(cid, secret))

    companies = client.get_companies()
    if not companies:
        raise SystemExit("Nu a fost gasita nicio companie asociata acestei chei API v2.")

    log.info("Companii v2 accesibile: %s", [(c["company_id"], c.get("legal_name")) for c in companies])

    project_root = fleet_dir.parent if fleet_dir.name == "python" else fleet_dir
    out_dir = project_root / "data" / "data_bronze_v2"
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    now_utc = datetime.now(timezone.utc)
    monday_this_week = (now_utc - timedelta(days=now_utc.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    default_start = monday_this_week - timedelta(days=7)
    default_end = monday_this_week - timedelta(seconds=1)

    start = (
        datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if args.start
        else default_start
    )
    end = (
        datetime.strptime(args.end, "%Y-%m-%d").replace(tzinfo=timezone.utc, hour=23, minute=59, second=59)
        if args.end
        else default_end
    )

    run_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Snapshot optional pentru soferii online
    if args.snapshot_online:
        for comp in companies:
            cid_val = comp["company_id"]
            online = client.get_online_drivers(cid_val)
            ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            save_raw(online, f"v2_online_drivers_{cid_val}_{ts_str}", raw_dir)
            df_online = build_raw_dataframe(online, run_ts)
            save_df(df_online, f"v2_online_drivers_{cid_val}_{ts_str}", out_dir)
            log.info("Snapshot soferi online salvat: %d soferi activi.", len(online))

    for comp in companies:
        company_id = comp["company_id"]
        log.info("Procesare companie: %d (%s)...", company_id, comp.get("legal_name"))

        if args.backfill_weekly:
            log.info("=== START WEEKLY BACKFILL v2 %s -> %s ===", start.date(), end.date())
            current_start = start
            while current_start <= end:
                current_end = min(current_start + timedelta(days=6, hours=23, minutes=59, seconds=59), end)
                year, week_num, _ = current_start.isocalendar()
                week_suffix = f"{year}_W{week_num:02d}"

                log.info("Preluare Saptamana %s (%s -> %s)...", week_suffix, current_start.strftime("%Y-%m-%d %H:%M"), current_end.strftime("%Y-%m-%d %H:%M"))

                orders_raw, drivers_dict, vehicles_dict = extract_v2_period(
                    client, company_id, current_start, current_end
                )

                # Salvare JSON Brut (prefix v2_)
                save_raw(orders_raw, f"v2_orders_{week_suffix}", raw_dir)
                save_raw(list(drivers_dict.values()), f"v2_drivers_{week_suffix}", raw_dir)
                save_raw(list(vehicles_dict.values()), f"v2_vehicles_{week_suffix}", raw_dir)

                # Salvare CSV / Parquet (prefix v2_)
                save_df(build_raw_dataframe(orders_raw, run_ts), f"v2_orders_{week_suffix}", out_dir)
                save_df(build_raw_dataframe(list(drivers_dict.values()), run_ts), f"v2_drivers_{week_suffix}", out_dir)
                save_df(build_raw_dataframe(list(vehicles_dict.values()), run_ts), f"v2_vehicles_{week_suffix}", out_dir)

                # Upload Azure Bronze (in folderul dedicat bronze_v2 ca sa nu se amestece cu v1)
                upload_to_azure_bronze(raw_dir / f"v2_orders_{week_suffix}.json", f"bronze_v2/raw/v2_orders_{week_suffix}.json")
                upload_to_azure_bronze(raw_dir / f"v2_drivers_{week_suffix}.json", f"bronze_v2/raw/v2_drivers_{week_suffix}.json")
                upload_to_azure_bronze(raw_dir / f"v2_vehicles_{week_suffix}.json", f"bronze_v2/raw/v2_vehicles_{week_suffix}.json")

                upload_to_azure_bronze(out_dir / f"v2_orders_{week_suffix}.parquet", f"bronze_v2/v2_orders_{week_suffix}.parquet")
                upload_to_azure_bronze(out_dir / f"v2_drivers_{week_suffix}.parquet", f"bronze_v2/v2_drivers_{week_suffix}.parquet")
                upload_to_azure_bronze(out_dir / f"v2_vehicles_{week_suffix}.parquet", f"bronze_v2/v2_vehicles_{week_suffix}.parquet")

                upload_to_azure_bronze(out_dir / f"v2_orders_{week_suffix}.csv", f"bronze_v2/v2_orders_{week_suffix}.csv")
                upload_to_azure_bronze(out_dir / f"v2_drivers_{week_suffix}.csv", f"bronze_v2/v2_drivers_{week_suffix}.csv")
                upload_to_azure_bronze(out_dir / f"v2_vehicles_{week_suffix}.csv", f"bronze_v2/v2_vehicles_{week_suffix}.csv")

                current_start += timedelta(days=7)

            log.info("=== BACKFILL SAPTAMANAL v2 FINALIZAT CU SUCCES! ===")

        else:
            log.info("Extragere Standard v2: %s -> %s", start.date(), end.date())
            orders_raw, drivers_dict, vehicles_dict = extract_v2_period(
                client, company_id, start, end
            )

            year, week_num, _ = start.isocalendar()
            week_suffix = f"{year}_W{week_num:02d}"

            # Salvare JSON Brut (prefix v2_)
            save_raw(orders_raw, f"v2_orders_{week_suffix}", raw_dir)
            save_raw(list(drivers_dict.values()), f"v2_drivers_{week_suffix}", raw_dir)
            save_raw(list(vehicles_dict.values()), f"v2_vehicles_{week_suffix}", raw_dir)

            # Salvare CSV / Parquet (prefix v2_)
            save_df(build_raw_dataframe(orders_raw, run_ts), f"v2_orders_{week_suffix}", out_dir)
            save_df(build_raw_dataframe(list(drivers_dict.values()), run_ts), f"v2_drivers_{week_suffix}", out_dir)
            save_df(build_raw_dataframe(list(vehicles_dict.values()), run_ts), f"v2_vehicles_{week_suffix}", out_dir)

            # Upload Azure Bronze (in folderul dedicat bronze_v2 ca sa nu se amestece cu v1)
            upload_to_azure_bronze(raw_dir / f"v2_orders_{week_suffix}.json", f"bronze_v2/raw/v2_orders_{week_suffix}.json")
            upload_to_azure_bronze(raw_dir / f"v2_drivers_{week_suffix}.json", f"bronze_v2/raw/v2_drivers_{week_suffix}.json")
            upload_to_azure_bronze(raw_dir / f"v2_vehicles_{week_suffix}.json", f"bronze_v2/raw/v2_vehicles_{week_suffix}.json")

            upload_to_azure_bronze(out_dir / f"v2_orders_{week_suffix}.parquet", f"bronze_v2/v2_orders_{week_suffix}.parquet")
            upload_to_azure_bronze(out_dir / f"v2_drivers_{week_suffix}.parquet", f"bronze_v2/v2_drivers_{week_suffix}.parquet")
            upload_to_azure_bronze(out_dir / f"v2_vehicles_{week_suffix}.parquet", f"bronze_v2/v2_vehicles_{week_suffix}.parquet")

            upload_to_azure_bronze(out_dir / f"v2_orders_{week_suffix}.csv", f"bronze_v2/v2_orders_{week_suffix}.csv")
            upload_to_azure_bronze(out_dir / f"v2_drivers_{week_suffix}.csv", f"bronze_v2/v2_drivers_{week_suffix}.csv")
            upload_to_azure_bronze(out_dir / f"v2_vehicles_{week_suffix}.csv", f"bronze_v2/v2_vehicles_{week_suffix}.csv")

            log.info("Extragere v2 finalizata cu succes in: %s", out_dir)


if __name__ == "__main__":
    main()
