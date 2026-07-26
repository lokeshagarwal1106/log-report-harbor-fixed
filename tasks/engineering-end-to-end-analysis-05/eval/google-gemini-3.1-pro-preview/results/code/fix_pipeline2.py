import re

with open('/home/agent/results/code/pipeline.py', 'r') as f:
    content = f.read()
    
# Fix the stress_df.to_csv replacement properly
content = content.replace("stress_df.sort_values(['scenario_id', 'pv_scale']).to_csv", "stress_df['feasible'] = stress_df['feasible'].astype(str).str.lower()\n    stress_df.sort_values(['scenario_id', 'pv_scale']).to_csv")

with open('/home/agent/results/code/pipeline.py', 'w') as f:
    f.write(content)
