"""Gaia DR4 epoch radial velocities against time.

Epochs Gaia marks valid are drawn with their errors. Epochs it marks invalid are grey, and only
those inside the valid epochs' range (padded by `plots.gaia_rv_range_pad`), since invalid
epochs of faint stars reach +-1000 km/s (TIC 415768242). Nothing is drawn without a valid epoch.
"""

from __future__ import annotations

import statistics
from pathlib import Path

import matplotlib.pyplot as plt

# Gaia's epoch times are BJD(TCB) - 2455197.5; the plot uses BJD - 2457000, as TESS does.
_GAIA_TO_BTJD = 2455197.5 - 2457000.0


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def plot_epoch_rv(data: dict, label: str, path: Path, pad: float) -> tuple[Path | None, str]:
    epochs = data["epochs"]
    valid = [e for e in epochs if e["valid"]]
    invalid = [e for e in epochs if not e["valid"]]
    if not valid:
        return None, (f"Gaia DR4 has {_plural(len(epochs), 'epoch RV')}, none of them marked "
                      "valid; not plotted.")
    rvs = [e["rv"] for e in valid]
    errors = [e["err"] for e in valid if e["err"] is not None]
    lo, hi = min(rvs), max(rvs)
    margin = pad * ((hi - lo) or max(errors, default=1.0))
    lo, hi = lo - margin, hi + margin
    shown = [e for e in invalid if lo <= e["rv"] <= hi]

    fig, ax = plt.subplots(figsize=(8, 3.2))
    if shown:
        ax.errorbar([e["t"] + _GAIA_TO_BTJD for e in shown], [e["rv"] for e in shown],
                    [e["err"] or 0 for e in shown], fmt="o", ms=3, mfc="none", color="0.6",
                    ecolor="0.75", label="marked invalid by Gaia")
    ax.errorbar([e["t"] + _GAIA_TO_BTJD for e in valid], rvs, [e["err"] or 0 for e in valid],
                fmt="o", ms=3.5, color="C0", label="valid")
    ax.set_ylim(lo, hi)
    ax.set_xlabel("BJD(TCB) − 2457000 (d)")
    ax.set_ylabel("RV (km/s)")
    ax.set_title(f"{label}: Gaia DR4 epoch RVs", fontsize=10)
    if shown:
        ax.legend(fontsize=7, loc="best")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)

    years = (valid[-1]["t"] - valid[0]["t"]) / 365.25
    note = f"{len(valid)} valid Gaia DR4 epoch RV{'' if len(valid) == 1 else 's'}"
    note += f" over {years:.1f} yr"
    stats = []
    if len(rvs) > 1:
        stats.append(f"scatter {statistics.stdev(rvs):.1f} km/s")
    if errors:
        stats.append(f"median error {statistics.median(errors):.1f} km/s")
    if stats:
        note += f" ({', '.join(stats)})"
    if invalid:
        outside = len(invalid) - len(shown)
        note += (f"; {_plural(len(invalid), 'epoch')} Gaia marks invalid "
                 f"{'is' if len(invalid) == 1 else 'are'} grey")
        if outside:
            note += f", {outside} of them outside the plotted range"
    return path, note + "."
