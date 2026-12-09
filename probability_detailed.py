import re
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import scipy.stats as stats
from loguru import logger

# ==============================================================================
# 1. PARSE METADATA & GROUP FILES
# ==============================================================================
records = []
line_pattern = re.compile(
    r"^(\d+)\s+(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?\s+[+-]\d{4}\s+(.+)$"
)

with open("files_metadata.txt", "r") as f:
    ignored_files = []
    for line in f:
        match = line_pattern.match(line.strip())
        if not match:
            continue
        size_bytes, date_str, filename = match.groups()
        size_gb = float(size_bytes) / 1e9  # Decimal GB (use 1024**3 for GiB)

        # Classify file type and strip extension to recover the unique Simulation ID
        if filename.endswith(".vtk.tar.bz2"):
            file_type = "VTK (*.vtk.tar.bz2)"
            sim_id = filename[: -len(".vtk.tar.bz2")]
        elif filename.endswith(".tar.bz2"):
            file_type = "Base (*.tar.bz2)"
            sim_id = filename[: -len(".tar.bz2")]
        else:
            continue

        # Extract simulation category prefix (strips trailing run IDs, numbers, or hashes)
        # e.g., "q2p1_gendie_run04" -> "q2p1_gendie", "pump_of_centrifugal_12" -> "pump_of_centrifugal"
        category_pattern = re.compile(r"^.+?-([^-]+)-[^-]+$")
        cat_match = category_pattern.match(sim_id)
        if not cat_match:
            ignored_files.append(filename)
            continue
        category = cat_match.group(1)

        if category:
            records.append({
                "sim_id": sim_id,
                "category": category,
                "file_type": file_type,
                "size_gb": size_gb,
                "date": pd.to_datetime(date_str)
            })

df = pd.DataFrame(records)
df["month"] = df["date"].dt.to_period("M")

logger.info(f"Loaded {len(df)} total archive files across {df['month'].nunique()} active months.")

# Pair Base + VTK files into complete Simulation Runs
sim_df = (
    df.groupby("sim_id")
    .agg(
        total_gb=("size_gb", "sum"),
        file_count=("size_gb", "count"),
        date=("date", "max"),
        category=("category", "first")
    )
    .reset_index()
)
sim_df["month"] = sim_df["date"].dt.to_period("M")

paired_count = (sim_df["file_count"] == 2).sum()
logger.info(
    f"Reconstructed {len(sim_df)} unique simulation runs "
    f"({paired_count} complete Base+VTK pairs, {len(sim_df) - paired_count} single-file runs)."
)

# ==============================================================================
# 2. DISTRIBUTION FITTING & ANALYTICAL MOMENT HELPER
# ==============================================================================
CANDIDATES = {
    "Log-Normal": stats.lognorm,
    "Weibull": stats.weibull_min,
    "Gamma": stats.gamma,
    "Normal": stats.norm
}

def fit_best_distribution(data: np.ndarray, group_name: str):
    """Fits candidate distributions via MLE, ranks by K-S statistic, and computes theoretical moments."""
    data = data[data > 0]
    results = []

    for name, dist in CANDIDATES.items():
        # Lock location at 0 for strictly positive physical size distributions
        if name in ["Log-Normal", "Weibull", "Gamma"]:
            params = dist.fit(data, floc=0)
        else:
            params = dist.fit(data)

        ks_stat, p_val = stats.kstest(data, dist.name, args=params)
        mean_theo, var_theo = dist.stats(*params, moments="mv")
        results.append({
            "name": name,
            "dist": dist,
            "params": params,
            "ks": ks_stat,
            "p_val": p_val,
            "theo_mean": float(mean_theo),
            "theo_std": float(np.sqrt(var_theo))
        })

    results.sort(key=lambda x: x["ks"])
    best = results[0]

    logger.info(f"\n=== Group: {group_name} (n = {len(data)}) ===")
    logger.info(
        f"Empirical -> Mean: {np.mean(data):.4f} GB | Median: {np.median(data):.4f} GB | "
        f"Std: {np.std(data, ddof=1):.4f} GB | Skew: {stats.skew(data):.2f}"
    )
    for r in results:
        p_fmt = ", ".join(f"{p:.4f}" for p in r["params"])
        logger.info(f"  {r['name']:<11} | KS: {r['ks']:.4f} | p: {r['p_val']:.4f} | Params: ({p_fmt})")
    logger.info(
        f"-> Selected Model: {best['name']} | Theoretical Mean: {best['theo_mean']:.4f} GB "
        f"(Std: {best['theo_std']:.4f} GB)"
    )
    return best, results

# ==============================================================================
# 3. FIT MODELS FOR: (A) BASE FILES, (B) VTK FILES, (C) COMBINED SIMULATIONS
# ==============================================================================
base_sizes = df[df["file_type"] == "Base (*.tar.bz2)"]["size_gb"].values
vtk_sizes = df[df["file_type"] == "VTK (*.vtk.tar.bz2)"]["size_gb"].values
sim_sizes = sim_df["total_gb"].values

best_base, _ = fit_best_distribution(base_sizes, "Base (*.tar.bz2)")
best_vtk, _ = fit_best_distribution(vtk_sizes, "VTK (*.vtk.tar.bz2)")
best_sim, _ = fit_best_distribution(sim_sizes, "Complete Simulation (Base + VTK)")

# ==============================================================================
# 4. MONTHLY DATA GENERATION FORECAST (COMPOUND POISSON + MONTE CARLO)
# ==============================================================================
# Calculate complete monthly run rate (excluding partial first/last boundary months if >2 months exist)
monthly_counts = sim_df.groupby("month").size().sort_index()
if len(monthly_counts) > 2:
    active_monthly_counts = monthly_counts.iloc[1:-1]
    logger.info(f"\nUsing {len(active_monthly_counts)} full interior months to estimate arrival rate.")
else:
    active_monthly_counts = monthly_counts

lambda_runs = active_monthly_counts.mean()
std_runs = active_monthly_counts.std(ddof=1) if len(active_monthly_counts) > 1 else np.sqrt(lambda_runs)

logger.info(f"\n=== Monthly Throughput & Storage Projection ===")
logger.info(f"Average Simulation Arrival Rate (λ): {lambda_runs:.2f} simulations/month (Std: {std_runs:.2f})")

# Analytical Compound Expectation: E[Monthly GB] = E[N] * E[X]
exp_base_month = lambda_runs * best_base["theo_mean"]
exp_vtk_month = lambda_runs * best_vtk["theo_mean"]
exp_sim_month = lambda_runs * best_sim["theo_mean"]

logger.info(f"Analytical Expected Monthly Data (Base only):      {exp_base_month:.2f} GB/month")
logger.info(f"Analytical Expected Monthly Data (VTK only):       {exp_vtk_month:.2f} GB/month")
logger.info(f"Analytical Expected Monthly Data (Total Combined): {exp_sim_month:.2f} GB/month ({exp_sim_month/1000:.3f} TB/month)")

# Monte Carlo Simulation (100,000 simulated months) to capture tail risk & 95% CI
rng = np.random.default_rng(42)
n_mc = 100_000
simulated_monthly_totals = np.zeros(n_mc)

# Draw monthly simulation counts from Poisson(lambda) and sum N draws from best_sim distribution
monthly_n_draws = rng.poisson(lam=lambda_runs, size=n_mc)
for i, n_runs in enumerate(monthly_n_draws):
    if n_runs > 0:
        simulated_monthly_totals[i] = np.sum(best_sim["dist"].rvs(*best_sim["params"], size=n_runs, random_state=rng))

mc_mean = np.mean(simulated_monthly_totals)
mc_median = np.median(simulated_monthly_totals)
mc_p90 = np.percentile(simulated_monthly_totals, 90)
mc_p95 = np.percentile(simulated_monthly_totals, 95)

logger.info(f"\n--- Monte Carlo Monthly Capacity Forecast (100,000 Simulated Months) ---")
logger.info(f"Expected Mean:    {mc_mean:.2f} GB/month")
logger.info(f"Median (50th %):  {mc_median:.2f} GB/month")
logger.info(f"90th Percentile:  {mc_p90:.2f} GB/month (Safe operational budget)")
logger.info(f"95th Percentile:  {mc_p95:.2f} GB/month (Peak surge capacity)")

# ==============================================================================
# 5. CATEGORY-LEVEL STATISTICAL COMPARISON
# ==============================================================================
logger.info(f"\n=== Simulation Category Breakdown ===")
cat_stats = (
    sim_df.groupby("category")
    .agg(
        runs=("total_gb", "count"),
        mean_gb=("total_gb", "mean"),
        median_gb=("total_gb", "median"),
        std_gb=("total_gb", "std"),
        total_tb=("total_gb", lambda s: s.sum() / 1000.0)
    )
    .sort_values("total_tb", ascending=False)
)

for cat, row in cat_stats.iterrows():
    logger.info(
        f"{cat:<28} | Runs: {int(row['runs']):<4} | Mean: {row['mean_gb']:6.2f} GB | "
        f"Median: {row['median_gb']:6.2f} GB | Total: {row['total_tb']:6.3f} TB"
    )

# Kruskal-Wallis non-parametric test across categories with >= 5 runs
valid_cats = [grp["total_gb"].values for _, grp in sim_df.groupby("category") if len(grp) >= 5]
if len(valid_cats) >= 2:
    kw_stat, kw_p = stats.kruskal(*valid_cats)
    logger.info(
        f"\nKruskal-Wallis Test across {len(valid_cats)} major categories: "
        f"H = {kw_stat:.2f}, p-value = {kw_p:.4e} "
        f"({'Statistically significant difference' if kw_p < 0.05 else 'No significant difference'})"
    )

# ==============================================================================
# 6. GENERATE DIAGNOSTIC VISUALIZATIONS (4-PANEL DASHBOARD)
# ==============================================================================
fig, axes = plt.subplots(2, 2, figsize=(15, 11))

# Panel 1: Base vs VTK Probability Density (Log-Scale X-Axis)
ax = axes[0, 0]
x_grid = np.logspace(-3, 2, 400)
for data, best, color, label in [
    (base_sizes, best_base, "#1f77b4", "Base (*.tar.bz2)"),
    (vtk_sizes, best_vtk, "#ff7f0e", "VTK (*.vtk.tar.bz2)")
]:
    bins = np.logspace(np.log10(max(1e-3, data.min())), np.log10(data.max()), 35)
    ax.hist(data, bins=bins, density=True, alpha=0.3, color=color)
    ax.plot(x_grid, best["dist"].pdf(x_grid, *best["params"]), color=color, lw=2.2,
            label=f"{label} [{best['name']}]")
ax.set_xscale("log")
ax.set_xlim(1e-3, max(base_sizes.max(), vtk_sizes.max()) * 1.2)
ax.set_title("1. Base vs. VTK File Size Distributions (Log Scale)")
ax.set_xlabel("File Size (GB)")
ax.set_ylabel("Probability Density")
ax.legend()


