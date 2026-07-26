import pandas as pd
import numpy as np

def test_clean():
    df = pd.DataFrame({
        'time_index': [0, 1, 2, 3, 4, 5],
        'bus_id': ['a', 'a', 'a', 'a', 'a', 'a'],
        'val': [10, np.nan, np.nan, np.nan, 50, np.nan]
    })
    df['val'] = df.groupby('bus_id', group_keys=False)['val'].apply(lambda x: x.interpolate(method='linear', limit=2, limit_area='inside'))
    print(df)
test_clean()
