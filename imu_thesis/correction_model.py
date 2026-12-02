"""Two causal correction heads trained via reference attitude and velocity increments."""

import math

import torch
from torch import nn
from torch.nn import functional as F

from .learning_data import SECOND
from .strapdown import advance, conjugate, rotate, rotation_residual


def correction_head(kind):
    if kind == "cnn":
        layers = [nn.Conv1d(6, 16, 5), nn.SiLU(), nn.Conv1d(16, 16, 5, dilation=2),
                  nn.SiLU(), nn.AdaptiveAvgPool1d(1), nn.Flatten(), nn.Linear(16, 3)]
    elif kind == "affine":
        layers = [nn.AdaptiveAvgPool1d(1), nn.Flatten(), nn.Linear(6, 3)]
    else:
        raise ValueError(f"Bilinmeyen model: {kind}")
    nn.init.zeros_(layers[-1].weight)
    nn.init.zeros_(layers[-1].bias)
    return nn.Sequential(*layers)


class CorrectionModel(nn.Module):
    def __init__(self, kind):
        super().__init__()
        self.register_buffer("mean", torch.zeros(6))
        self.register_buffer("scale", torch.ones(6))
        self.gyro = correction_head(kind)
        self.accel = correction_head(kind)

    def fit_scaler(self, history):
        self.mean.copy_(history.mean(dim=(0, 1)))
        self.scale.copy_(history.std(dim=(0, 1), unbiased=False).clamp_min(1e-5))

    def features(self, history):
        return ((history - self.mean) / self.scale).transpose(1, 2)

    def corrections(self, history):
        features = self.features(history)
        return 0.01 * self.gyro(features).tanh(), 0.3 * self.accel(features).tanh()


def classical_offset(records, seconds=5):
    """First qualifying training stop. No validation/test calibration or motion labels."""
    for record in records:
        for i in range(len(record.starts)-seconds+1):
            sl = slice(i, i+seconds)
            if record.starts[i+seconds-1] - record.starts[i] != (seconds-1)*SECOND:
                continue
            vel = torch.cat((record.v0[i:i+1], record.v1[sl]))
            if vel.norm(dim=-1).max() > 0.05:
                continue
            q0, q1 = record.q0[sl], record.q1[sl]
            if rotation_residual(record.q0[i].expand_as(q1), q1).norm(dim=-1).max() > math.radians(0.1):
                continue
            up = torch.zeros_like(vel[:-1])
            up[:, 2] = record.gravity[sl]
            gyro_rest = rotate(conjugate(q0), record.earth[sl])
            force_rest = rotate(conjugate(q0), up)
            mean_imu = record.imu[sl].mean(dim=1)
            fixed = mean_imu - torch.cat((gyro_rest, force_rest), dim=1)
            return fixed.mean(dim=0), {"record": record.name, "start_ns": int(record.starts[i]),
                                       "seconds": seconds}
    raise ValueError("Eğitim kayıtlarında klasik ofset için uygun bir duruş bulunamadı.")


DATA_FIELDS = ("history", "imu", "q0", "q1", "v0", "v1", "earth", "gravity")


def pool_records(records):
    return {field: torch.cat([getattr(record, field) for record in records]) for field in DATA_FIELDS}


def stage_error(model, stage, data):
    bg, ba = model.corrections(data["history"])
    q, v = advance(data["q0"], data["v0"], data["imu"], bg, ba, data["earth"], data["gravity"])
    if stage == "gyro":
        return rotation_residual(data["q1"], q) * (180/math.pi)
    return v - data["v1"]


def run_epoch(model, stage, dataset, order, batch_size, optimizer=None):
    total = 0.0
    model.train(optimizer is not None)
    for indices in order.split(batch_size):
        data = {field: values[indices] for field, values in dataset.items()}
        with torch.set_grad_enabled(optimizer is not None):
            residual = stage_error(model, stage, data)
            loss = F.smooth_l1_loss(residual, torch.zeros_like(residual), beta=0.1)
            if not torch.isfinite(loss):
                raise ValueError("Sonlu olmayan eğitim kaybı.")
            if optimizer is not None:
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
        total += loss.item() * len(indices)
    return total / len(order)


def fit_model(kind, training, validation, epochs, seed, batch_size):
    torch.manual_seed(seed)
    model = CorrectionModel(kind)
    model.fit_scaler(training["history"])
    generator = torch.Generator().manual_seed(seed)
    losses = []
    # Stage 2 starts from the best validation gyro head and leaves it frozen.
    for stage in ("gyro", "accel"):
        model.gyro.requires_grad_(stage == "gyro")
        model.accel.requires_grad_(stage == "accel")
        head = getattr(model, stage)
        optimizer = torch.optim.Adam(head.parameters(), lr=0.003)
        best_loss = math.inf
        best_epoch = 0
        best_weights = None
        for epoch in range(1, epochs+1):
            order = torch.randperm(len(training["history"]), generator=generator)
            train_loss = run_epoch(model, stage, training, order, batch_size, optimizer)
            val_loss = run_epoch(model, stage, validation, torch.arange(len(validation["history"])), batch_size)
            if val_loss < best_loss:
                best_loss, best_epoch = val_loss, epoch
                best_weights = {k: v.detach().clone() for k, v in head.state_dict().items()}
            losses.append({"model": kind, "stage": stage, "epoch": epoch,
                           "training_loss": train_loss, "validation_loss": val_loss})
        head.load_state_dict(best_weights)
        for row in losses:
            if row["stage"] == stage:
                row["selected"] = row["epoch"] == best_epoch
        print(f"{kind}/{stage}: doğrulama kaybı {best_loss:.6f}, seçilen epoch {best_epoch}", flush=True)
    return model.eval(), losses
