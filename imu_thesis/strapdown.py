"""Differentiable short-window, fixed local ENU attitude and velocity propagation."""

import math

import torch
from torch.nn import functional as F


def qmul(a, b):
    aw, av = a[..., :1], a[..., 1:]
    bw, bv = b[..., :1], b[..., 1:]
    return torch.cat((aw * bw - (av * bv).sum(-1, keepdim=True),
                      aw * bv + bw * av + torch.linalg.cross(av, bv)), dim=-1)


def conjugate(q):
    return torch.cat((q[..., :1], -q[..., 1:]), dim=-1)


def qexp(rotation):
    half_angle = torch.linalg.vector_norm(rotation, dim=-1, keepdim=True) * 0.5
    return torch.cat((torch.cos(half_angle), 0.5 * torch.sinc(half_angle / math.pi) * rotation), -1)


def rotate(q, v):
    t = 2 * torch.linalg.cross(q[..., 1:], v)
    return v + q[..., :1] * t + torch.linalg.cross(q[..., 1:], t)


def cumulative_rotation(increments):
    """Inclusive, ordered Hamilton products along the substep dimension."""
    prefix = increments
    shift = 1
    while shift < increments.shape[1]:
        prefix = torch.cat((prefix[:, :shift], qmul(prefix[:, :-shift], prefix[:, shift:])), dim=1)
        shift *= 2
    return F.normalize(prefix, dim=-1)


def advance(q, velocity, imu, gyro_correction, accel_correction, earth, gravity):
    """Advance one second. IMU is [batch, bins, 6], gravity positive in m/s².

    The learned corrections are sensor-frame additive errors subtracted once.
    Earth rotation acts on the left, sensor increments on the right. Gravity
    is apparent normal gravity. Transport rate is omitted for the short runs.
    """
    count = imu.shape[1]
    dt = 1.0 / count
    rotation = (imu[..., :3] - gyro_correction[:, None]) * dt
    relative = cumulative_rotation(qexp(rotation))
    identity = torch.zeros_like(q[:, None])
    identity[..., 0] = 1
    previous = torch.cat((identity, relative[:, :-1]), dim=1)
    body_mid = qmul(previous, qexp(rotation * 0.5))
    t_mid = (torch.arange(count, device=q.device, dtype=q.dtype) + 0.5) * dt
    earth_mid = qexp(-earth[:, None] * t_mid[None, :, None])
    q_mid = qmul(earth_mid, qmul(q[:, None], body_mid))
    force = rotate(q_mid, imu[..., 3:] - accel_correction[:, None])
    acceleration = force.mean(dim=1)
    up = torch.stack((gravity * 0, gravity * 0, gravity), dim=-1)
    free_delta = acceleration - up
    mid_velocity = velocity + 0.5 * free_delta
    velocity_next = velocity + free_delta - 2 * torch.linalg.cross(earth, mid_velocity)
    q_next = F.normalize(qmul(qexp(-earth), qmul(q, relative[:, -1])), dim=-1)
    return q_next, velocity_next


def rotation_residual(reference, estimate):
    q = qmul(conjugate(reference), estimate)
    # Align antipodal representatives before taking the shortest rotation.
    q = torch.where(q[..., :1] < 0, -q, q)
    vector = q[..., 1:]
    norm = torch.linalg.vector_norm(vector, dim=-1, keepdim=True)
    angle = 2 * torch.atan2(norm, q[..., :1])
    return vector * torch.where(norm > 1e-7, angle / norm.clamp_min(1e-9), 2.0)


def heading(q):
    # Horizontal bearing of body +Y (vehicle forward) clockwise from North.
    w, x, y, z = q.unbind(-1)
    return torch.atan2(2 * (x*y - w*z), 1 - 2 * (x*x + z*z))
