"""Shared settings. Change product codes or baskets here and nowhere else."""
from pathlib import Path

CORE = ["854231", "854232", "854233", "854239", "854290", "854110",
        "854121", "854129", "854130", "854160", "854190"]
EQUIPMENT = ["848610", "848620", "848640", "848690"]
BASKET_OF = {**{c: "core" for c in CORE},
             **{c: "specialised_equipment" for c in EQUIPMENT}}
BASKETS = ["core", "specialised_equipment"]

DATA = Path("data")              # files the web page reads
SOURCE = Path("source_data")     # large CEPII downloads (never committed)
WORK = Path("work")              # intermediate files (never committed)

TAIWAN = "Taiwan (Comtrade: Other Asia, nes)"

# UN Comtrade uses non-ISO codes for these partners. The first four were
# dropped from the original dashboard as "unresolved".
COMTRADE_NAMES = {
    490: TAIWAN, 251: "France", 757: "Switzerland", 579: "Norway",
    527: "Oceania, not specified", 568: "Other Europe, not specified",
    577: "Other Africa, not specified",
    637: "North and Central America, not specified",
    842: "United States", 699: "India",
}


def add_summary(text):
    """Print, and also show on the GitHub Actions run page."""
    import os
    print(text, flush=True)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
