import numpy as np
import matplotlib.pyplot as plt
import scipy.stats as stats
from loguru import logger

# 1. Load data and convert Bytes to GB (decimal: 10^9; use 1024**3 for GiB)
with open("sizes.txt", "r") as f:
    sizes_bytes = np.array([float(line.strip().split()[0]) for line in f if line.strip()])

sizes_gb = sizes_bytes / 1e9

# 2. Empirical Statistics Calculations
n = len(sizes_gb)
mean_gb = np.mean(sizes_gb)
std_gb = np.std(sizes_gb, ddof=1)
median_gb = np.median(sizes_gb)
iqr_gb = np.percentile(sizes_gb, 75) - np.percentile(sizes_gb, 25)
skewness = stats.skew(sizes_gb)

logger.info(f"--- Empirical Calculations (n = {n}) ---")
logger.info(f"Mean:     {mean_gb:.4f} GB")
logger.info(f"Std Dev:  {std_gb:.4f} GB")
logger.info(f"Median:   {median_gb:.4f} GB")
logger.info(f"IQR:      {iqr_gb:.4f} GB")
logger.info(f"Skewness: {skewness:.4f} (0 = symmetric, >0 = right-skewed)")

# 3. Fit Candidate Probability Distributions & Run K-S Test
candidates = {
    "Normal": stats.norm,
    "Log-Normal": stats.lognorm,
    "Gamma": stats.gamma,
    "Weibull": stats.weibull_min
}

results = []
for name, dist in candidates.items():
    # Fit parameters via Maximum Likelihood Estimation (MLE)
    params = dist.fit(sizes_gb)
    # Kolmogorov-Smirnov test (lower D-statistic & higher p-value = better fit)
    ks_stat, p_val = stats.kstest(sizes_gb, dist.name, args=params)
    results.append((ks_stat, p_val, name, dist, params))

# Sort by best fit (lowest K-S statistic)
results.sort(key=lambda x: x[0])

logger.info("--- Distribution Fit Results (Ranked Best to Worst) ---")
for ks_stat, p_val, name, _, params in results:
    param_str = ", ".join([f"{p:.4f}" for p in params])
    logger.info(f"{name:<12} | KS Stat: {ks_stat:.4f} | p-value: {p_val:.4f} | Params: ({param_str})")

best_ks, best_p, best_name, best_dist, best_params = results[0]
logger.info(f"-> Best Theoretical Match: {best_name} Distribution")

# 4. Plot the Probability Density Function (PDF)
plt.figure(figsize=(10, 6))

# Normalized histogram (density=True ensures area under bars = 1)
plt.hist(sizes_gb, bins="auto", density=True, alpha=0.45, color="#4C72B0", edgecolor="black", label="Empirical Data (Histogram)")

# Smooth X-axis grid for theoretical curves
x = np.linspace(max(0, sizes_gb.min() * 0.8), sizes_gb.max() * 1.1, 500)

# Plot top 2 fitted distributions + Empirical KDE
kde = stats.gaussian_kde(sizes_gb)
plt.plot(x, kde(x), color="black", linestyle="--", linewidth=1.8, label="Empirical KDE (Smoothed)")

colors = ["#D55E00", "#009E73"]
for i in range(2):
    _, _, name, dist, params = results[i]
    pdf = dist.pdf(x, *params)
    plt.plot(x, pdf, color=colors[i], linewidth=2.2, label=f"Fitted {name} PDF")

plt.axvline(mean_gb, color="red", linestyle=":", linewidth=1.5, label=f"Mean ({mean_gb:.2f} GB)")
plt.axvline(median_gb, color="purple", linestyle="-.", linewidth=1.5, label=f"Median ({median_gb:.2f} GB)")

plt.title(f"File Size Probability Distribution (Best Fit: {best_name})", fontsize=13)
plt.xlabel("File Size (GB)", fontsize=11)
plt.ylabel("Probability Density", fontsize=11)
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.savefig("size_distribution.png", dpi=300)
plt.show()

