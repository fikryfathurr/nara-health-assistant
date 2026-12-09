import math
from typing import List, Dict, Optional

# These hand-authored item parameters are provisional and have not been calibrated.
# The CDC PHQ-9 dataset does not contain responses to this custom item bank.
IRT_ITEMS_20: List[Dict] = [
    {"id": "EE_01", "dim": "Emotional Exhaustion", "a": 1.85, "b": -0.60, "id_text": "Seberapa sering energi emosional Anda terasa terkuras setelah menyelesaikan aktivitas harian?", "en_text": "How often does your emotional energy feel drained after finishing daily activities?"},
    {"id": "CF_01", "dim": "Kelelahan Kognitif", "a": 1.92, "b": -0.20, "id_text": "Seberapa sering Anda sulit mempertahankan fokus pada satu tugas tanpa pikiran melayang?", "en_text": "How often do you struggle to stay focused on one task without your mind wandering?"},
    {"id": "DA_01", "dim": "Distres Afektif", "a": 1.75, "b": 0.10, "id_text": "Dalam beberapa hari terakhir, seberapa sering Anda kehilangan minat pada hal yang biasanya disukai?", "en_text": "Over the past few days, how often have you lost interest in things you usually enjoy?"},
    {"id": "CF_02", "dim": "Kelelahan Kognitif", "a": 2.05, "b": 0.45, "id_text": "Seberapa sering kepala terasa penuh (brain fog) saat mengambil keputusan sederhana?", "en_text": "How often does your head feel foggy when making simple decisions?"},
    {"id": "EE_02", "dim": "Emotional Exhaustion", "a": 1.80, "b": 0.70, "id_text": "Seberapa sering Anda merasa sudah lelah secara mental sejak bangun tidur di pagi hari?", "en_text": "How often do you feel mentally tired right after waking up in the morning?"},
    {"id": "DA_02", "dim": "Distres Afektif", "a": 1.95, "b": 0.90, "id_text": "Seberapa sering Anda merasa kewalahan atau murung menghadapi tuntutan yang menumpuk?", "en_text": "How often do you feel overwhelmed or down when facing piling demands?"},
    {"id": "CF_03", "dim": "Kelelahan Kognitif", "a": 1.70, "b": -0.95, "id_text": "Seberapa sering Anda butuh waktu lebih lama dari biasanya untuk memahami informasi?", "en_text": "How often do you need longer than usual to understand information?"},
    {"id": "EE_03", "dim": "Emotional Exhaustion", "a": 2.10, "b": 1.15, "id_text": "Seberapa sering Anda ingin menarik diri karena terlalu lelah berinteraksi?", "en_text": "How often do you want to withdraw because you are too tired to interact?"},
    {"id": "DA_03", "dim": "Distres Afektif", "a": 1.88, "b": 1.35, "id_text": "Seberapa sering muncul rasa hampa yang sulit hilang meski sudah beristirahat?", "en_text": "How often do you feel an emptiness that lingers despite resting?"},
    {"id": "CF_04", "dim": "Kelelahan Kognitif", "a": 1.65, "b": 0.25, "id_text": "Seberapa sering Anda mudah lupa detail kecil yang baru saja direncanakan?", "en_text": "How often do you easily forget small details you just planned?"},
    {"id": "EE_04", "dim": "Emotional Exhaustion", "a": 1.78, "b": -0.35, "id_text": "Seberapa sering tuntutan pekerjaan atau kuliah terasa menguras tenaga batin Anda?", "en_text": "How often do work or study demands feel draining to your inner energy?"},
    {"id": "CF_05", "dim": "Kelelahan Kognitif", "a": 1.90, "b": 0.55, "id_text": "Seberapa sering alur berpikir Anda tersendat saat harus berpindah antar-tugas?", "en_text": "How often does your train of thought stall when switching between tasks?"},
    {"id": "DA_04", "dim": "Distres Afektif", "a": 1.82, "b": -0.10, "id_text": "Seberapa sering Anda merasa cemas atau gelisah tanpa sebab yang jelas?", "en_text": "How often do you feel anxious or restless without a clear reason?"},
    {"id": "EE_05", "dim": "Emotional Exhaustion", "a": 1.98, "b": 0.85, "id_text": "Seberapa sering Anda merasa kehabisan kesabaran terhadap hal-hal kecil?", "en_text": "How often do you run out of patience over minor things?"},
    {"id": "CF_06", "dim": "Kelelahan Kognitif", "a": 1.74, "b": 1.05, "id_text": "Seberapa sering mata dan pikiran terasa berat menatap layar dalam waktu lama?", "en_text": "How often do your eyes and mind feel heavy staring at screens for long periods?"},
    {"id": "DA_05", "dim": "Distres Afektif", "a": 1.86, "b": 0.40, "id_text": "Seberapa sering Anda merasa kurang berharga atau pesimis dengan hasil usaha sendiri?", "en_text": "How often do you feel inadequate or pessimistic about your own efforts?"},
    {"id": "EE_06", "dim": "Emotional Exhaustion", "a": 1.72, "b": -0.75, "id_text": "Seberapa sering Anda merasa akhir pekan atau waktu libur belum cukup memulihkan lelah?", "en_text": "How often do weekends or days off feel insufficient to recover from fatigue?"},
    {"id": "CF_07", "dim": "Kelelahan Kognitif", "a": 1.94, "b": 0.15, "id_text": "Seberapa sering Anda harus membaca ulang kalimat yang sama karena tidak masuk ke pikiran?", "en_text": "How often do you have to re-read the same sentence because it didn't register?"},
    {"id": "DA_06", "dim": "Distres Afektif", "a": 2.02, "b": 1.50, "id_text": "Seberapa sering suasana hati Anda terasa tertekan sepanjang hari?", "en_text": "How often does your mood feel weighed down throughout the day?"},
    {"id": "EE_07", "dim": "Emotional Exhaustion", "a": 1.89, "b": 1.25, "id_text": "Seberapa sering Anda merasa tidak punya sisa energi untuk rencana pribadi setelah kerja?", "en_text": "How often do you feel you have no energy left for personal plans after work?"}
]

_NOTE_DIMENSION_TERMS = {
    "Emotional Exhaustion": (
        "tidur", "lelah", "capek", "energi", "istirahat", "jenuh", "burnout",
    ),
    "Kelelahan Kognitif": (
        "fokus", "konsentr", "lupa", "ingatan", "brain fog", "pikir", "bacaan", "keputusan",
    ),
    "Distres Afektif": (
        "cemas", "gelisah", "murung", "sedih", "minat", "anhedonia", "depresi",
        "hampa", "putus asa", "berharga", "pesimis",
    ),
}


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)


def _prioritized_dimensions(note_text: str) -> set[str]:
    normalized_note = note_text.casefold()
    return {
        dimension
        for dimension, terms in _NOTE_DIMENSION_TERMS.items()
        if any(term in normalized_note for term in terms)
    }


def compute_prior_theta(sleep_hours: float, focus_hours: float, micro_breaks: int, task_load: int, note_text: str = "") -> float:
    """Estimate a starting value from check-in inputs, not free-text keywords."""
    theta0 = 0.0
    theta0 += (7.5 - sleep_hours) * 0.30
    theta0 += (focus_hours - 7.0) * 0.15
    theta0 += (4 - micro_breaks) * 0.12
    theta0 += (task_load - 3) * 0.25
    return round(max(-2.2, min(2.2, theta0)), 3)


def fisher_information(theta: float, a: float, b: float) -> float:
    p = _sigmoid(a * (theta - b))
    return (a ** 2) * p * (1.0 - p)


def _has_stable_extreme_pattern(
    item_by_id: Dict[str, Dict],
    asked_ids: List[str],
    response_history: List[int],
    item_id: str,
    response: int,
) -> bool:
    recent_answers = list(zip(asked_ids + [item_id], response_history + [response]))[-4:]
    recent_responses = [answer for _, answer in recent_answers]
    if len(recent_responses) < 4 or recent_responses[0] not in (0, 4):
        return False
    if any(answer != recent_responses[0] for answer in recent_responses):
        return False
    dimensions = {item_by_id[answered_id]["dim"] for answered_id, _ in recent_answers}
    return len(dimensions) >= 2


def select_next_item(theta: float, asked_ids: List[str], note_text: str = "") -> Optional[Dict]:
    candidates = [item for item in IRT_ITEMS_20 if item["id"] not in asked_ids]
    if not candidates:
        return None
    prioritized_dimensions = _prioritized_dimensions(note_text)
    relevant_candidates = [
        item for item in candidates if item["dim"] in prioritized_dimensions
    ]
    if relevant_candidates:
        candidates = relevant_candidates
    best_item = max(candidates, key=lambda it: fisher_information(theta, it["a"], it["b"]))
    info_val = fisher_information(theta, best_item["a"], best_item["b"])
    return {**best_item, "fisher_info": round(info_val, 3)}


def update_theta_and_stop(
    theta: float,
    se: float,
    step_count: int,
    item_id: str,
    response_0_to_4: int,
    asked_ids: List[str],
    response_history: Optional[List[int]] = None,
    min_items: int = 5,
    max_items: int = 20,
    se_threshold: float = 0.55,
    note_text: str = "",
) -> Dict:
    item_by_id = {item["id"]: item for item in IRT_ITEMS_20}
    if item_id not in item_by_id:
        raise ValueError(f"Unknown IRT item: {item_id}")
    if type(response_0_to_4) is not int or not 0 <= response_0_to_4 <= 4:
        raise ValueError("IRT responses must be integers from 0 to 4")
    if not math.isfinite(theta) or not math.isfinite(se) or se <= 0:
        raise ValueError("IRT theta must be finite and standard error must be positive")
    if not 1 <= min_items <= max_items <= len(IRT_ITEMS_20):
        raise ValueError("IRT item limits must satisfy 1 <= min_items <= max_items <= bank size")
    if step_count < 1 or step_count > max_items:
        raise ValueError("IRT step_count must be within the configured item limits")
    if step_count != len(asked_ids) + 1:
        raise ValueError("IRT step_count must match the answered item count")
    if not math.isfinite(se_threshold) or se_threshold <= 0:
        raise ValueError("IRT standard-error threshold must be positive and finite")
    if len(set(asked_ids)) != len(asked_ids) or any(asked_id not in item_by_id for asked_id in asked_ids):
        raise ValueError("asked_ids must contain unique known item IDs")
    if item_id in asked_ids:
        raise ValueError("The current IRT item has already been answered")
    if response_history is not None:
        if len(response_history) != len(asked_ids):
            raise ValueError("response_history must match the answered item count")
        if any(type(response) is not int or not 0 <= response <= 4 for response in response_history):
            raise ValueError("response_history values must be integers from 0 to 4")

    item = item_by_id[item_id]
    response_fraction = response_0_to_4 / 4.0
    probability = _sigmoid(item["a"] * (theta - item["b"]))
    information = fisher_information(theta, item["a"], item["b"])
    prior_precision = 1.0 / (se ** 2)
    score = item["a"] * (response_fraction - probability)
    theta_delta = score / (prior_precision + information)
    new_theta = round(max(-2.5, min(2.5, theta + theta_delta)), 3)
    new_se = round(1.0 / math.sqrt(prior_precision + information), 3)

    updated_asked = asked_ids + [item_id]
    if step_count >= max_items or len(updated_asked) >= max_items:
        should_stop = True
        stop_reason = "max_items_reached"
    elif step_count >= min_items and new_se <= se_threshold:
        should_stop = True
        stop_reason = "precision_converged"
    elif (
        step_count >= min_items
        and response_history is not None
        and _has_stable_extreme_pattern(
            item_by_id, asked_ids, response_history, item_id, response_0_to_4
        )
    ):
        should_stop = True
        stop_reason = "response_pattern_stable"
    else:
        should_stop = False
        stop_reason = "continue"

    next_item = None if should_stop else select_next_item(new_theta, updated_asked, note_text)
    saved_pct = round(((max_items - step_count) / max_items) * 100)

    return {
        "theta": new_theta,
        "se": new_se,
        "step_count": step_count,
        "asked_ids": updated_asked,
        "should_stop": should_stop,
        "stop_reason": stop_reason,
        "saved_questions_pct": max(0, saved_pct),
        "next_item": next_item,
    }
