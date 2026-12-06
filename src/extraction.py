import pandas as pd
from pathlib import Path
from sqlalchemy import inspect

from database import engine

output_dir = Path("data/raw")
output_dir.mkdir(parents=True, exist_ok=True)

inspector = inspect(engine)

tables = inspector.get_table_names(schema="public")

print(f"Total Tables: {len(tables)}")

for table in tables:

    df = pd.read_sql_table(
        table,
        engine,
        schema="public"
    )

    df.to_csv(
        output_dir / f"{table}.csv",
        index=False,
        encoding="utf-8-sig"
    )

    print(f"{table}: {df.shape}")

print("Extraction Completed!")