"""그림 1: 자동화 프레임워크 시스템 구성 다이어그램 — Pretendard 한글 라벨."""
from __future__ import annotations
from pathlib import Path

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib import font_manager, rcParams


PRETENDARD_REG = Path(
    "/mnt/c/Users/ryudo/AppData/Local/Microsoft/Windows/Fonts/Pretendard-Regular.otf"
)
PRETENDARD_BOLD = Path(
    "/mnt/c/Users/ryudo/AppData/Local/Microsoft/Windows/Fonts/Pretendard-Bold.otf"
)
OUTPUT = Path(
    "/mnt/c/Users/ryudo/OneDrive/Desktop/Folders/TestBuilding-Revit_OpenStudio_test"
    "/figures/system_architecture.png"
)


def register_pretendard() -> None:
    for path in (PRETENDARD_REG, PRETENDARD_BOLD):
        if path.exists():
            font_manager.fontManager.addfont(str(path))
    rcParams["font.family"] = "Pretendard"
    rcParams["axes.unicode_minus"] = False


def draw() -> None:
    register_pretendard()
    fig, ax = plt.subplots(figsize=(11, 5.2))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 50)
    ax.axis("off")

    # ── Layer 1: Skill orchestration ─────────────────────────────
    skill_box = mpatches.FancyBboxPatch(
        (8, 41), 84, 6,
        boxstyle="round,pad=0.4",
        edgecolor="#d97706", facecolor="#fef3c7", linewidth=2,
    )
    ax.add_patch(skill_box)
    ax.text(50, 44.7, "Skill 오케스트레이션 계층",
            ha="center", va="center", fontsize=12, fontweight="bold", color="#92400e")
    ax.text(50, 42.4, "(단계별 진입점 · 에이전트 위임 · 후속 단계 안내)",
            ha="center", va="center", fontsize=9, color="#92400e", style="italic")

    # ── Layer 2: 5 specialized agents ─────────────────────────────
    agents = [
        ("BIM-\ngenerator",     "Step 1", "#3b82f6"),
        ("JSON-\nparser",       "Step 2", "#10b981"),
        ("OpenStudio-\ngenerator", "Step 3·4", "#8b5cf6"),
        ("Simul-\nagent",       "Step 5", "#ef4444"),
        ("Analysis-\nagent",    "Step 6", "#f59e0b"),
    ]
    margin = 10
    n = len(agents)
    box_w = 13
    spacing = (100 - 2 * margin - box_w * n) / (n - 1)
    agent_y, agent_h = 23, 8
    agent_xc: list[float] = []
    for i, (name, step, color) in enumerate(agents):
        x = margin + i * (box_w + spacing)
        cx = x + box_w / 2
        agent_xc.append(cx)
        box = mpatches.FancyBboxPatch(
            (x, agent_y), box_w, agent_h,
            boxstyle="round,pad=0.3",
            edgecolor=color, facecolor="white", linewidth=2.2,
        )
        ax.add_patch(box)
        ax.text(cx, agent_y + agent_h - 2, name,
                ha="center", va="center", fontsize=10, fontweight="bold", color=color)
        ax.text(cx, agent_y + 1.5, step,
                ha="center", va="center", fontsize=8.5, color=color, style="italic")

    # dispatch arrows (Skill → Agent, dashed)
    for cx in agent_xc:
        ax.annotate(
            "", xy=(cx, agent_y + agent_h + 0.3), xytext=(cx, 41 - 0.2),
            arrowprops=dict(arrowstyle="->", color="#d97706", linestyle="--", lw=1.4),
        )

    # ── Layer 3: Artifact chain ──────────────────────────────────
    artifacts = [
        "자연어\n시나리오",
        "bim_log\n.json",
        "contexts_delta\n.json",
        "통합 TTL\n+ OSM",
        "통합 TTL\n(시뮬 결과)",
        "SPARQL\n응답",
    ]
    n_art = len(artifacts)
    art_box_w = 11
    art_spacing = (100 - 2 * margin - art_box_w * n_art) / (n_art - 1)
    art_y, art_h = 7, 5
    art_xc: list[float] = []
    for i, label in enumerate(artifacts):
        x = margin + i * (art_box_w + art_spacing)
        cx = x + art_box_w / 2
        art_xc.append(cx)
        box = mpatches.FancyBboxPatch(
            (x, art_y), art_box_w, art_h,
            boxstyle="round,pad=0.2",
            edgecolor="#6b7280", facecolor="#f3f4f6", linewidth=1,
        )
        ax.add_patch(box)
        ax.text(cx, art_y + art_h / 2, label,
                ha="center", va="center", fontsize=7.5, color="#374151")

    # horizontal flow arrows between artifacts
    for i in range(n_art - 1):
        ax.annotate(
            "",
            xy=(art_xc[i + 1] - art_box_w / 2 - 0.1, art_y + art_h / 2),
            xytext=(art_xc[i] + art_box_w / 2 + 0.1, art_y + art_h / 2),
            arrowprops=dict(arrowstyle="->", color="#6b7280", lw=1.3),
        )

    # diagonal arrows: each agent → artifact it produces (i.e. art[i+1])
    for i, cx in enumerate(agent_xc):
        target_x = art_xc[i + 1]
        ax.annotate(
            "",
            xy=(target_x, art_y + art_h + 0.2),
            xytext=(cx, agent_y - 0.2),
            arrowprops=dict(
                arrowstyle="->", color="#374151", lw=1.3,
                connectionstyle="arc3,rad=0.05",
            ),
        )

    # ── Layer labels (left-side rotated) ─────────────────────────
    ax.text(4.5, 44, "Coordinator",
            rotation=90, ha="center", va="center",
            fontsize=8, color="#92400e", style="italic")
    ax.text(4.5, 27, "Executor",
            rotation=90, ha="center", va="center",
            fontsize=8, color="#374151", style="italic")
    ax.text(4.5, 9.5, "Artifact",
            rotation=90, ha="center", va="center",
            fontsize=8, color="#6b7280", style="italic")

    # ── Bottom note ───────────────────────────────────────────────
    ax.text(50, 1.8,
            "에이전트 간 통신: 파일 기반 (artifact 파일을 매개로)",
            ha="center", va="center", fontsize=9, color="#374151", style="italic")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUTPUT, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"saved: {OUTPUT}")


if __name__ == "__main__":
    draw()
