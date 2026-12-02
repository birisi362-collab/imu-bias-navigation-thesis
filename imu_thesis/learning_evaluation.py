"""Matched open-loop rollouts; the reference provides the initial state and scores."""

import math

import numpy as np
import pandas as pd
import torch

from .learning_data import contiguous_starts
from .strapdown import advance, heading, rotation_residual


@torch.no_grad()
def evaluate(record, models, fixed, horizons=(10, 30, 60)):
    shape = (len(record.starts), 3)
    zero = torch.zeros(shape)
    corrections = {"raw": (zero, zero), "classical_fixed": (fixed[:3].expand(shape), fixed[3:].expand(shape))}
    for name, model in models.items():
        pairs = [model.corrections(batch) for batch in record.history.split(256)]
        bg, ba = (torch.cat(items) for items in zip(*pairs))
        if name == "cnn":
            corrections["cnn_gyro_only"] = (bg, zero)
            corrections["cnn_gyro_fixed_accel"] = (bg, fixed[3:].expand(shape))
            corrections["cnn_accel_only"] = (zero, ba)
        corrections[name + "_both"] = (bg, ba)
    rows = []
    for seconds in horizons:
        first = contiguous_starts(record.starts, seconds)
        if not len(first):
            raise ValueError(f"{record.name}: {seconds} s için kesintisiz bir pencere yok.")
        for method, (bg, ba) in corrections.items():
            q, v = record.q0[first], record.v0[first]
            for step in range(seconds):
                at = first + step
                q, v = advance(q, v, record.imu[at], bg[at], ba[at], record.earth[at], record.gravity[at])
            end = first + seconds - 1
            heading_diff = heading(q) - heading(record.q1[end])
            azimuth = torch.atan2(heading_diff.sin(), heading_diff.cos()).abs().rad2deg()
            attitude = rotation_residual(record.q1[end], q).norm(dim=-1).rad2deg()
            vel = (v - record.v1[end]).norm(dim=-1)
            for start, a, h, e in zip(record.starts[first], attitude.tolist(), azimuth.tolist(), vel.tolist()):
                rows.append({"record": record.name, "method": method, "horizon_s": seconds,
                             "start_ns": int(start), "attitude_deg": a, "heading_deg": h, "velocity_m_s": e})
    windows = pd.DataFrame(rows)
    if not np.isfinite(windows[["attitude_deg", "heading_deg", "velocity_m_s"]]).all().all():
        raise ValueError("Sonlu olmayan değerlendirme sonucu.")
    summary = []
    for (method, seconds), group in windows.groupby(["method", "horizon_s"], sort=False):
        entry = {"record": record.name, "method": method, "horizon_s": seconds, "n": len(group)}
        for column in ("attitude_deg", "heading_deg", "velocity_m_s"):
            values = group[column]
            entry[column+"_median"] = values.median()
            entry[column+"_p90"] = values.quantile(.90)
            entry[column+"_rmse"] = math.sqrt((values**2).mean())
        summary.append(entry)
    return windows, pd.DataFrame(summary)


def plot_summary(summary, destination):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(8.6, 4.8), layout="constrained")
    FigureCanvasAgg(fig)
    axes = fig.subplots(1, 2)
    labels = {"raw": "Ham IMU", "classical_fixed": "Sabit kalibrasyon", "affine_both": "Basit model",
              "cnn_gyro_only": "CNN · jiroskop", "cnn_both": "CNN · iki sensör"}
    for ax, metric, title in zip(axes, ["attitude_deg_median", "velocity_m_s_median"],
                                 ["Yönelim hatası (°)", "Hız hatası (m/s)"]):
        for name, label in labels.items():
            part = summary[summary.method == name].sort_values("horizon_s")
            ax.plot(part.horizon_s, part[metric], marker="o", label=label)
        ax.set_ylabel(title)
        ax.set_xlabel("Açık çevrim süresi (s)")
        ax.set_xticks(sorted(summary.horizon_s.unique()))
        ax.grid(alpha=.22)
        ax.set_ylim(bottom=0)
    axes[0].legend(fontsize=8, frameon=False)
    record = str(summary.record.iloc[0]).title()
    fig.suptitle(f"UrbanNav {record} · Pencere sonundaki medyan hata")
    fig.savefig(destination, dpi=180)
