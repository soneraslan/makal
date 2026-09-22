"""İnsan etiketli iddia–kanıt örnekleri için ölçüm yardımcıları."""
from typing import Dict, Iterable, List


VERDICTS = ("supported", "contradicted", "uncertain")


def calibration_metrics(records: Iterable[Dict]) -> Dict:
    """Tahminleri insanın verdiği beklenen kararlarla karşılaştırır.

    Her kayıt ``expected`` (veya ``expected_status``) ile uygulamanın
    ``status`` / ``predicted`` kararını taşımalıdır. Bu işlev yeni bilimsel
    hüküm üretmez; yalnızca önceden insan tarafından etiketlenmiş örneklerde
    hata ve belirsizlik oranını hesaplar.
    """
    confusion = {
        expected: {predicted: 0 for predicted in VERDICTS}
        for expected in VERDICTS
    }
    normalized: List[Dict] = []
    for position, record in enumerate(records or []):
        expected = str(
            record.get("expected", record.get("expected_status", ""))
        ).strip().lower()
        predicted = str(
            record.get("predicted", record.get("status", ""))
        ).strip().lower()
        if expected not in VERDICTS or predicted not in VERDICTS:
            raise ValueError(
                f"Kayıt {position}: expected ve predicted/status şu değerlerden biri olmalı: "
                + ", ".join(VERDICTS)
            )
        confusion[expected][predicted] += 1
        normalized.append({"expected": expected, "predicted": predicted})

    total = len(normalized)
    correct = sum(confusion[label][label] for label in VERDICTS)
    per_verdict = {}
    for verdict in VERDICTS:
        true_positive = confusion[verdict][verdict]
        false_positive = sum(
            confusion[expected][verdict]
            for expected in VERDICTS if expected != verdict
        )
        false_negative = sum(
            confusion[verdict][predicted]
            for predicted in VERDICTS if predicted != verdict
        )
        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else None
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall else None
        )
        per_verdict[verdict] = {
            "support": sum(confusion[verdict].values()),
            "precision": round(precision, 4) if precision is not None else None,
            "recall": round(recall, 4) if recall is not None else None,
            "f1": round(f1, 4) if f1 is not None else None,
        }

    return {
        "records": total,
        "correct": correct,
        "accuracy": round(correct / total, 4) if total else None,
        "confusion": confusion,
        "per_verdict": per_verdict,
        "limitations": (
            "Sonuçlar yalnızca sağlanan insan etiketli örnek kümesi için geçerlidir; "
            "bilimsel doğruluk veya kaynakların tam kapsayıcılığı hakkında hüküm vermez."
        ),
    }
