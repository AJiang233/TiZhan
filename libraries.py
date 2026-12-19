"""Capabilities shared by the settings validator and the isolated worker."""
import math
import cmath
import re

EXPORTS = {
    "math": " ".join(n for n in dir(math) if not n.startswith("_")),
    "cmath": " ".join(n for n in dir(cmath) if not n.startswith("_")),
    "statistics": "mean fmean geometric_mean harmonic_mean median median_low median_high mode multimode quantiles stdev pstdev variance pvariance covariance correlation linear_regression",
    "decimal": "Decimal",
    "fractions": "Fraction",
    "itertools": "combinations permutations combinations_with_replacement product accumulate chain islice",
    "numpy": "array asarray arange linspace zeros ones eye identity reshape transpose concatenate stack vstack hstack dot matmul cross inner outer trace diag sum mean median prod min max std var abs diff sqrt exp log log10 log2 sin cos tan arcsin arccos arctan floor ceil round pi e inf nan percentile quantile unique sort where argmin argmax allclose polyfit polyval roots",
    "numpy.linalg": "det inv solve eig eigvals eigh svd norm matrix_rank lstsq pinv qr cholesky",
    "scipy.special": "gamma gammaln beta erf erfc factorial comb perm binom expit logit ndtr ndtri jv",
    "scipy.integrate": "quad dblquad simpson trapezoid",
    "scipy.optimize": "brentq bisect newton fsolve",
    "scipy.linalg": "det inv solve eig eigvals norm svd",
    "scipy.stats": "ttest_1samp ttest_ind ttest_rel pearsonr spearmanr linregress chisquare chi2_contingency",
    **{"scipy.stats."+d: "cdf sf ppf isf mean var std " + ("pmf" if d in ("binom", "poisson") else "pdf")
       for d in ("norm", "t", "chi2", "f", "binom", "poisson", "expon", "uniform")},
}


def expand(text):
    allowed = {}
    for name in re.split(r"[,，\s]+", text.strip()):
        if not name:
            continue
        matches = [p for p in EXPORTS if p == name or p.startswith(name + ".")]
        if matches:
            for p in matches:
                allowed[p] = set(EXPORTS[p].split())
        else:
            path, _, member = name.rpartition(".")
            if member not in EXPORTS.get(path, "").split():
                raise ValueError("不支持的白名单项：" + name[:100])
            allowed.setdefault(path, set()).add(member)
    return allowed
