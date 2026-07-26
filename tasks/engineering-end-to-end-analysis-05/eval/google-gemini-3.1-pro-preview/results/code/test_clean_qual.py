import pandas as pd
df = pd.read_csv('/home/agent/results/cleaned_load.csv')
print(df['quality_flag'].isnull().sum())
print(df.columns.tolist())
