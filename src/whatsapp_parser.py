"""Input adapter: daily-generation reports shared in a WhatsApp group export.

Reads the report format of the monitoring app used in the proof-of-concept
study (Gujarat's SKY scheme). Other report formats need their own offsets
or a new adapter that writes the same output table: date, farmer_id, kWh/kWp.

Privacy by design: names and phone numbers are read only to look up a
pseudonymous farmer ID (e.g. "P1") and are never written out. Senders who are
not in the ID map are dropped. Keep the raw chat export and the ID map outside
this repository (see .gitignore).

Usage:
    python src/whatsapp_parser.py CHAT_EXPORT.txt [MORE.txt ...] \
        --id-map private/id_map.csv --out data/generation_daily.csv

id_map.csv has two columns: account_name,farmer_id
"""
import argparse
import re
import unicodedata
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

# "23/06/24, 11:18 am - <sender>: <message>"
HEADER = re.compile(r"(\d{2}/\d{2}/\d{2}), (\d{1,2}:\d{2}\s*[ap]m) - (.+?): (.+)")
SKIP = {"<Media omitted>", "This message was deleted"}

# Line offsets of each field after the header line, in the SKY app's
# copy-paste report format used in the study group.
OFFSETS = {
    "gen_kwh": 11,
    "capacity_kwp": 16,
}


def clean_line(text):
    """Normalise unicode and the odd whitespace WhatsApp exports contain."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(" " if unicodedata.category(c).startswith("Z") else c for c in text)
    return re.sub(r"\s+", " ", text).strip()


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return np.nan


def parse_lines(lines, id_map):
    """Yield one record per report. The report posted on day D covers day D-1."""
    for idx, raw in enumerate(lines):
        m = HEADER.match(clean_line(raw))
        if not m:
            continue
        date_s, time_s, _sender, account = m.groups()
        if account in SKIP or account not in id_map:
            continue
        try:
            posted = datetime.strptime(f"{date_s} {time_s}", "%d/%m/%y %I:%M %p")
            gen = to_float(lines[idx + OFFSETS["gen_kwh"]].split()[0])
            cap = to_float(lines[idx + OFFSETS["capacity_kwp"]].split(":")[1].split()[-3])
        except (IndexError, ValueError):
            continue
        yield {
            "farmer_id": id_map[account],
            "date": (posted - timedelta(days=1)).date(),
            "gen_kwh_per_kwp": gen / cap if cap else np.nan,
        }


def parse_files(paths, id_map):
    records = []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            records.extend(parse_lines(f.readlines(), id_map))
    df = pd.DataFrame(records).drop_duplicates(subset=["farmer_id", "date"], keep="first")
    # Wide format: one column per farmer, one row per day.
    return df.pivot(index="date", columns="farmer_id", values="gen_kwh_per_kwp").reset_index()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exports", nargs="+")
    ap.add_argument("--id-map", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    ids = pd.read_csv(args.id_map)
    id_map = dict(zip(ids["account_name"], ids["farmer_id"]))
    wide = parse_files(args.exports, id_map)
    wide.to_csv(args.out, index=False)
    print(f"Wrote {len(wide)} days x {wide.shape[1] - 1} farmers to {args.out}")


if __name__ == "__main__":
    main()
