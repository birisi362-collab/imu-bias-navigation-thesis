"""Train causal IMU correction models or score an existing checkpoint on one drive."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile

import pandas as pd
import torch

from imu_thesis.correction_model import CorrectionModel, classical_offset, fit_model, pool_records
from imu_thesis.imu_inference import predict_file, prediction_table
from imu_thesis.learning_data import BINS, HISTORY_S, MAX_GAP_NS, load_record
from imu_thesis.learning_evaluation import evaluate, plot_summary


FORMAT_VERSION = 1


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


@contextmanager
def new_run(destination):
    if destination.exists():
        raise ValueError(f"Çıktı yolu zaten var: {destination}. Yeni bir --output yolu seçin.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        work = Path(temporary) / "run"
        work.mkdir()
        yield work
        work.rename(destination)


def score(record, models, fixed, output):
    windows, summary = evaluate(record, models, fixed)
    prediction_table(models["cnn"], record.starts, record.history).to_csv(output / "corrections.csv", index=False)
    plot_summary(summary, output / "metrics.png")
    windows.to_csv(output / "windows.csv", index=False)
    summary.to_csv(output / "summary.csv", index=False)
    print(summary.loc[summary.horizon_s == 60,
                      ["method", "n", "attitude_deg_median", "velocity_m_s_median"]].to_string(index=False))


def read_drive(name, root, offset):
    record = load_record(name, root, offset)
    manifest = root / name / "download_manifest.json"
    if manifest.exists():
        record.audit["download_manifest"] = json.loads(manifest.read_text(encoding="utf-8"))
    print(f"{name}: {len(record.starts)} geçerli saniye", flush=True)
    return record


def train(args, output):
    if len(set(args.train_records)) != len(args.train_records):
        raise ValueError("Eğitim kayıtları birbirinden farklı olmalı.")
    if args.epochs < 1 or args.batch_size < 1:
        raise ValueError("Epoch ve batch boyutu pozitif olmalı.")
    records = [read_drive(name, args.data_root, args.span_offset_m) for name in args.train_records]
    validation = read_drive("medium", args.data_root, args.span_offset_m)
    fixed, provenance = classical_offset(records)
    training_set = pool_records(records)
    val_set = pool_records([validation])
    models, losses = {}, []
    for kind in ("affine", "cnn"):
        model, curves = fit_model(kind, training_set, val_set, args.epochs, args.seed, args.batch_size)
        models[kind] = model
        losses.extend(curves)
    config = {"format_version": FORMAT_VERSION, "train_records": args.train_records,
              "validation_record": "medium", "reserved_test_record": "tunnel", "epochs_per_stage": args.epochs,
              "batch_size": args.batch_size, "seed": args.seed, "torch_version": str(torch.__version__),
              "history_s": HISTORY_S, "bins_per_second": BINS, "max_imu_gap_ns": MAX_GAP_NS,
              "time_column": "field.header.stamp", "reference_offset_s": 0,
              "span_offset_m": args.span_offset_m, "classical_calibration": provenance}
    save_json(output / "config.json", config)
    save_json(output / "audit.json", [r.audit for r in [*records, validation]])
    pd.DataFrame(losses).to_csv(output / "training.csv", index=False)
    torch.save({"config": config, "fixed": fixed,
                "models": {name: model.state_dict() for name, model in models.items()}}, output / "models.pt")
    score(validation, models, fixed, output)


def restore(checkpoint):
    state = torch.load(checkpoint, map_location="cpu", weights_only=True)
    config = state["config"]
    if (config["format_version"], config["history_s"], config["bins_per_second"], config["max_imu_gap_ns"]) != (
            FORMAT_VERSION, HISTORY_S, BINS, MAX_GAP_NS):
        raise ValueError("Model biçimi veya örnekleme ayarları uyuşmuyor.")
    models = {}
    for name, weights in state["models"].items():
        models[name] = CorrectionModel(name).eval()
        models[name].load_state_dict(weights)
    return config, models, state["fixed"]


def evaluate_checkpoint(args, output):
    config, models, fixed = restore(args.checkpoint)
    if args.record in config["train_records"]:
        raise ValueError("Eğitim kaydını bağımsız değerlendirme için kullanamazsınız.")
    offset = config["span_offset_m"] if args.span_offset_m is None else args.span_offset_m
    record = read_drive(args.record, args.data_root, offset)
    score(record, models, fixed, output)
    save_json(output / "audit.json", [record.audit])
    save_json(output / "config.json", dict(config, evaluated_record=args.record, evaluation_span_offset_m=offset))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    training = subs.add_parser("train")
    training.add_argument("--train-records", nargs="+", choices=["deep", "harsh"], default=["deep", "harsh"])
    training.add_argument("--epochs", type=int, default=12)
    training.add_argument("--seed", type=int, default=42)
    training.add_argument("--batch-size", type=int, default=128)
    training.add_argument("--span-offset-m", nargs=3, type=float, default=[0., 0., 0.],
                          metavar=("RIGHT", "FORWARD", "UP"), help="IMU merkezinden hız referans noktasına, metre.")
    prediction = subs.add_parser("predict")
    prediction.add_argument("--imu", type=Path, required=True)
    prediction.add_argument("--checkpoint", type=Path, required=True)
    prediction.add_argument("--output", type=Path, required=True)
    testing = subs.add_parser("evaluate")
    testing.add_argument("--checkpoint", type=Path, required=True)
    testing.add_argument("--span-offset-m", nargs=3, type=float, metavar=("RIGHT", "FORWARD", "UP"),
                         help="Sabit model ile referans noktası duyarlılığı için isteğe bağlı öteleme.")
    testing.add_argument("--record", choices=["deep", "harsh", "medium", "tunnel"], required=True)
    for sub in (training, testing):
        sub.add_argument("--data-root", type=Path, default=Path("data/raw"))
        sub.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    try:
        with new_run(args.output) as output:
            if args.command == "train":
                train(args, output)
            elif args.command == "evaluate":
                evaluate_checkpoint(args, output)
            else:
                _, models, _ = restore(args.checkpoint)
                predictions = predict_file(models["cnn"], args.imu)
                predictions.to_csv(output / "corrections.csv", index=False)
                print(f"{len(predictions)} düzeltme tahmini yazıldı.")
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
