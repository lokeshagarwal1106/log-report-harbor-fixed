import pandas as pd
import numpy as np

load = pd.read_csv('/home/agent/data/load_measurements.csv')
for bus, grp in load.groupby('bus_id'):
    gaps_p = grp['p_kw'].isnull().astype(int).groupby(grp['p_kw'].notnull().astype(int).cumsum()).sum()
    if (gaps_p > 2).any():
        print(f"Load gap > 2 at {bus}")

pv = pd.read_csv('/home/agent/data/pv_measurements.csv')
for bus, grp in pv.groupby('bus_id'):
    gaps_pv = grp['p_kw_available'].isnull().astype(int).groupby(grp['p_kw_available'].notnull().astype(int).cumsum()).sum()
    if (gaps_pv > 2).any():
        print(f"PV gap > 2 at {bus}")
