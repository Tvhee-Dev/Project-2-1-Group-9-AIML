import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.model_selection import GroupShuffleSplit


FEATURES = [
    "allowed_slip_angle", "allowed_yaw_rate", "checkpoint_count",
    "checkpoint_reward_per_lap", "excessive_yaw_penalty_per_second",
    "forward_progress_reward_per_second", "lap_time_reward_at_target",
    "lap_time_reward_scale", "max_wall_contact_seconds",
    "maximum_slip_angle", "slip_penalty_per_second",
    "target_progress_reward_scale", "time_penalty_per_second",
    "wall_impact_penalty", "wall_penalty_per_second",
    "wall_ray_angle_power", "wall_ray_center_distance",
    "wall_ray_center_power", "wall_ray_count", "wall_ray_side_distance",
    "learning_rate", "batch_size", "buffer_size", "hidden_units",
    "num_layers", "num_envs",
]

PARAMS = {
    "objective": "survival:aft",
    "eval_metric": "aft-nloglik",
    "aft_loss_distribution": "normal",
    "aft_loss_distribution_scale": 1.0,
    "max_depth": 5,
    "learning_rate": 0.01,
    "tree_method": "hist",
    "seed": 42,
}


def prepare_survival_data(df, benchmark, features):
    """Select usable runs and construct event times and AFT bounds."""
    missing = [column for column in features if column not in df.columns]
    if missing:
        raise ValueError(f"Missing features: {missing}")

    data = df.loc[
        (df["human_lap_target_seconds"] == benchmark)
        & (df["status"] == "completed")
    ].copy()

    suspicious = data.loc[
        (data["fastest_lap_seconds"] <= benchmark)
        & data["threshold_reached_at_seconds"].isna()
    ]
    if not suspicious.empty:
        print(f"Warning: {len(suspicious)} runs passed the benchmark "
              "but have no recorded attainment time.")
        print(suspicious[["job_id", "fastest_lap_seconds"]])

    data["event"] = data["threshold_reached_at_seconds"].notna().astype(int)
    data["time"] = np.where(
        data["event"] == 1,
        data["threshold_reached_at_seconds"],
        data["training_duration_seconds"],
    )
    data = data.loc[data["time"].notna() & (data["time"] > 0)].copy()

    if data.empty:
        raise ValueError("No usable runs for this benchmark.")

    data["lower_bound"] = data["time"]
    data["upper_bound"] = np.where(data["event"] == 1, data["time"], np.inf)
    return data


def split_by_configuration(data, features, random_state=42):
    """Create train, validation and test sets without sharing configurations."""
    X = data[features]
    groups = X.astype(str).agg("|".join, axis=1)

    first_split = GroupShuffleSplit(
        n_splits=1, test_size=0.20, random_state=random_state
    )
    train_val_idx, test_idx = next(first_split.split(X, groups=groups))

    X_train_val = X.iloc[train_val_idx]
    groups_train_val = groups.iloc[train_val_idx]

    second_split = GroupShuffleSplit(
        n_splits=1, test_size=0.25, random_state=random_state
    )
    train_idx, val_idx = next(
        second_split.split(X_train_val, groups=groups_train_val)
    )

    splits = {
        "train": X_train_val.iloc[train_idx],
        "validation": X_train_val.iloc[val_idx],
        "test": X.iloc[test_idx],
    }
    for name, subset in splits.items():
        if subset.empty:
            raise ValueError(f"The {name} split is empty.")

    return splits


def train_and_evaluate(data, splits, params, num_rounds=750, patience=30):
    """Train an AFT model and return its validation predictions."""
    if num_rounds <= 0 or patience <= 0:
        raise ValueError("num_rounds and patience must be positive")

    for name in ("train", "validation"):
        if name not in splits or splits[name].empty:
            raise ValueError(f"Missing or empty {name} split")

    matrices = {}
    for name in ("train", "validation"):
        X = splits[name]
        matrix = xgb.DMatrix(X)
        matrix.set_float_info(
            "label_lower_bound", data.loc[X.index, "lower_bound"].to_numpy()
        )
        matrix.set_float_info(
            "label_upper_bound", data.loc[X.index, "upper_bound"].to_numpy()
        )
        matrices[name] = matrix

    model = xgb.train(
        params=params,
        dtrain=matrices["train"],
        num_boost_round=num_rounds,
        evals=[
            (matrices["train"], "train"),
            (matrices["validation"], "validation"),
        ],
        early_stopping_rounds=patience,
        verbose_eval=25,
    )

    X_val = splits["validation"]
    predictions = model.predict(
        xgb.DMatrix(X_val),
        iteration_range=(0, model.best_iteration + 1),
    )
    results = pd.DataFrame({
        "event": data.loc[X_val.index, "event"].to_numpy(),
        "actual_time": data.loc[X_val.index, "time"].to_numpy(),
        "predicted_time": predictions,
    })

    return model, results


df = pd.read_csv(
    "./data/raw/twine-mutation-dataset.csv"
)

data = prepare_survival_data(df, benchmark=47.2, features=FEATURES)
splits = split_by_configuration(data, FEATURES)
model, results = train_and_evaluate(data, splits, PARAMS)

print("Usable experiments:", len(data))
print("Successful runs:", data["event"].sum())
print("Censored runs:", (data["event"] == 0).sum())
print("Best iteration:", model.best_iteration)
print("Validation loss:", model.best_score)
print(results.head(10))
print("Average predicted time:", results["predicted_time"].mean())
