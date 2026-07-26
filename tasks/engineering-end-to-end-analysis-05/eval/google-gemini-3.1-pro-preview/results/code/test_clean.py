import pandas as pd
import numpy as np

def test_clean():
    df = pd.DataFrame({
        'time_index': [0, 1, 2, 3, 4],
        'bus_id': ['a', 'a', 'a', 'a', 'a'],
        'val': [np.nan, 10, np.nan, np.nan, 40]
    })
    df['val'] = df.groupby('bus_id')['val'].apply(lambda x: x.interpolate(method='linear', limit=2, limit_area='inside')).reset_index(level=0, drop=True)
    print(df)
test_clean()
