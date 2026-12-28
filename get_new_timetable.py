from bs4 import BeautifulSoup
import pandas as pd
from urllib.parse import urljoin
from datetime import datetime
import re
import requests
from pathlib import Path

import pandas as pd
import requests
import pdfplumber


BASE_URL = "https://www.ktmb.com.my"
TIME_TABLE_URL = urljoin(BASE_URL, "/TrainTime.html")


headers = {'User-Agent': 'Mozilla/5.0'}
response = requests.get(TIME_TABLE_URL, headers=headers)
response.raise_for_status()

soup = BeautifulSoup(response.text, 'html.parser')


MONTH_MAP = {
    'january': 1, 'jan': 1, 'januari': 1,
    'february': 2, 'feb': 2, 'februari': 2,
    'march': 3, 'mar': 3, 'mac': 3,
    'april': 4, 'apr': 4,
    'may': 5, 'mei': 5,
    'june': 6, 'jun': 6,
    'july': 7, 'jul': 7, 'julai': 7,
    'august': 8, 'aug': 8, 'ogos': 8,
    'september': 9, 'sep': 9, 'sept': 9,
    'october': 10, 'oct': 10, 'oktober': 10,
    'november': 11, 'nov': 11,
    'december': 12, 'dec': 12, 'disember': 12, 'dis': 12,
}


def parse_dates(date_str):
    """Returns (effective_date, end_date) as YYYYMMDD strings.
    - Single date: effective_date = YYYYMMDD, end_date = ''
    - Multi-date list/range: effective_date = first, end_date = last
    - Unparseable: ('NA', '')
    """
    if not date_str or not str(date_str).strip():
        return 'NA', ''

    text = str(date_str).strip()
    text = re.sub(r'(?i)^effective\s*', '', text)
    text = re.sub(r'(?i)\s*only$', '', text)
    text = text.replace(',', ' ').replace('&', ' ').replace('–', ' ').replace('-', ' ')
    text = re.sub(r'(?i)\band\b', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()

    # Pattern 1: multiple days sharing one month & year, e.g. "22 23 24 December 2026"
    m = re.match(r'^((?:\d{1,2}\s+)+)([A-Za-z]+)\s+(\d{4})$', text)
    if m:
        days_str, month_name, year_str = m.groups()
        month_num = MONTH_MAP.get(month_name.lower())
        if month_num:
            days = [int(d) for d in days_str.split()]
            year = int(year_str)
            try:
                start_dt = datetime(year, month_num, min(days))
                end_dt = datetime(year, month_num, max(days))
                end_str = end_dt.strftime('%Y%m%d') if min(days) != max(days) else ''
                return start_dt.strftime('%Y%m%d'), end_str
            except ValueError:
                pass

    # Pattern 2: single date e.g. "1 January 2027"
    m = re.match(r'^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$', text)
    if m:
        day_str, month_name, year_str = m.groups()
        month_num = MONTH_MAP.get(month_name.lower())
        if month_num:
            try:
                dt = datetime(int(year_str), month_num, int(day_str))
                return dt.strftime('%Y%m%d'), ''
            except ValueError:
                pass

    # Pattern 3: multiple dates across months, e.g. "15 Dec 2026 14 Jan 2027"
    matches = re.findall(r'(\d{1,2})\s+([A-Za-z]+)(?:\s+(\d{4}))?', text)
    if matches:
        parsed = []
        last_year = None
        for day_str, month_name, year_str in reversed(matches):
            month_num = MONTH_MAP.get(month_name.lower())
            if not month_num:
                continue
            if year_str:
                last_year = int(year_str)
            if last_year is None:
                continue
            try:
                parsed.append(datetime(last_year, month_num, int(day_str)))
            except ValueError:
                continue
        if parsed:
            parsed.sort()
            if len(parsed) == 1:
                return parsed[0].strftime('%Y%m%d'), ''
            return parsed[0].strftime('%Y%m%d'), parsed[-1].strftime('%Y%m%d')

    return 'NA', ''


rows = []

for group in soup.select('.doc-group'):
    title_el = group.select_one('.doc-group__title')
    category = title_el.get_text(" ", strip=True) if title_el else ""

    for item in group.select('.doc-item'):
        doc_title = item.select_one('.doc-title')
        doc_dates = item.select_one('.doc-dates')
        doc_dl    = item.select_one('.doc-dl')

        title_text = doc_title.get_text(" ", strip=True) if doc_title else ""
        title_lower = title_text.lower()
        dates_text = doc_dates.get_text(" ", strip=True) if doc_dates else ""

        if 'weekday' in title_lower:
            schedule = 'Weekday'
        elif 'weekend' in title_lower:
            schedule = 'Weekend'
        else:
            schedule = 'NA'

        effective_date, end_date = parse_dates(dates_text)

        dl_link = None
        if doc_dl:
            a = doc_dl if doc_dl.name == 'a' else doc_dl.find('a')
            raw_href = a.get('href') if a else None
            if raw_href:
                dl_link = urljoin(BASE_URL, raw_href)

        rows.append({
            "CATEGORY":       category,
            "DOC_TITLE":      title_text,
            "DOC_DATES":      dates_text,
            "EFFECTIVE_DATE": effective_date,
            "END_DATE":       end_date,
            "SCHEDULE":       schedule,
            "DOC_DL":         dl_link,
            # "IS_NEW":         bool(item.select_one('.doc-tag--new')),
        })

combined_df = pd.DataFrame(rows)
print(f"Total all rows: {len(combined_df)}")


komuter_df = combined_df[combined_df['CATEGORY'].str.contains('komuter', case=False, na=False)].copy()
print(f"Total komuter rows: {len(komuter_df)}")
komuter_df


OUT_DIR = Path("ktmb_parquet")
OUT_DIR.mkdir(exist_ok=True)


def clean_part(value: str) -> str:
    """Lowercase and make filename-safe."""
    value = str(value).strip().lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


def make_parquet_name(row: pd.Series) -> str:
    title = str(row["DOC_TITLE"]).lower()
    category = str(row["CATEGORY"]).strip()
    schedule = clean_part(row["SCHEDULE"])
    effective = clean_part(row["EFFECTIVE_DATE"])
    end = clean_part(row["END_DATE"])

    if category == "Komuter Utara":
        name = f"utara_{effective}"
        if end:
            name += f"_{end}"
        return f"{name}.parquet"

    if "klang" in title:
        return f"klang_{schedule}_{effective}.parquet"

    if "batu caves" in title:
        return f"batu_caves_{schedule}_{effective}.parquet"

    raise ValueError(f"Unhandled row: {row['CATEGORY']} | {row['DOC_TITLE']}")


def download_pdf(url: str, path: Path) -> bool:
    if not url:
        return False
    try:
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
        return True
    except Exception as e:
        print(f"  ! PDF download failed: {e}")
        return False


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).strip().lower()).strip("_")


def extract_direction_from_title(title: str):
    """
    'JADUAL WAKTU KTM KOMUTER LALUAN BATU CAVES KE PULAU SEBANG ...'
    -> 'batu_caves_ke_pulau_sebang'
    """
    m = re.search(
        r"LALUAN\s+(.+?)\s+KE\s+(.+?)(?:\s+(?:HARI|MULAI|EFFECTIVE|BERIKUT)|$)",
        str(title),
        re.I,
    )
    if m:
        return f"{slugify(m.group(1))}_ke_{slugify(m.group(2))}"
    return None


def extract_direction_from_stations(df: pd.DataFrame):
    """
    Fallback: derive direction from first and last station in the table.
    Ignores NOMBOR TRIP / NOMBOR TREN rows.
    """
    if df.empty or "STATION" not in df.columns:
        return None
    stations = [
        s for s in df["STATION"].astype(str).str.strip().tolist()
        if s and s.upper() not in ("", "NAN", "NONE",
                                   "NOMBOR TRIP", "NOMBOR TREN")
    ]
    if len(stations) < 2:
        return None
    origin = slugify(stations[0])
    dest = slugify(stations[-1])
    if not origin or not dest or origin == dest:
        return None
    return f"{origin}_ke_{dest}"


# ---------------------------------------------------------------- table split
def _is_title_row(row) -> bool:
    if not row:
        return False
    first = str(row[0]).strip().upper() if row[0] else ""
    return "JADUAL WAKTU" in first


def _is_trip_row(row) -> bool:
    if not row:
        return False
    first = str(row[0]).strip().upper() if row[0] else ""
    return "NOMBOR TRIP" in first


def split_table_rows(table):
    """
    Split a single pdfplumber table (list of rows) into sub-tables.
    A new sub-table begins when we see:
      - a title row ('JADUAL WAKTU ...'), or
      - a second 'NOMBOR TRIP' row that is NOT immediately after a title row.
    """
    if not table:
        return []

    sub_tables = []
    current = []

    for row in table:
        if _is_title_row(row):
            if current:
                sub_tables.append(current)
                current = []
            current.append(row)
            continue

        if _is_trip_row(row):
            has_trip = any(_is_trip_row(r) for r in current)
            if has_trip:
                sub_tables.append(current)
                current = []
            current.append(row)
            continue

        current.append(row)

    if current:
        sub_tables.append(current)

    return [t for t in sub_tables if len(t) >= 3]


def parse_table(table):
    """
    Convert ONE sub-table into (title, DataFrame).

    Rules:
      - Column 0 is 'STATION' (uppercase)
      - Headers come from NOMBOR TREN row if present,
        otherwise NOMBOR TRIP row, otherwise COL_1..N
      - Both NOMBOR TRIP and NOMBOR TREN rows are dropped from data
    """
    if not table or not table[0]:
        return "", pd.DataFrame()

    title = str(table[0][0]).strip() if table[0][0] else ""

    start = 1 if _is_title_row(table[0]) else 0
    rows = [list(r) for r in table[start:]
            if any(c and str(c).strip() for c in r)]
    if not rows:
        return title, pd.DataFrame()

    n_cols = max(len(r) for r in rows)
    rows = [r + [None] * (n_cols - len(r)) if len(r) < n_cols else r[:n_cols]
            for r in rows]

    train_row_idx = None
    trip_row_idx = None
    for i, r in enumerate(rows):
        label = str(r[0]).strip().upper() if r[0] else ""
        if "NOMBOR TREN" in label:
            train_row_idx = i
        if "NOMBOR TRIP" in label:
            trip_row_idx = i

    if train_row_idx is not None:
        train_values = rows[train_row_idx][1:]
        columns = ["STATION"] + [
            str(v).strip() if v and str(v).strip() else f"TREN_{i+1}"
            for i, v in enumerate(train_values)
        ]
    elif trip_row_idx is not None:
        trip_values = rows[trip_row_idx][1:]
        columns = ["STATION"] + [
            str(v).strip() if v and str(v).strip() else f"TRIP_{i+1}"
            for i, v in enumerate(trip_values)
        ]
    else:
        columns = ["STATION"] + [f"COL_{i+1}" for i in range(n_cols - 1)]

    drop_idxs = set()
    if train_row_idx is not None:
        drop_idxs.add(train_row_idx)
    if trip_row_idx is not None:
        drop_idxs.add(trip_row_idx)

    data_rows = [r for i, r in enumerate(rows) if i not in drop_idxs]
    if not data_rows:
        return title, pd.DataFrame()

    df = pd.DataFrame(data_rows, columns=columns)

    df["STATION"] = (
        df["STATION"]
        .astype("object")
        .where(df["STATION"].notna(), "")
        .astype(str)
        .str.strip()
        .str.upper()
    )

    # FIX: non-capturing group avoids pandas UserWarning
    df = df[~df["STATION"].str.upper()
              .str.contains(r"NOMBOR\s+(?:TRIP|TREN)", na=False)]

    return title, df.reset_index(drop=True)


def extract_pdf_tables(pdf_path: Path):
    """
    Return list of (title, DataFrame) tuples — one per logical timetable.
    """
    results = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            for table in page.extract_tables() or []:
                if not table:
                    continue
                for sub in split_table_rows(table):
                    title, df = parse_table(sub)
                    if df.empty:
                        continue
                    df["_page"] = page_num
                    df["_table_title"] = title
                    results.append((title, df))
    return results


# ---------------------------------------------------------------- save summary
def save_timetables_info(komuter_df: pd.DataFrame, out_dir: Path) -> Path:
    """
    Save komuter_df as a summary table at <out_dir>/timetables_info.parquet.
    Adds a generated `PARQUET_BASE` column (base filename without .parquet).
    """
    summary = komuter_df.copy()
    summary["PARQUET_BASE"] = summary.apply(
        lambda r: make_parquet_name(r).replace(".parquet", ""), axis=1
    )
    info_path = out_dir / "timetables_info.parquet"
    summary.to_parquet(info_path, index=False)
    print(f"Saved summary: {info_path} ({len(summary)} rows)")
    return info_path


# ---------------------------------------------------------------- iteration
save_timetables_info(komuter_df, OUT_DIR)

for _, row in komuter_df.iterrows():
    base_name = make_parquet_name(row).replace(".parquet", "")
    pdf_path = OUT_DIR / f"{base_name}.pdf"

    ok = download_pdf(row["DOC_DL"], pdf_path)

    meta = {
        "CATEGORY":       row["CATEGORY"],
        "DOC_TITLE":      row["DOC_TITLE"],
        "EFFECTIVE_DATE": row["EFFECTIVE_DATE"],
        "END_DATE":       row["END_DATE"],
        "SCHEDULE":       row["SCHEDULE"],
        "DOC_DL":         row["DOC_DL"],
        "PDF_FILE":       pdf_path.name if ok else None,
    }

    if not ok:
        pd.DataFrame([meta]).to_parquet(OUT_DIR / f"{base_name}.parquet", index=False)
        print(f"! No PDF — metadata only: {base_name}.parquet")
        continue

    tables = extract_pdf_tables(pdf_path)
    if not tables:
        pd.DataFrame([meta]).to_parquet(OUT_DIR / f"{base_name}.parquet", index=False)
        print(f"! No tables — metadata only: {base_name}.parquet")
        continue

    multi = len(tables) > 1

    for idx, (title, tdf) in enumerate(tables, start=1):
        direction = extract_direction_from_title(title)
        if not direction:
            direction = extract_direction_from_stations(tdf)

        if multi:
            suffix = direction if direction else f"table_{idx}"
            out_name = f"{base_name}_{suffix}.parquet"
        else:
            out_name = f"{base_name}.parquet"

        for k, v in meta.items():
            tdf[k] = v
        tdf["DIRECTION"] = direction or f"table_{idx}"

        out_path = OUT_DIR / out_name
        tdf.to_parquet(out_path, index=False)
        print(f"Saved: {out_path} ({len(tdf)} rows)")