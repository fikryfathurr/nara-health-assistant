from typing import Dict, List


def predict_risk_scores(
    sleep_hours: float,
    focus_hours: float,
    micro_breaks: int,
    task_load: int,
    irt_theta: float,
    distress_delta: float = 0.0,
) -> Dict:
    theta_norm = ((irt_theta + 2.5) / 5.0) * 100.0
    sleep_pen = max(0.0, (7.5 - sleep_hours) * 6.2)
    focus_pen = max(0.0, (focus_hours - 7.0) * 3.5)
    break_pen = max(0.0, (4 - micro_breaks) * 2.4)
    load_pen = (task_load - 1) * 4.0

    burnout = int(round(max(10, min(96, 0.45 * theta_norm + sleep_pen + focus_pen + break_pen + load_pen + distress_delta))))
    depression = int(round(max(10, min(95, 0.52 * theta_norm + sleep_pen * 0.65 + (task_load - 1) * 2.8 + distress_delta * 1.1))))
    cognitive = int(round(max(12, min(96, 0.48 * theta_norm + focus_pen * 1.15 + sleep_pen * 0.75 + break_pen * 1.1 + distress_delta * 0.7))))

    # 5 faktor inti SHAP (tanpa keyword catatan)
    factors = [
        {"key": "sleep", "label_id": f"Durasi Tidur ({sleep_hours:.1f} jam)", "label_en": f"Sleep Duration ({sleep_hours:.1f} hrs)", "impact": round(max(1.5, (8.0 - sleep_hours) * 5.8), 1)},
        {"key": "theta", "label_id": f"Skor Laten IRT (θ = {irt_theta:+.2f})", "label_en": f"IRT Latent Score (θ = {irt_theta:+.2f})", "impact": round(max(2.0, (irt_theta + 2.5) * 4.2), 1)},
        {"key": "focus", "label_id": f"Kerja Fokus ({focus_hours:.1f} jam)", "label_en": f"Focus Hours ({focus_hours:.1f} hrs)", "impact": round(max(1.5, (focus_hours - 6.0) * 3.2), 1)},
        {"key": "load", "label_id": f"Beban Tugas ({task_load}/5)", "label_en": f"Task Load ({task_load}/5)", "impact": round(max(1.0, (task_load - 1) * 3.6), 1)},
        {"key": "breaks", "label_id": f"Jeda Mikro ({micro_breaks}x)", "label_en": f"Micro-Breaks ({micro_breaks}x)", "impact": round(max(1.0, (5 - micro_breaks) * 2.3), 1)},
    ]
    factors.sort(key=lambda x: x["impact"], reverse=True)

    return {
        "burnout": burnout,
        "depression": depression,
        "cognitive": cognitive,
        "shap_factors": factors,
    }


def generate_counterfactuals(
    current_burnout: int,
    sleep_hours: float,
    focus_hours: float,
    micro_breaks: int,
    task_load: int,
    target_pct: int | None = None,
) -> Dict:
    presets = [
        {
            "id": "balanced",
            "title_id": "Seimbang",
            "title_en": "Balanced",
            "sleep": round(max(sleep_hours, 7.5), 1),
            "focus": round(min(focus_hours, 7.5), 1),
            "breaks": max(micro_breaks, 5),
            "load": min(task_load, 3),
        },
        {
            "id": "recovery",
            "title_id": "Pemulihan Cepat",
            "title_en": "Deep Recovery",
            "sleep": round(max(sleep_hours, 8.5), 1),
            "focus": round(min(focus_hours, 6.5), 1),
            "breaks": max(micro_breaks, 6),
            "load": min(task_load, 2),
        },
        {
            "id": "minimal",
            "title_id": "Perubahan Minimal",
            "title_en": "Minimal Shift",
            "sleep": round(min(9.0, sleep_hours + 1.0), 1),
            "focus": round(max(1.0, focus_hours - 0.5), 1),
            "breaks": min(8, micro_breaks + 2),
            "load": task_load,
        },
    ]

    for p in presets:
        gain = max(0.0, (p["sleep"] - sleep_hours) * 5.5) + max(0.0, (focus_hours - p["focus"]) * 3.0) + max(0.0, (p["breaks"] - micro_breaks) * 2.5)
        p["projected_burnout"] = int(max(15, current_burnout - round(min(48, gain))))

    inverse_plan = None
    if target_pct is not None:
        needed_drop = max(0, current_burnout - target_pct)
        rec_sleep = round(min(9.0, max(sleep_hours, sleep_hours + needed_drop * 0.05)), 1)
        rec_breaks = int(min(8, max(micro_breaks, micro_breaks + round(needed_drop * 0.12))))
        rec_focus = round(max(4.0, min(focus_hours, focus_hours - needed_drop * 0.04)), 1)
        inverse_plan = {
            "target_burnout": target_pct,
            "recommended_sleep": rec_sleep,
            "recommended_focus": rec_focus,
            "recommended_breaks": rec_breaks,
        }

    return {"presets": presets, "inverse_plan": inverse_plan}


def closed_loop_chat_step(
    message: str,
    nickname: str,
    lang: str,
    sleep_hours: float,
    current_burnout: int,
    current_depression: int,
    current_cognitive: int,
    current_theta: float,
) -> Dict:
    low = message.lower()
    distress_terms = ["capek", "lelah", "burnout", "stres", "stress", "pusing", "lembur", "susah tidur", "insomnia", "cemas", "sedih", "kewalahan", "overwhelmed", "tired"]
    positive_terms = ["lega", "membaik", "tenang", "relieved", "better", "calm", "rested", "tidur nyenyak"]

    if any(t in low for t in distress_terms):
        delta = 4.0
        new_theta = round(min(2.5, current_theta + 0.18), 3)
        if lang == "en":
            validation = f"It makes complete sense that you're feeling drained and overwhelmed right now, {nickname}. Carrying heavy demands with limited recovery takes a real toll on your mind and body."
            solution = f"Let's take a gentle step: step away from your screen for 10 minutes, breathe slowly, and aim for around {min(8.5, sleep_hours + 1.5):.1f} hours of sleep tonight so your cognitive energy can recover."
        else:
            validation = f"Wajar banget kamu merasa kelelahan dan tertekan seperti itu, {nickname}. Saat beban dan waktu istirahat tidak seimbang, tubuh serta pikiran memang memberi sinyal lelah—kamu nggak perlu menyalahkan diri sendiri."
            solution = f"Kita mulai dari langkah ringan: jauhi layar sejenak selama 10 menit, tarik napas perlahan, dan upayakan target tidur sekitar {min(8.5, sleep_hours + 1.5):.1f} jam malam ini agar pemulihanmu lebih optimal."
    elif any(t in low for t in positive_terms):
        delta = -4.5
        new_theta = round(max(-2.5, current_theta - 0.20), 3)
        if lang == "en":
            validation = f"I'm really glad to hear that, {nickname}! Noticing positive shifts and giving yourself space to breathe matters a lot."
            solution = "Keep up your short micro-breaks between tasks today so your focus stays steady without sudden dips."
        else:
            validation = f"Senang banget dengarnya, {nickname}! Menyadari perkembangan positif dan memberi ruang buat diri sendiri bernapas itu langkah yang sangat baik."
            solution = "Pertahankan jeda istirahat singkat di sela aktivitas hari ini supaya fokus dan energi mentalmu tetap stabil."
    else:
        delta = 1.2
        new_theta = round(min(2.5, current_theta + 0.06), 3)
        if lang == "en":
            validation = f"Thank you for sharing what's on your mind today, {nickname}. Putting your thoughts into words is a helpful first step."
            solution = "Try breaking your next task into one small 20-minute block, followed by a brief pause away from your screen."
        else:
            validation = f"Terima kasih sudah bercerita dan menuangkan apa yang kamu rasakan hari ini, {nickname}."
            solution = "Coba pilih satu langkah paling kecil untuk dikerjakan dalam 20 menit ke depan, lalu beri jeda singkat setelahnya."

    scores = predict_risk_scores(
        sleep_hours=sleep_hours,
        focus_hours=8.0,
        micro_breaks=3,
        task_load=3,
        irt_theta=new_theta,
        distress_delta=delta + (current_burnout - 50) * 0.25,
    )

    return {
        "validation": validation,
        "solution": solution,
        "reply": f"{validation}\n\n{solution}",
        "theta": new_theta,
        "burnout": scores["burnout"],
        "depression": scores["depression"],
        "cognitive": scores["cognitive"],
    }
