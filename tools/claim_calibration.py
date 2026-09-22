"""İnsan etiketli iddia–kanıt kararları için kalibrasyon raporu üretir.

Örnek JSON:
[
  {"claim": "...", "expected": "supported", "status": "supported"},
  {"claim": "...", "expected": "contradicted", "status": "uncertain"}
]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.citations.calibration import calibration_metrics


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="İnsan etiketli JSON veya claim report dosyası")
    parser.add_argument("--output", type=Path, help="Raporun yazılacağı JSON dosyası")
    args = parser.parse_args()

    raw = json.loads(args.input.read_text(encoding="utf-8"))
    records = raw.get("claims", []) if isinstance(raw, dict) else raw
    if not isinstance(records, list):
        raise ValueError("Girdi bir JSON listesi veya claims listesi taşıyan nesne olmalı.")
    report = calibration_metrics(records)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
