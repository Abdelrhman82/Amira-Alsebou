import pandas as pd
from pathlib import Path

data_dir = Path("data/raw")

for file in data_dir.glob("*.csv"):

    df = pd.read_csv(file)

    print("\n" + "=" * 50)
    print(f"TABLE: {file.stem}")
    print("=" * 50)

    print("Shape:", df.shape)

    print("\nData Types:")
    print(df.dtypes)

    print("\nMissing Values:")
    print(df.isnull().sum())

    print("\nDuplicates:")
    print(df.duplicated().sum())

    print("\nUnique Values:")
    print(df.nunique())

    print("\nSample Data:")
    print(df.head())