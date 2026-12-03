# -*- coding: utf-8 -*-

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import xgboost as xgb


df = pd.read_csv("/Users/nikolasgiannoukos/Project-2-1-Group-9-AIML/Nikolaos Xgboost/twine-mutation-dataset (5).csv")

print("Dataset shape: " , df.shape)
print("Columns: ", df.columns.tolist())

print("\n training status:")
print(df["status"].value_counts(dropna=False))

print("\n Benchmark thresholds that ai needs to surpass in each experiment")
print(df["human_lap_target_seconds"].value_counts(dropna=False))

print("\n How many seconds our ai model needed to pass the spesific threshold")
print(df["threshold_reached_at_seconds"].notna().sum())

#small head sample of the abbove data in what threshold is reacherd at seconds and threshold reached at what step
print(
    df.loc[
        df["threshold_reached_at_seconds"].notna(),
        ["human_lap_target_seconds",
         "fastest_lap_seconds",
         "threshold_reached_at_seconds",
         "threshold_reached_at_step"]
    ].head()
)

BENCHMARK = 47.2

data = df[
    (df["human_lap_target_seconds"] == BENCHMARK) &
    (df["status"] == "completed")
].copy()

suspicious = data[
    (data["fastest_lap_seconds"] <= BENCHMARK) &
    (data["threshold_reached_at_seconds"].isna())
]

print("Completed runs:", len(data))
print("Attainment records:", data["threshold_reached_at_seconds"].notna().sum())
print("Suspicious records:", len(suspicious))

print(
    suspicious[
        ["job_id", "fastest_lap_seconds",
         "threshold_reached_at_seconds"]
    ]
)

data = data[data["status"] == "completed"].copy()

data["event"] = data["threshold_reached_at_seconds"].notna().astype(int)

data["time"] = np.where(
    data["event"] == 1,
    data["threshold_reached_at_seconds"],
    data["training_duration_seconds"]
)

data = data[
    data["time"].notna() &
    (data["time"] > 0)
].copy()

print("Total usable experiments:", len(data))
print("Successful runs:", data["event"].sum())
print("Censored runs:", (data["event"] == 0).sum())

print(
    data[
        ["event", "time", "fastest_lap_seconds",
         "threshold_reached_at_seconds", "training_duration_seconds"]
    ].head(10)
)

data["lower_bound"] = data["time"]

data["upper_bound"] = np.where(
    data["event"] == 1,
    data["time"],
    np.inf
)

print(
    data[
        ["event", "time", "lower_bound", "upper_bound"]
    ].head(10)
)

features = [
    "allowed_slip_angle",
    "allowed_yaw_rate",
    "checkpoint_count",
    "checkpoint_reward_per_lap",
    "excessive_yaw_penalty_per_second",
    "forward_progress_reward_per_second",
    "lap_time_reward_at_target",
    "lap_time_reward_scale",
    "max_wall_contact_seconds",
    "maximum_slip_angle",
    "slip_penalty_per_second",
    "target_progress_reward_scale",
    "time_penalty_per_second",
    "wall_impact_penalty",
    "wall_penalty_per_second",
    "wall_ray_angle_power",
    "wall_ray_center_distance",
    "wall_ray_center_power",
    "wall_ray_count",
    "wall_ray_side_distance",
    "learning_rate",
    "batch_size",
    "buffer_size",
    "hidden_units",
    "num_layers",
    "num_envs"
]

X = data[features]

print("Features:", X.shape[1])
print("Experiments:", X.shape[0])

print(X.head())

from sklearn.model_selection import GroupShuffleSplit

groups = data[features].astype(str).agg("|".join, axis=1)

splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42)

train_val_idx, test_idx = next(
    splitter.split(X, groups=groups)
)

X_train_val = X.iloc[train_val_idx]
X_test = X.iloc[test_idx]

groups_train_val = groups.iloc[train_val_idx]

train_idx, val_idx = next(
    GroupShuffleSplit(
        n_splits=1,
        test_size=0.25,
        random_state=42
    ).split(X_train_val, groups=groups_train_val)
)

X_train = X_train_val.iloc[train_idx]
X_val = X_train_val.iloc[val_idx]

train_rows = X_train.index
val_rows = X_val.index
test_rows = X_test.index

y_train_lower = data.loc[train_rows, "lower_bound"]
y_train_upper = data.loc[train_rows, "upper_bound"]
dtrain = xgb.DMatrix(X_train)
dtrain.set_float_info("label_lower_bound", y_train_lower)
dtrain.set_float_info("label_upper_bound", y_train_upper)

y_val_lower = data.loc[val_rows, "lower_bound"]
y_val_upper = data.loc[val_rows, "upper_bound"]
dval = xgb.DMatrix(X_val)
dval.set_float_info("label_lower_bound", y_val_lower)
dval.set_float_info("label_upper_bound", y_val_upper)

params = {
    "objective": "survival:aft",
    "eval_metric": "aft-nloglik",
    "aft_loss_distribution": "normal",
    "aft_loss_distribution_scale": 1.0,
    "max_depth": 5,
    "learning_rate": 0.01,
    "tree_method": "hist",
    "seed": 42
}

model = xgb.train(
    params=params,
    dtrain=dtrain,
    num_boost_round=750,
    evals=[(dtrain, "train"), (dval, "validation")],
    early_stopping_rounds=30,
    verbose_eval=25
)

print(" iteration:", model.best_iteration)
print(" validation loss:", model.best_score)

dval = xgb.DMatrix(X_val)

predictions = model.predict(
    dval,
    iteration_range=(0, model.best_iteration + 1)
)

results = pd.DataFrame({
    "event": data.loc[X_val.index, "event"].to_numpy(),
    "actual_time": data.loc[X_val.index, "time"].to_numpy(),
    "predicted_time": predictions
})

print(results.head(10))

print("Average predicted time:", predictions.mean())