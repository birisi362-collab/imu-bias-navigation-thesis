"""Causal 1 Hz predictions from an UrbanNav-format Xsens CSV, without a reference."""

import numpy as np
import pandas as pd
import torch

from .data import ACCEL, GYRO, read_imu
from .learning_data import BINS, HISTORY_S, MAX_GAP_NS, SECOND, bin_averages


@torch.no_grad()
def prediction_table(model, starts, history):
    pieces = [torch.cat(model.corrections(batch), dim=1) for batch in history.split(256)]
    table = pd.DataFrame(torch.cat(pieces).numpy(), columns=[
        *[f"gyro_correction_{a}_rad_s" for a in "xyz"], *[f"accel_correction_{a}_m_s2" for a in "xyz"]])
    table.insert(0, "time_ns", starts)
    return table


def predict_file(model, path):
    imu = read_imu(path)
    all_times = imu.time_ns.to_numpy()
    values = imu[GYRO + ACCEL].to_numpy()
    if np.any(np.diff(all_times) <= 0) or not np.isfinite(values).all():
        raise ValueError("IMU zamanı kesin artan ve ölçümler sonlu olmalı.")
    # Split runs before generating clocks. Missing intervals never get synthesized.
    breaks = np.flatnonzero(np.diff(all_times) > MAX_GAP_NS) + 1
    chunks = []
    for run in np.split(np.arange(len(all_times)), breaks):
        first_ns = int(all_times[run[0]]) + HISTORY_S * SECOND
        start = ((first_ns + SECOND - 1) // SECOND) * SECOND
        clocks = np.arange(start, int(all_times[run[-1]]) + 1, SECOND, dtype=np.int64)
        if len(clocks):
            edges = clocks[:, None] + np.arange(-HISTORY_S*BINS, 1) * (SECOND // BINS)
            history = bin_averages(all_times[run], values[run], edges)
            chunks.append(prediction_table(model, clocks, history))
    if not chunks:
        raise ValueError("Tahmin için iki saniyelik kesintisiz IMU geçmişi gerekli.")
    return pd.concat(chunks, ignore_index=True)
