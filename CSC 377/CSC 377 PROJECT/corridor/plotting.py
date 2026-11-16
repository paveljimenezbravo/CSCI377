"""
Charts for the report and the presentation (saved as PNG files).

One consistent look: a light surface, hairline grids, 2 px lines, colours in a
fixed order (blue, orange, aqua, yellow - a colour-blind-safe set), a legend
whenever a chart has two or more series, and text in neutral greys.
Two different measures never share one chart's y-axis; they get separate panels.
"""
import matplotlib

matplotlib.use("Agg")            # write image files, never open windows
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np               # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100")   # fixed order, never cycled

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "font.family": "sans-serif",
    "font.sans-serif": ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "semibold",
    "axes.titlecolor": INK, "axes.titlelocation": "left", "axes.titlepad": 10,
    "axes.edgecolor": AXIS, "axes.linewidth": 1, "axes.labelcolor": INK_2,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "grid.linestyle": "-",
    "axes.axisbelow": True,
    "xtick.color": AXIS, "ytick.color": AXIS, "xtick.labelcolor": MUTED, "ytick.labelcolor": MUTED,
    "legend.frameon": False, "legend.fontsize": 9, "legend.labelcolor": INK_2,
    "legend.handlelength": 3.2,   # long enough that solid lines don't look dashed around markers
    "lines.linewidth": 2, "lines.solid_capstyle": "round", "lines.solid_joinstyle": "round",
    "savefig.dpi": 150, "savefig.bbox": "tight",
})

_HOUR_TICKS = [0, 3, 6, 9, 12, 15, 18, 21]
_HOUR_LABELS = ["12a", "3a", "6a", "9a", "12p", "3p", "6p", "9p"]
_SIZE_LABEL = {10**3: "1K", 10**4: "10K", 10**5: "100K", 10**6: "1M"}
_BIG_O = {
    "O(1)": lambda n: np.ones_like(n, dtype=float),
    "O(log n)": lambda n: np.log2(n),
    "O(n)": lambda n: n.astype(float),
    "O(n log n)": lambda n: n * np.log2(n),
}
_MARKER = dict(marker="o", markersize=6, markeredgecolor=SURFACE, markeredgewidth=1.5)


def _thousands(value, _pos):
    return f"{value / 1000:g}K" if value >= 10_000 else f"{value:,.0f}"


def _headline(fig, title, subtitle):
    fig.text(0.0, 1.06, title, fontsize=13, fontweight="semibold", color=INK, ha="left")
    fig.text(0.0, 1.01, subtitle, fontsize=10, color=INK_2, ha="left")


def _save(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return path


def _hour_axis(ax):
    ax.set_xticks(_HOUR_TICKS, _HOUR_LABELS)
    ax.set_xlim(-0.5, 23.5)


def _size_axis(ax, sizes):
    ax.set_xscale("log")
    ax.set_xticks(sizes, [_SIZE_LABEL.get(s, f"{s:,}") for s in sizes])
    ax.minorticks_off()


def _reference(n, y, big_o):
    """Theoretical curve c * f(n), with c fitted to the measurements in log space."""
    f = _BIG_O[big_o]
    c = np.exp(np.mean(np.log(y) - np.log(f(n))))
    return c * f(n)


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------
def plot_dataset_validation(comparison, path):
    """Real hourly counts (line) vs Monte Carlo arrivals (dots), avenue and cross street."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8), sharey=False)
    panels = [("real_main", "sim_main", "Avenue entrance (3rd Ave northbound)"),
              ("real_cross", "sim_cross", "One cross street")]
    for ax, (real_col, sim_col, title) in zip(axes, panels):
        ax.plot(comparison["hour"], comparison[real_col], color=SERIES[0],
                label="Real NYC DOT counts")
        ax.plot(comparison["hour"], comparison[sim_col], linestyle="none", color=SERIES[1],
                label="Monte Carlo vehicles", **_MARKER)
        ax.set_title(title)
        ax.set_ylabel("vehicles per hour")
        ax.set_ylim(0, None)
        ax.yaxis.set_major_formatter(FuncFormatter(_thousands))
        _hour_axis(ax)
    axes[0].legend(loc="upper left")
    _headline(fig, "The Monte Carlo arrivals follow the real hourly counts",
              "Average weekday vehicles per hour at one entry point")
    fig.tight_layout()
    return _save(fig, path)


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------
def plot_wait_by_hour(wait_by_hour, path, title_suffix=""):
    """Average wait per vehicle by arrival hour, one line per controller."""
    fig, ax = plt.subplots(figsize=(10, 4.2))
    for i, (name, group) in enumerate(wait_by_hour.groupby("controller", sort=False)):
        ax.plot(group["hour"], group["avg_wait_s"], color=SERIES[i % len(SERIES)], label=name)
    ax.set_ylabel("average wait per vehicle (s)")
    ax.set_ylim(0, None)
    _hour_axis(ax)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncols=4)   # above the plot, off the data
    _headline(fig, "Average wait through the corridor, by hour of arrival",
              f"Total time stopped at red lights per vehicle{title_suffix}")
    fig.tight_layout()
    return _save(fig, path)


def plot_controller_comparison(summary, path):
    """Small multiples: one row per scenario, columns = average wait and throughput."""
    scenarios = list(dict.fromkeys(summary["scenario"]))
    metrics = [("avg_wait_s", "Average wait per vehicle (s)", "{:.1f}"),
               ("throughput_vph", "Throughput (vehicles per hour)", "{:,.0f}")]
    fig, axes = plt.subplots(len(scenarios), 2, figsize=(11, 2.3 * len(scenarios) + 0.6),
                             squeeze=False)
    for r, scenario in enumerate(scenarios):
        rows = summary[summary["scenario"] == scenario]
        names = list(rows["controller"])[::-1]                   # first controller on top
        for c, (col, label, fmt) in enumerate(metrics):
            ax = axes[r][c]
            values = list(rows[col])[::-1]
            ax.barh(names, values, height=0.5, color=SERIES[0])
            for y, value in enumerate(values):
                ax.text(value, y, "  " + fmt.format(value), va="center", ha="left",
                        fontsize=9, color=INK_2)
            ax.set_xlim(0, max(values) * 1.22 if max(values) > 0 else 1)
            ax.xaxis.set_major_formatter(FuncFormatter(_thousands))
            ax.grid(axis="y", visible=False)
            ax.tick_params(axis="y", labelcolor=INK_2, length=0)
            ax.set_title(f"{scenario}: {label[0].lower() + label[1:]}", fontsize=10)
            if c == 1:
                ax.set_yticklabels([])
    _headline(fig, "Adaptive control vs the fixed-timing baseline",
              "Lower wait is better; higher throughput is better")
    fig.tight_layout()
    return _save(fig, path)


# ---------------------------------------------------------------------------
# Benchmarks
# ---------------------------------------------------------------------------
def plot_sort_benchmark(results, path):
    """Sort time vs n on log-log axes, one panel per input order, with an n log n guide."""
    data = results[results["operation"] == "sort"]
    orders = list(dict.fromkeys(data["order"]))
    fig, axes = plt.subplots(1, len(orders), figsize=(4 * len(orders), 3.8), sharey=True,
                             squeeze=False)
    for ax, order in zip(axes[0], orders):
        subset = data[data["order"] == order]
        for i, (name, group) in enumerate(subset.groupby("structure", sort=False)):
            group = group.sort_values("n")
            ax.plot(group["n"], group["median"], color=SERIES[i], label=name, **_MARKER)
            if i == 0:                                       # one n log n guide, fitted to HeapSort
                n = group["n"].to_numpy()
                ax.plot(n, _reference(n, group["median"].to_numpy(), "O(n log n)"),
                        color=MUTED, linewidth=1, linestyle=(0, (4, 3)), label="n log n guide")
        ax.set_yscale("log")
        _size_axis(ax, sorted(subset["n"].unique()))
        ax.set_title(f"{order.capitalize()} input")
        ax.set_xlabel("records sorted (n)")
    axes[0][0].set_ylabel("median time (ms)")
    axes[0][0].legend(loc="upper left")
    _headline(fig, "HeapSort vs QuickSort vs Timsort",
              "Median of the trials; dashed guide = theoretical n log n growth")
    fig.tight_layout()
    return _save(fig, path)


def plot_per_operation(results, path, order="random"):
    """Per-operation cost vs n for insert / delete / search, with fitted Big-O guides."""
    data = results[(results["operation"] != "sort") & (results["order"] == order)]
    operations = list(dict.fromkeys(data["operation"]))
    fig, axes = plt.subplots(1, len(operations), figsize=(4.2 * len(operations), 3.9),
                             squeeze=False)
    for ax, operation in zip(axes[0], operations):
        subset = data[data["operation"] == operation]
        for i, (name, group) in enumerate(subset.groupby("structure", sort=False)):
            group = group.sort_values("n")
            n = group["n"].to_numpy()
            y = group["median"].to_numpy()
            big_o = group["big_o"].iloc[0]
            ax.plot(n, y, color=SERIES[i], label=f"{name}  {big_o}", **_MARKER)
            ax.plot(n, _reference(n, y, big_o), color=SERIES[i], linewidth=1,
                    linestyle=(0, (4, 3)), alpha=0.7)
        ax.set_yscale("log")
        _size_axis(ax, sorted(subset["n"].unique()))
        ax.set_title(operation.capitalize())
        ax.set_xlabel("items already in the structure (n)")
        ax.legend(loc="upper left")
    axes[0][0].set_ylabel("median time per operation (ns)")
    _headline(fig, "Cost of one operation as the structure grows",
              "Solid = measured median; dashed = the Big-O curve fitted to it")
    fig.tight_layout()
    return _save(fig, path)
