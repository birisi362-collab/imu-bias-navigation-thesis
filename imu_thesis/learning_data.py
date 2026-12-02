"""Map causal UrbanNav IMU history and disjoint propagation data onto SPAN epochs."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from download_data import SOURCE_GROUPS
from .data import ACCEL, GYRO, read_imu, read_reference
from .earth_rate import earth_rate_enu
from .orientation import reference_quaternion
from .strapdown import conjugate, rotate


SECOND = 1_000_000_000
BINS = 40
HISTORY_S = 2
MAX_GAP_NS = 20_000_000


def tensor(values):
    return torch.as_tensor(values, dtype=torch.float32)


def normal_gravity(latitude_deg, height_m):
    sin2 = np.sin(np.deg2rad(latitude_deg)) ** 2
    return 9.7803253359 * (1 + 0.00193185265*sin2) / np.sqrt(1 - 0.00669437999*sin2) - 3.086e-6*height_m


def window_indices(imu_time, ref_time):
    if np.any(np.diff(imu_time) <= 0) or np.any(np.diff(ref_time) <= 0):
        raise ValueError("IMU ve referans zamanları kesin artan olmalı.")
    left = ref_time[:-1] - HISTORY_S * SECOND
    right = ref_time[1:]
    inside = (left >= imu_time[0]) & (right <= imu_time[-1])
    exact = np.diff(ref_time) == SECOND
    first = np.searchsorted(imu_time, left, side="right") - 1
    last = np.searchsorted(imu_time, right, side="left")
    gaps = np.r_[0, np.cumsum(np.diff(imu_time) > MAX_GAP_NS)]
    valid_gaps = gaps[last.clip(0, len(imu_time)-1)] == gaps[first.clip(0, len(imu_time)-1)]
    valid = inside & exact & valid_gaps
    return np.flatnonzero(valid), {"outside_imu": int((~inside).sum()),
                                   "reference_gap": int((inside & ~exact).sum()),
                                   "imu_gap": int((inside & exact & ~valid_gaps).sum())}


def bin_averages(times, values, edges):
    """Integrate zero-order-held samples. An observation at the right edge has zero weight."""
    if edges.min() < times[0] or edges.max() > times[-1]:
        raise ValueError("IMU dışında ekstrapolasyon yapılamaz.")
    dt = np.diff(times).astype(float) / SECOND
    integral = np.vstack((np.zeros((1, 6)), np.cumsum(dt[:, None] * values[:-1], axis=0)))
    at = np.searchsorted(times, edges, side="right") - 1
    values_at = integral[at] + ((edges - times[at]) / SECOND)[..., None] * values[at]
    return tensor(np.diff(values_at, axis=1) * BINS)


def binned_imu(times, values, start_times):
    edges = start_times[:, None] + np.arange(-HISTORY_S*BINS, BINS+1) * (SECOND // BINS)
    bins = bin_averages(times, values, edges)
    return bins[:, :HISTORY_S*BINS], bins[:, HISTORY_S*BINS:]


@dataclass
class Record:
    name: str
    starts: np.ndarray
    history: torch.Tensor
    imu: torch.Tensor
    q0: torch.Tensor
    q1: torch.Tensor
    v0: torch.Tensor
    v1: torch.Tensor
    earth: torch.Tensor
    gravity: torch.Tensor
    audit: dict


def load_record(name, root, span_offset=(0., 0., 0.)):
    directory = Path(root) / name
    files = SOURCE_GROUPS[name]
    imu = read_imu(directory / next(f for f in files if f.endswith(".csv")))
    ref = read_reference(directory / next(f for f in files if f.endswith(".txt")))
    times = imu.time_ns.to_numpy()
    values = imu[GYRO + ACCEL].to_numpy()
    if not np.isfinite(values).all():
        raise ValueError(f"{name}: sonlu olmayan IMU verisi.")
    epochs = ref.time_ns.to_numpy()
    idx, rejected = window_indices(times, epochs)
    if not len(idx):
        raise ValueError(f"{name}: kesintisiz ortak zaman aralığı bulunamadı.")
    starts = epochs[idx]
    history, prop = binned_imu(times, values, starts)
    quats = tensor(np.array([reference_quaternion(r.roll_deg, r.pitch_deg, r.heading_deg)
                             for r in ref.itertuples()]))
    vb = tensor(ref[[f"velocity_body_{a}_m_s" for a in "xyz"]].to_numpy())
    vel = rotate(quats, vb)
    first = ref.iloc[idx[0]]
    earth = tensor(earth_rate_enu(first.latitude_deg)).expand(len(idx), 3)
    gravity = tensor(normal_gravity(first.latitude_deg, first.height_m)).expand(len(idx))

    # Optional reference-point correction. r points from IMU to the exported
    # velocity point, resolved in the nominal body axes. Use past rate at the epoch.
    r = tensor(span_offset)
    if r.shape != (3,) or not torch.isfinite(r).all():
        raise ValueError("Referans noktası ötelemesi üç sonlu metre değeri gerektirir.")
    if torch.any(r != 0):
        used = np.unique(np.r_[idx, idx+1])
        at = np.searchsorted(times, epochs[used], side="right") - 1
        earth_body = rotate(conjugate(quats[used]), earth[0].expand(len(used), 3))
        omega = tensor(values[at, :3]) - earth_body
        vel[used] -= rotate(quats[used], torch.linalg.cross(omega, r.expand_as(omega)))
    # The geodetic reference remains at its published point. Reconstruct that
    # point's velocity for the independent convention check.
    exported_velocity = rotate(quats, vb)
    # Independent convention check: 1 s geodetic displacement versus trapezoidal ENU velocity.
    lat = np.deg2rad(ref.latitude_deg.to_numpy())
    lon = np.deg2rad(ref.longitude_deg.to_numpy())
    lat_mid = (lat[idx] + lat[idx+1]) / 2
    den = 1 - 0.00669437999 * np.sin(lat_mid)**2
    d_east = (lon[idx+1] - lon[idx]) * np.cos(lat_mid) * 6378137 / np.sqrt(den)
    d_north = (lat[idx+1] - lat[idx]) * 6378137 * (1-0.00669437999) / den**1.5
    v_mean = 0.5 * (exported_velocity[idx+1, :2] + exported_velocity[idx, :2]).numpy()
    diff = np.linalg.norm(np.column_stack((d_east, d_north)) - v_mean, axis=1)
    audit = {"name": name, "imu_rows": len(imu), "reference_rows": len(ref),
             "accepted_seconds": len(idx), "rejected": rejected,
             "imu_rate_hz_median": float(SECOND/np.median(np.diff(times))),
             "reference_quality_codes_at_end": {str(int(k)): int(v) for k, v in
                                                ref.quality_code.iloc[idx+1].value_counts().items()},
             "horizontal_velocity_vs_displacement_median_m_s": float(np.median(diff)),
             "horizontal_velocity_vs_displacement_p95_m_s": float(np.quantile(diff, .95))}
    return Record(name, starts, history, prop, quats[idx], quats[idx+1], vel[idx], vel[idx+1],
                  earth, gravity, audit)


def contiguous_starts(starts, seconds):
    """Disjoint windows for a given horizon. Never roll through a rejected interval."""
    if seconds <= 0:
        raise ValueError("Süre pozitif olmalı.")
    breaks = np.flatnonzero(np.diff(starts) != SECOND) + 1
    runs = np.split(np.arange(len(starts)), breaks)
    return np.asarray([int(run[j]) for run in runs for j in range(0, len(run)-seconds+1, seconds)],
                      dtype=np.int64)
