import pandas as pd
for f in ['hosting_summary.csv', 'stress_summary.csv']:
    path = '/home/agent/results/' + f
    df = pd.read_csv(path)
    df['feasible'] = df['feasible'].astype(str).str.lower()
    df.to_csv(path, index=False)
