"""4-시나리오 월별 전력·가스 라인플롯 (Figure 4) — Pretendard 한글 라벨."""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager, rcParams


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
CSV_PATH = PROJECT_DIR / "results" / "scenario_matrix_monthly.csv"
OUTPUT_PATH = PROJECT_DIR / "figures" / "scenario_monthly.png"

MALGUN_REG = Path("/mnt/c/Windows/Fonts/malgun.ttf")
MALGUN_BOLD = Path("/mnt/c/Windows/Fonts/malgunbd.ttf")

MONTHS = ["1월", "2월", "3월", "4월", "5월", "6월",
          "7월", "8월", "9월", "10월", "11월", "12월"]

SCENARIO_STYLE = {
    "baseline_no_context": {"color": "#4d4d4d", "marker": "o", "linestyle": "-", "label": "기본 모델"},
    "manual_context_geometry": {"color": "#ff7f0e", "marker": "^", "linestyle": "--", "label": "수동 실무형 모델"},
    "framework_context_enriched": {"color": "#d62728", "marker": "x", "linestyle": ":", "label": "제안된 프레임워크 모델"},
}


def register_malgun() -> str:
    """Register Malgun Gothic font and return its family name."""
    for path in (MALGUN_REG, MALGUN_BOLD):
        if path.exists():
            font_manager.fontManager.addfont(str(path))
    family = "Malgun Gothic"
    rcParams["font.family"] = family
    rcParams["axes.unicode_minus"] = False
    return family


def load_monthly() -> dict:
    """Return {scenario: {fuel: [12 monthly values]}} ordered by Jan–Dec."""
    data: dict[str, dict[str, list[float]]] = {}
    rows = list(csv.DictReader(CSV_PATH.open(encoding="utf-8")))
    month_order = {name: idx for idx, name in enumerate(
        ["January", "February", "March", "April", "May", "June",
         "July", "August", "September", "October", "November", "December"])}
    for scenario in SCENARIO_STYLE:
        data[scenario] = {"electricity_kwh": [0.0] * 12, "gas_nm3": [0.0] * 12}
    for row in rows:
        month = row["month"]
        fuel = row["fuel"]
        idx = month_order.get(month)
        if idx is None or fuel not in {"electricity_kwh", "gas_nm3"}:
            continue
        for scenario in SCENARIO_STYLE:
            value = row.get(scenario, "").replace(",", "").strip()
            if value and value != "—" and value != "(not run)":
                data[scenario][fuel][idx] = float(value)
    return data


def plot(data: dict, output_path: Path) -> None:
    register_malgun()
    rcParams["axes.labelsize"] = 10
    rcParams["axes.titlesize"] = 11
    rcParams["legend.fontsize"] = 8
    rcParams["xtick.labelsize"] = 9
    rcParams["ytick.labelsize"] = 9

    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4), constrained_layout=True)

    # (a) 월별 전력
    ax = axes[0]
    for scenario, style in SCENARIO_STYLE.items():
        ax.plot(MONTHS, [v / 1000 for v in data[scenario]["electricity_kwh"]],
                color=style["color"], marker=style["marker"],
                linestyle=style["linestyle"], linewidth=1.6,
                markersize=5, label=style["label"])
    ax.set_title("(i) 월별 전력 사용량")
    ax.set_xlabel("월")
    ax.set_ylabel("전력 사용량 (MWh)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper right", framealpha=0.9)

    # (b) 월별 가스
    ax = axes[1]
    for scenario, style in SCENARIO_STYLE.items():
        ax.plot(MONTHS, data[scenario]["gas_nm3"],
                color=style["color"], marker=style["marker"],
                linestyle=style["linestyle"], linewidth=1.6,
                markersize=5, label=style["label"])
    ax.set_title("(ii) 월별 가스 사용량")
    ax.set_xlabel("월")
    ax.set_ylabel("가스 사용량 (Nm³)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper right", framealpha=0.9)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"saved: {output_path}")


if __name__ == "__main__":
    plot(load_monthly(), OUTPUT_PATH)
