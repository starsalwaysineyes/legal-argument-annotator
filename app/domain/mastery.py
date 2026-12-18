"""个人掌握度滑动窗口计算（Mastery.Calc / Mastery.Insufficient / Mastery.Level）。"""
from __future__ import annotations

from app.domain.model import MasteryResult


def compute_mastery(
    recent_matches_desc: list[bool],
    total_cnt: int,
    window_size: int = 10,
    min_samples: int = 3,
) -> MasteryResult:
    """recent_matches_desc 按 (evaluated_at DESC, item_no DESC) 排列，True 表示标对。"""
    window = recent_matches_desc[:window_size]
    w_cnt = len(window)
    w_ok = sum(1 for x in window if x)
    if w_cnt < min_samples:
        return MasteryResult(
            window_cnt=w_cnt,
            window_correct_cnt=w_ok,
            total_cnt=total_cnt,
            master_rate=None,
            level="INSUFFICIENT",
        )
    rate = round(100.0 * w_ok / w_cnt, 2)
    if rate >= 80.0:
        level = "MASTERED"
    elif rate >= 50.0:
        level = "FAIR"
    else:
        level = "WEAK"
    return MasteryResult(
        window_cnt=w_cnt,
        window_correct_cnt=w_ok,
        total_cnt=total_cnt,
        master_rate=rate,
        level=level,
    )
