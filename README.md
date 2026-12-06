# Amira Elsobou

This is a data dash board for getting business insights.

## Project Structure

``` text
Amira ELsobou/
│
├── data/
│   ├── raw/
│   │   └── Put the original CSV files here
│   │
│   ├── processed/
│   |    └── Generated cleaned CSV files
|   |
│   └── sample/
│       └── Empty CSV files
|
├── frontend/ [html, css, js]
|
├── reports/
│   └── ai preprocessing report for each table
│
├── src/
│   ├── ai_preprocessing.py
│   ├── database.py
│   ├── extraction.py
│   └── profiling.py
│
├── Exploratory Data Analysis.ipynb
├── app.py
|
├── .env
├── requirements.txt
└── README.md
```


## How to run


#### Requirments

1. pandas==2.2.0
2. numpy==2.5.5
3. sqlalchemy==2.1.10
4. ollama==0.6.5
5. fastapi==0.115.0
6. uvicorn==0.30.0

```bash
 pip install -r requirements.txt
```


## Installation

### Instaall the required packages

```bash
$ pip install -r requirements.txt
```

### Setup the enviroment variables

```bash
$ cp .env.example .env
```

set your enviroment variables in the `.env` file. Like `OPENAI_API_KEY` value.