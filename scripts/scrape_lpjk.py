import csv
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# ==============================================================================
# KONFIGURASI UTAMA
# ==============================================================================
BASE_URL = "https://siki.pu.go.id/report-lpjk"
DASHBOARD_UUID = "a88934dd-6575-4085-9d8a-94aef1c77698"
PROVINSI_PARAM_ID = "494fc1c7"

OUTPUT_DIR = "data"
OUTPUT_SUFFIX = "_Data BUJK dan TKK (scrap).csv"

# Ubah menjadi True jika ingin menambahkan 1 baris "Total" di akhir tiap provinsi
INCLUDE_TOTAL_ROW = False

TARGET_PROVINCES = [
    "Sulawesi Selatan",
    "Sulawesi Barat",
    "Sulawesi Tengah",
    "Sulawesi Tenggara",
    "Sulawesi Utara",
    "Gorontalo",
    "Nasional",
]

CSV_COLUMNS = [
    "no",
    "provinsi",
    "kualifikasi",
    "jumlah_sbu",
    "jumlah_bu",
    "jumlah_skk",
    "jumlah_tkk",
    "jumlah_ska",
    "jumlah_tenaga_ahli",
    "jumlah_skt",
    "jumlah_tenaga_terampil",
    "tanggal_update",
]

NUMERIC_FIELDS = [
    "jumlah_sbu",
    "jumlah_bu",
    "jumlah_skk",
    "jumlah_tkk",
    "jumlah_ska",
    "jumlah_tenaga_ahli",
    "jumlah_skt",
    "jumlah_tenaga_terampil",
]

METRIC_CARDS = {
    "jumlah_sbu": (52, 54, ""),
    "jumlah_bu": (51, 49, ""),
    "jumlah_skk": (59, 57, "Jenjang "),
    "jumlah_tkk": (56, 52, "Jenjang "),
    "jumlah_ska": (57, 55, ""),
    "jumlah_tenaga_ahli": (54, 50, ""),
    "jumlah_skt": (58, 56, ""),
    "jumlah_tenaga_terampil": (55, 51, ""),
}

TANGGAL_UPDATE_CARD = (60, 63)

KUALIFIKASI_GROUPS = [
    ["K", "M", "B", "Spesialis"],
    [f"Jenjang {i}" for i in range(1, 10)],
    ["Muda", "Madya", "Utama"],
    ["Kelas I", "Kelas II", "Kelas III"],
]

SSL_CTX = ssl._create_unverified_context()
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": f"{BASE_URL}/public/dashboard/{DASHBOARD_UUID}",
    "Origin": "https://siki.pu.go.id",
}


# ==============================================================================
# FUNGSI PENGAMBILAN DATA API METABASE
# ==============================================================================
def fetch_json(url: str, retries: int = 3) -> dict | list:
    last_err = None
    proxy_url = os.environ.get("PROXY_URL", "").strip()
    handlers = [urllib.request.HTTPSHandler(context=SSL_CTX)]
    if proxy_url:
        handlers.insert(0, urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)

    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=HTTP_HEADERS)
            with opener.open(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body_preview = ""
            try:
                body_preview = e.read().decode("utf-8", errors="ignore")[:300].replace("\n", " ")
            except Exception:
                pass
            last_err = f"{e} | Detail: {body_preview}"
            if attempt < retries:
                time.sleep(2 * attempt)
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Gagal mengakses {url}: {last_err}")


def get_dashboard_targets() -> dict[int, list]:
    meta_url = f"{BASE_URL}/api/public/dashboard/{DASHBOARD_UUID}"
    meta = fetch_json(meta_url)
    targets = {}

    for dc in meta.get("dashcards") or meta.get("ordered_cards") or []:
        dc_id = dc.get("id")
        for pm in dc.get("parameter_mappings") or []:
            if pm.get("parameter_id") == PROVINSI_PARAM_ID:
                targets[dc_id] = pm.get("target")
                break

    return targets


def resolve_province_api_names() -> dict[str, str]:
    resolved = {p: p for p in TARGET_PROVINCES if p != "Nasional"}
    url = f"{BASE_URL}/api/public/dashboard/{DASHBOARD_UUID}/params/{PROVINSI_PARAM_ID}/values"

    try:
        raw = fetch_json(url)
        values_list = raw.get("values", []) if isinstance(raw, dict) else raw

        flat_values = []
        for item in values_list:
            if isinstance(item, list) and item:
                flat_values.append(str(item[0]).strip())
            elif isinstance(item, str):
                flat_values.append(item.strip())

        lookup = {v.lower(): v for v in flat_values}
        for target in list(resolved.keys()):
            if target.lower() in lookup:
                resolved[target] = lookup[target.lower()]
            else:
                for k, v in lookup.items():
                    if target.lower() in k:
                        resolved[target] = v
                        break
    except Exception as e:
        print(f"Info: menggunakan nama provinsi standar ({e})")

    return resolved


def fetch_card(
    dc_id: int,
    card_id: int,
    target: list | None = None,
    prov_api_value: str | None = None,
    value_as_list: bool = True,
) -> dict:
    url = f"{BASE_URL}/api/public/dashboard/{DASHBOARD_UUID}/dashcard/{dc_id}/card/{card_id}"

    if prov_api_value is not None:
        param_obj = {
            "id": PROVINSI_PARAM_ID,
            "type": "string/=",
            "value": [prov_api_value] if value_as_list else prov_api_value,
        }
        if target is not None:
            param_obj["target"] = target

        qs = urllib.parse.urlencode(
            {"parameters": json.dumps([param_obj], ensure_ascii=False)}
        )
        url = f"{url}?{qs}"

    return fetch_json(url)


def parse_pivot_rows(card_json: dict, prefix: str = "") -> tuple[dict[str, int], int]:
    data = card_json.get("data", {})
    cols = [str(c.get("name", "")).lower() for c in data.get("cols", [])]
    rows = data.get("rows", [])

    pg_idx = cols.index("pivot-grouping") if "pivot-grouping" in cols else -1

    result = {}
    pivot_total = 0

    for row in rows:
        if not row:
            continue

        count_val = int(row[-1]) if row[-1] is not None else 0

        if pg_idx != -1 and row[pg_idx] == 1:
            pivot_total = count_val
            continue

        raw_label = row[0]
        if raw_label is None or str(raw_label).strip() == "":
            label = "Lainnya"
        else:
            label_str = str(raw_label).strip()
            if prefix and not label_str.lower().startswith(prefix.strip().lower()):
                label = f"{prefix}{label_str}"
            else:
                label = label_str

        result[label] = result.get(label, 0) + count_val

    if pivot_total == 0:
        pivot_total = sum(result.values())

    return result, pivot_total


def get_tanggal_update() -> str:
    dc_id, card_id = TANGGAL_UPDATE_CARD
    try:
        res = fetch_card(dc_id, card_id)
        rows = res.get("data", {}).get("rows", [])
        if rows and rows[0] and rows[0][0]:
            raw_ts = str(rows[0][0]).strip()
            return raw_ts.replace("T", " ")[:19]
    except Exception as e:
        print(f"Info: gagal membaca card Tanggal Update ({e}), pakai tanggal lokal.")

    wita = timezone(timedelta(hours=8))
    return datetime.now(wita).strftime("%Y-%m-%d %H:%M:%S")


def format_date_prefix(tanggal_update: str) -> str:
    """Mengubah bagian tanggal 'YYYY-MM-DD' menjadi 'yyyymmdd' untuk nama file."""
    digits = re.sub(r"[^\d]", "", tanggal_update[:10])
    if len(digits) == 8:
        return digits
    wita = timezone(timedelta(hours=8))
    return datetime.now(wita).strftime("%Y%m%d")


# ==============================================================================
# PROSES UTAMA
# ==============================================================================
def collect_province_metrics(
    prov_display: str,
    prov_api_value: str | None,
    targets: dict[int, list],
    value_as_list: bool = True,
) -> tuple[dict[str, dict[str, int]], dict[str, int]]:
    metrics_by_kual = {}
    totals = {}

    for field, (dc_id, card_id, prefix) in METRIC_CARDS.items():
        card_json = fetch_card(
            dc_id=dc_id,
            card_id=card_id,
            target=targets.get(dc_id),
            prov_api_value=prov_api_value,
            value_as_list=value_as_list,
        )
        parsed, total_val = parse_pivot_rows(card_json, prefix=prefix)
        totals[field] = total_val

        for kual, val in parsed.items():
            if kual not in metrics_by_kual:
                metrics_by_kual[kual] = {f: 0 for f in NUMERIC_FIELDS}
            metrics_by_kual[kual][field] = val

    print(
        f"  [{prov_display}] BU={totals['jumlah_bu']:,} | SBU={totals['jumlah_sbu']:,} | "
        f"TKK={totals['jumlah_tkk']:,} | SKK={totals['jumlah_skk']:,}"
    )
    return metrics_by_kual, totals


def build_rows_for_province(
    prov_display: str,
    metrics_by_kual: dict[str, dict[str, int]],
    totals: dict[str, int],
    tanggal_update: str,
) -> list[dict]:
    ordered_kuals = [k for group in KUALIFIKASI_GROUPS for k in group]
    extra_kuals = sorted(k for k in metrics_by_kual.keys() if k not in ordered_kuals)
    all_kuals = ordered_kuals + extra_kuals

    rows = []
    for kual in all_kuals:
        values = metrics_by_kual.get(kual, {f: 0 for f in NUMERIC_FIELDS})
        rows.append(
            {
                "provinsi": prov_display,
                "kualifikasi": kual,
                **{f: values[f] for f in NUMERIC_FIELDS},
                "tanggal_update": tanggal_update,
            }
        )

    if INCLUDE_TOTAL_ROW:
        rows.append(
            {
                "provinsi": prov_display,
                "kualifikasi": "Total",
                **{f: totals[f] for f in NUMERIC_FIELDS},
                "tanggal_update": tanggal_update,
            }
        )

    return rows


def main():
    print("1. Mengambil konfigurasi dashboard Metabase LPJK...")
    targets = get_dashboard_targets()
    prov_api_map = resolve_province_api_names()
    tanggal_update = get_tanggal_update()
    date_prefix = format_date_prefix(tanggal_update)
    output_csv = os.path.join(OUTPUT_DIR, f"{date_prefix}{OUTPUT_SUFFIX}")
    print(f"   Tanggal Update SIKI: {tanggal_update}")
    print(f"   Target File Output : {output_csv}")

    print("2. Mengambil data Nasional...")
    nasional_metrics, nasional_totals = collect_province_metrics(
        prov_display="Nasional",
        prov_api_value=None,
        targets=targets,
    )

    print("3. Mengambil data 6 Provinsi di Pulau Sulawesi...")
    province_results = {"Nasional": (nasional_metrics, nasional_totals)}
    value_as_list = True

    for idx, prov in enumerate(TARGET_PROVINCES):
        if prov == "Nasional":
            continue

        api_val = prov_api_map[prov]
        metrics, totals = collect_province_metrics(
            prov_display=prov,
            prov_api_value=api_val,
            targets=targets,
            value_as_list=value_as_list,
        )

        if idx == 0 and totals["jumlah_bu"] == nasional_totals["jumlah_bu"]:
            print("   Info: mencoba format parameter string tunggal...")
            value_as_list = False
            metrics, totals = collect_province_metrics(
                prov_display=prov,
                prov_api_value=api_val,
                targets=targets,
                value_as_list=value_as_list,
            )
            if totals["jumlah_bu"] == nasional_totals["jumlah_bu"]:
                raise RuntimeError(
                    f"Filter provinsi '{api_val}' tidak terbaca oleh server Metabase "
                    f"(angka masih sama dengan Nasional)."
                )

        province_results[prov] = (metrics, totals)

    final_rows = []
    for prov in TARGET_PROVINCES:
        metrics, totals = province_results[prov]
        final_rows.extend(build_rows_for_province(prov, metrics, totals, tanggal_update))

    for no, row in enumerate(final_rows, start=1):
        row["no"] = no

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(output_csv, mode="w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(final_rows)

    print(f"\nSUKSES: {len(final_rows)} baris berhasil disimpan ke {output_csv}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
