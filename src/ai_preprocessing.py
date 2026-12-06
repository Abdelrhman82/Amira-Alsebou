"""AI-driven preprocessing: profile -> Ollama diagnoses -> pandas repairs.
Usage:  python clean.py data_folder
All processing is local. Originals are never modified.
"""
import json, re
from pathlib import Path, WindowsPath
import numpy as np
import pandas as pd
import ollama

LLM = "qwen2.5:3b"
EMBED = "bge-m3"
SIM_THRESHOLD = 0.75   # candidates only; the LLM makes the final decision
MAX_UNIFY = 3000       # max unique values per column for name unification

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
MISSING = {"", "null", "none", "nan", "n/a", "na", "-", "?", "غير معروف", "لا يوجد"}

ACTIONS = {
    "to_numeric":    "values are numbers stored as text",
    "to_datetime":   "values are dates or times",
    "unify_names":   "free-text names/categories where the same thing is spelled differently",
    "fill_median":   "numeric column with missing values that should be filled",
    "fill_mode":     "category column with missing values that should be filled",
    "abs_value":     "negative values are impossible for this column",
}

def ask(prompt):
    r = ollama.chat(model=LLM, messages=[{"role": "user", "content": prompt}],
                    format="json", options={"temperature": 0})
    try:
        out = json.loads(r["message"]["content"])
        return out if isinstance(out, dict) else {}
    except json.JSONDecodeError:
        return {}

# ---------- 1. safe basic cleaning ----------
def basic_clean(s):
    def f(v):
        if pd.isna(v):
            return np.nan
        v = re.sub(r"\s+", " ", str(v).translate(AR_DIGITS).replace("ـ", "")).strip()
        return np.nan if v.lower() in MISSING else v
    return s.map(f)

# ---------- 2. profile ----------
def profile(s):
    vals = s.dropna()
    n = max(len(vals), 1)
    top = vals.value_counts().head(15).index.tolist()
    rand = vals.drop_duplicates().sample(min(15, vals.nunique()), random_state=0).tolist()
    return {
        "column": s.name,
        "rows": len(s),
        "missing_pct": round(float(s.isna().mean()) * 100, 2),
        "unique": int(vals.nunique()),
        "numeric_pct": round(float(pd.to_numeric(vals, errors="coerce").notna().sum()) / n * 100, 1),
        "top_values": top,
        "random_values": rand,
    }

# ---------- 3. diagnose ----------
def diagnose(table, prof):
    rules = "\n".join(f"- {k}: {v}" for k, v in ACTIONS.items())
    out = ask(f"""You are a data cleaning expert. Table: {table}.
Study this column profile and choose the repairs it needs.
Allowed actions:
{rules}
Rules:
- IDs, phone numbers and codes must NOT be converted, filled or unified.
- Never unify people's names, emails or addresses.
- If nothing is wrong, return an empty actions list.
Reply with JSON only: {{"issues": ["..."], "actions": ["..."]}}
Profile: {json.dumps(prof, ensure_ascii=False, default=str)}""")
    acts = out.get("actions", [])
    acts = [a for a in acts if isinstance(a, str) and a in ACTIONS] if isinstance(acts, list) else []
    return {"issues": out.get("issues", []), "actions": acts}

# ---------- 4. unify names ----------
def embed(texts):
    vecs = []
    for i in range(0, len(texts), 64):
        vecs += ollama.embed(model=EMBED, input=texts[i:i + 64])["embeddings"]
    m = np.array(vecs, dtype=float)
    return m / np.linalg.norm(m, axis=1, keepdims=True)

def conflicting_numbers(a, b):
    x, y = sorted(re.findall(r"\d+", a)), sorted(re.findall(r"\d+", b))
    return bool(x and y and x != y)   # "6 pieces" can never equal "12 pieces"

def unify_names(s):
    names = s.dropna().value_counts().index.tolist()   # most frequent first
    if len(names) < 2 or len(names) > MAX_UNIFY:
        return s, {}
    vecs = embed(names)
    canon, mapping = [], {}
    for i, name in enumerate(names):
        cands = sorted(((float(vecs[i] @ vecs[j]), j) for j in canon), reverse=True)[:5]
        cands = [names[j] for score, j in cands
                 if score >= SIM_THRESHOLD and not conflicting_numbers(name, names[j])]
        match = 0
        if cands:
            options = "\n".join(f"{k}. {c}" for k, c in enumerate(cands, 1))
            out = ask(f"""Is the NEW value the exact same item as one of the OPTIONS?
Same item: spelling variants, Arabic/English, numbers written as words (6 = ستة = ست).
Different item: different quantity, size, color, flavor or model.
If unsure, answer 0.
NEW: {name}
OPTIONS:
{options}
Reply with JSON only: {{"match": <option number or 0>}}""")
            try:
                match = int(out.get("match", 0))
            except (TypeError, ValueError):
                match = 0
        if 1 <= match <= len(cands):
            mapping[name] = cands[match - 1]
        else:
            canon.append(i)
    return s.replace(mapping), mapping

# ---------- 5. repair, with validation ----------
def convert(s, fn):
    new = fn(s)
    had = s.notna().sum()
    if had == 0 or new.notna().sum() / had < 0.9:      # too destructive: reject
        return s, False
    return new, True

def to_num(s):
    return pd.to_numeric(s.astype("string").str.replace(r"[,\s]|EGP|ج\.?م|جنيه", "", regex=True),
                         errors="coerce")

def to_date(s):
    iso = s.str.match(r"\d{4}-\d{1,2}-\d{1,2}", na=False)   # year-first must not use dayfirst
    a = pd.to_datetime(s.where(iso), errors="coerce", format="ISO8601")
    b = pd.to_datetime(s.where(~iso), errors="coerce", format="mixed", dayfirst=True)
    return a.fillna(b)

def repair(s, actions):
    log, mapping = [], {}
    for a in [k for k in ACTIONS if k in actions]:     # fixed, safe order
        ok = False
        if a == "to_numeric":
            s, ok = convert(s, to_num)
        elif a == "to_datetime" and not pd.api.types.is_numeric_dtype(s):
            s, ok = convert(s, to_date)
        elif a == "unify_names" and not pd.api.types.is_numeric_dtype(s):
            s, mapping = unify_names(s); ok = bool(mapping)
        elif a == "fill_median" and pd.api.types.is_numeric_dtype(s) and s.isna().mean() < 0.4:
            ok = bool(s.isna().any()); s = s.fillna(s.median())
        elif a == "fill_mode" and s.notna().any() and s.isna().mean() < 0.4:
            ok = bool(s.isna().any()); s = s.fillna(s.mode().iloc[0])
        elif a == "abs_value" and pd.api.types.is_numeric_dtype(s):
            ok = bool((s < 0).any()); s = s.abs()
        log.append({"action": a, "applied": ok})
    return s, log, mapping

def process(path, out_dir):
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    report = {"table": path.stem, "rows_before": len(df), "columns": {}}
    for col in df.columns:
        df[col] = basic_clean(df[col])
    df = df.dropna(how="all").drop_duplicates()
    for col in list(df.columns):
        prof = profile(df[col])
        if prof["unique"] == 0:
            report["columns"][col] = {"profile": prof, "issues": ["empty column"]}
            continue
        plan = diagnose(path.stem, prof)
        df[col], log, mapping = repair(df[col], plan["actions"])
        report["columns"][col] = {"profile": prof, "issues": plan["issues"],
                                  "log": log, "mapping": mapping}
        print(f"  {col}: {[l['action'] for l in log if l['applied']]}")
    df = df.drop_duplicates()      # again: unified names reveal new duplicates
    report["rows_after"] = len(df)
    df.to_csv(out_dir / f"{path.stem}_clean.csv", index=False, encoding="utf-8-sig")
    (out_dir / f"{path.stem}_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

if __name__ == "__main__":
    files = [WindowsPath('data/raw/invoice_items.csv'),
             WindowsPath('data/raw/invoices.csv'),
             WindowsPath('data/raw/products.csv'),
             WindowsPath('data/raw/customers.csv'),
             WindowsPath('data/raw/payments.csv') ]
    out = Path("data/processed"); out.mkdir(exist_ok=True)
    for f in files:
        print(f.name)
        process(f, out)