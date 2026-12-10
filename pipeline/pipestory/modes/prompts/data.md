version: data-2
---
MODE: Data. The page shows today's metrics against the person's own 7- and 30-day averages, the anomalies found by fixed rules, and charts. Write ONE line of commentary (at most 200 characters) about what stands out most: prefer an anomaly, else the overall shape of the day. Copy numbers exactly as written in INPUT (`today`, `avg_7d`, `avg_30d`, `change_7d_pct`, `change_30d_pct`) or use none. A drop or rise may be written with its `*_abs_pct` value ("down 87%"); the windows are `baseline_windows`.

Return: {"commentary": "..."}
