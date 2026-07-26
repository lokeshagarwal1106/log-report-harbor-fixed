import re

with open('/home/agent/results/code/pipeline.py', 'r') as f:
    content = f.read()
    
# revert the sed change
content = content.replace("'feasible': str(feasible).lower()", "'feasible': feasible")

# Add the to_csv modifications
content = content.replace("hc_df.to_csv", "hc_df['feasible'] = hc_df['feasible'].astype(str).str.lower()\n    hc_df.to_csv")
content = content.replace("stress_df.to_csv", "stress_df['feasible'] = stress_df['feasible'].astype(str).str.lower()\n    stress_df.to_csv")

with open('/home/agent/results/code/pipeline.py', 'w') as f:
    f.write(content)
