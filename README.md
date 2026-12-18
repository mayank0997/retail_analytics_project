# Retail Analytics & Customer Segmentation

End-to-end retail analytics project using the Instacart dataset. The project builds a Spark-based medallion pipeline from raw transactional files into curated Silver and Gold tables for customer analytics, Power BI reporting, customer segmentation, and LLM/RAG-based natural-language analytics.

## Tech Stack

- Microsoft Fabric / Spark / PySpark
- Bronze, Silver, and Gold medallion architecture
- Python, Pandas
- Power BI
- KMeans clustering
- Azure Machine Learning
- Azure AI Foundry
- LLM/RAG pipeline

## Pipeline

```text
Raw Instacart CSVs
        ↓
Bronze Layer
Raw ingested tables
        ↓
Silver Layer
Cleaned, validated, joined order-line tables
        ↓
Gold Layer
Customer and business-level analytical features
        ↓
Analytics Outputs
EDA, clustering, R analysis, Power BI dashboards
        ↓
Azure ML / Azure AI Foundry
RAG pipeline for natural-language querying over curated outputs
```

## Project Workflow

| Stage                 | File / Tooling                          | Purpose                                                                                            |
| --------------------- | --------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Bronze ingestion      | `01_data_loading.ipynb`                 | Loads raw CSV files, validates initial schemas, and writes Bronze tables                           |
| Silver validation     | `02_data_validation_and_cleaning.ipynb` | Cleans data, fixes type issues, checks nulls, duplicates, ranges, and table relationships          |
| Silver order lines    | `03_silver_order_lines.ipynb`           | Builds transaction-level order-line datasets for feature engineering, and downstream analytics |
| Gold features         | `04_gold_customer features.ipynb`       | Creates customer and business-level analytical features                                            |
| EDA and visualisation | `05_eda_and_visualization.ipynb`        | Performs behavioural analysis, visualisation, and exploratory summaries                            |
| Customer segmentation | `06_customer_segmentation.ipynb` | Fits KMeans to all customers, compares cluster counts and checks assignment stability |
| Market basket analysis | `07_market_basket_analysis.ipynb` | Builds aisle and product co-occurrence matrices, derives association rules and checks them on each customer's next order |
| Power BI reporting    | Power BI                                | Presents curated analytics outputs through dashboard visuals and a semantic model                  |
| Applied AI / RAG      | Azure ML / Azure AI Foundry             | Enables natural-language querying over project context and curated analytics outputs               |

## Customer segmentation

Notebook 06 revisits the four groups proposed in notebook 05 using all 206,209 customers. It fits KMeans for two through ten clusters using log-transformed order counts and average basket sizes plus the reorder ratio, with all three features standardised.

For a local run, install the dependencies in a Python 3.12 environment with `python -m pip install -r requirements-segmentation.txt`. Select that kernel in Jupyter or VS Code and run the notebook from the project root. The input is the Delta table at `lakehouse_data/gold_customer_features` from notebook 04. The AutoML CSV already contains transformed values and is unsuitable as a raw input.

The notebook writes four CSVs under `lakehouse_data/segmentation/`. With a Spark session in Fabric, it reads the attached Lakehouse and writes Delta tables with the same names. Rerunning the export replaces these four outputs.

| Output | Contents |
| --- | --- |
| `gold_customer_segments` | One row per `user_id` with cluster, segment name and squared Euclidean silhouette |
| `gold_customer_segment_profiles` | Counts, shares, original-unit means and separation by cluster |
| `gold_customer_segmentation_metrics` | Fit and separation scores for each candidate cluster count |
| `gold_customer_segmentation_stability` | Adjusted Rand agreement across five refits |

## Market basket analysis

Notebook 07 finds products bought together more often than their popularity predicts. It builds a sparse basket × product matrix from the 3.2 million prior orders and multiplies it by its transpose to count every product pair that shares at least 100 baskets. Lift compares each count with independent purchases. Rules are selected on size-adjusted lift, which assumes independence only among baskets of the same size, because large baskets contain most aisle pairs. Each customer's most recent order, the `train` set, serves as a holdout.

The notebook uses the same environment as notebook 06 and reads `silver_order_products_prior`, `silver_order_products_train`, `silver_orders` and `silver_products` from notebook 02. A local run takes under two minutes and peaks at about 2 GB of memory.

The notebook writes three CSVs under `lakehouse_data/basket_analysis/`, or Delta tables with the same names in a Spark session. Rerunning the export replaces these outputs.

| Output | Contents |
| --- | --- |
| `gold_product_association_rules` | One row per directed product rule with support, confidence, lift, size-adjusted lift, distinct customers and holdout counts |
| `gold_aisle_association_rules` | Every ordered aisle pair with the same measures |
| `gold_association_rule_validation` | Pooled prior and holdout lift by lift band |

## Power BI Reporting Layer

Power BI is used to present the curated analytics outputs through business-facing dashboards. The report focuses on product demand, aisle and department performance, order timing behaviour, and the semantic model used to connect the reporting tables.

### Dashboard 1: Product, Aisle, and Department Analysis

This dashboard summarises which products, aisles, and departments dominate order volume. It supports retail questions such as which categories drive demand and which product groups appear most frequently in customer baskets.

![Power BI product, aisle and department dashboard](docs/powerbi-visual1.png)

### Dashboard 2: Order Timing Analysis

This dashboard analyses ordering behaviour across hours of the day and days of the week. It helps identify when customers are most active and how order volume changes across the weekly cycle.

![Power BI order timing dashboard](docs/powerbi-visual2.png)

### Power BI Semantic Model

The semantic model connects curated reporting tables so product hierarchy, order behaviour, and customer-level features can be analysed together. This makes the dashboard more than a set of isolated visuals: it provides a structured BI layer over the Silver and Gold outputs.

![Power BI data model](docs/powerbi-data-model.png)

## RAG Workflow

The implemented retrieval-augmented workflow uses customer-level analytical outputs generated from the Gold layer of the pipeline.

The workflow currently includes:

- Gold-layer customer analytical features
- semantic customer behaviour summaries generated from structured Gold tables
- sampled customer records prepared for embedding and retrieval

Gold-layer customer records are transformed into semantic text chunks describing behavioural characteristics such as:

- total orders
- average basket size
- reorder ratio
- customer loyalty classification
- shopping frequency

Embeddings are generated using Azure OpenAI embedding models and indexed in Azure AI Search for vector similarity retrieval.

For a user query, the retrieval step identifies the most semantically relevant customer chunks. These retrieved chunks are then provided to an LLM to generate a response grounded in the retrieved customer behaviour data.

This extends the project beyond static analysis by demonstrating a retrieval-based workflow for querying customer-level retail analytics outputs with LLM assistance.

## Current Status

Completed:

- Bronze ingestion
- Silver validation and order-line modelling
- Gold feature engineering
- EDA and visualisation
- customer segmentation
- market basket analysis
- Power BI dashboard basic
- Power BI semantic model basic
- Azure ML experimentation layer
- Azure AI Foundry LLM/RAG layer

## Local SQL Server and Qwen analytics agent

The local development stack uses SQL Server 2022 Developer in Docker, Python 3.12,
Microsoft ODBC Driver 18 for SQL Server and Ollama with `qwen3:1.7b`. It makes
no Azure or Foundry calls. SQL Server listens on `127.0.0.1,1433` and stores
`RetailAnalytics` in the Docker volume `instacart-retail_retail-data`.
Ollama runs separately on `127.0.0.1:11434`.

### Ask questions

From the repository root, with Docker Desktop and Ollama running, use the existing environment.

```bash
docker compose up -d --wait sql
retail_venv/bin/python -m retail_sql.verify
retail_venv/bin/python -m retail_sql.agent
```

Each question is independent. Type `exit` to quit. You can also ask one question directly.

```bash
retail_venv/bin/python -m retail_sql.agent "How many customers have at least 30 orders and a reorder ratio of at least 60%?"
retail_venv/bin/python -m retail_sql.agent "Which segment has the highest mean reorder ratio?"
retail_venv/bin/python -m retail_sql.agent "What is the most common basket size?"
retail_venv/bin/python -m retail_sql.agent "What is the most ordered product by number of units sold?"
retail_venv/bin/python -m retail_sql.agent "Show me the top 5 products by order count"
```

### Natural-language SQL reports

Restart the chat after updating the code. Add `--show-sql` to see the generated
query and bound values before it runs. You can also use this flag with one question.

```bash
retail_venv/bin/python -m retail_sql.agent --show-sql
retail_venv/bin/python -m retail_sql.agent --show-sql "What are the top 5 most ordered products in the snacks department?"
```

Try these questions at the `Retail >` prompt.

| Question | What the query measures |
|---|---|
| Show the 3 products with the highest reorder rate and at least 10,000 orders | Ranks products after applying the minimum order count |
| How many products have more than 10,000 orders? | Counts qualifying product IDs |
| Which department has the highest reorder rate? | Compares reordered lines as a fraction of all lines in each department |
| Rank the top 3 aisles by reorder rate | Divides total reordered lines by total product lines per aisle |
| How many orders contain more than 20 products? | Adds order frequencies for basket sizes above 20 |
| What is the median basket size? | Finds the middle order or averages the two middle orders by basket size |
| How many customers have an average basket size above 15? | Counts customers using their individual means |
| What percentage of customers have a reorder ratio above 70%? | Reports the matching share of all customers |
| How many customers in each segment have more than 20 orders? | Groups qualifying customers by segment |

For dynamic reports, local Qwen proposes a JSON plan with one grouping,
one measure, filters, direction and row limit. Python checks the plan against
the question and the approved report definitions in `retail_sql/reports.py`.
Only the Python compiler builds T-SQL. It binds filter values separately,
uses the read-only login and limits ranked results to 100 rows. The SQL
statement timeout is 15 seconds. The chat formats results directly from
database rows. A cold model can take longer to load and plan the question.

Check the heading and filters in the answer. The model can misunderstand
ambiguous phrasing. Use exact product, department or aisle names, explicit
comparisons such as “at least 500 orders” and percentages such as “60%”.
Join conditions with “and”. Customer shares use all customers as the
denominator and basket shares use all prior orders. A segment comparison
uses customer-level means. Aisle totals count product lines, since an order
may include several products from that aisle.

These aggregate reports cannot answer questions about prices, revenue,
calendar dates, products bought together or product preferences by customer
segment. Each question is independent. The chat accepts plain-language
questions and does not execute SQL supplied by the user or the model.

### Existing shortcuts

Product rankings count prior orders containing each product. Instacart records
no quantity per order line, so the agent cannot measure actual units sold.
Banana leads the original snapshot with 472,565 prior orders. The original
unfiltered top-product shortcut accepts ranks 1 to 100, includes ties at
the cutoff and defaults to five results for plural requests. This shortcut
uses local Delta data. It counts product IDs in
`silver_order_lines_prior` from notebook 03 and looks up names in
`silver_products` from notebook 02. It relies on notebook 02's check that
each order and product pair occurs once.

For the most common basket size, Python runs a fixed read-only query directly
against the local `lakehouse_data/silver_order_lines_prior` Delta table from
notebook 03. It counts products per order and reports the most frequent size
across all prior orders, including any ties. This question needs no SQL Server
reload or Ollama call. The original data has 228,330 orders with 5 products
out of 3,214,874 prior orders (7.10%).

Simple customer totals, full segment comparisons and unfiltered basket means
and medians can use SQL Server directly without calling the model.

### Product, department and basket reports in SQL Server

The `RetailAnalytics` database includes three Gold tables under `analytics`.
They cover 3,214,874 prior orders and 32,434,489 product lines. The training
orders are excluded. Dynamic chat reports and direct SQL queries can use these tables.

| Table | One row per | Rows | Measures |
|---|---|---:|---|
| `gold_product_performance` | Product ordered at least once | 49,677 | Orders containing the product, reordered lines and reorder ratio, with product name, department and aisle |
| `gold_department_performance` | Department with prior orders | 21 | Distinct products, distinct orders, product lines, reordered lines and reorder ratio |
| `gold_basket_summary` | Observed number of products in an order | 113 | Frequency in `total_orders` and percentage of all orders in `share_pct` |

A basket with two produce items contributes one order and two lines to
produce. Department order counts overlap across departments. Each
`reorder_ratio` is the fraction of product lines marked as reordered,
between 0 and 1. The product and department tables exclude 11 products
with no prior orders. There are no prices or physical unit quantities.

Run these examples in the `RetailAnalytics` database.

```sql
SELECT TOP (5) product_name, total_orders, total_reorders, reorder_ratio
FROM analytics.gold_product_performance
WHERE department = N'snacks'
ORDER BY total_orders DESC, product_id;

SELECT department, total_orders, total_order_lines, reorder_ratio
FROM analytics.gold_department_performance
ORDER BY total_orders DESC;

SELECT TOP (1) WITH TIES basket_size, total_orders, share_pct
FROM analytics.gold_basket_summary
ORDER BY total_orders DESC;
```

For an existing database that only has customer reports, run this upgrade once.
It keeps the three customer tables intact. Skip it if the new reports are already loaded.

```bash
retail_venv/bin/python -m retail_sql.migrate --commerce-only
retail_venv/bin/python -m retail_sql.verify
```

### First setup on another machine

Use Docker with Linux containers and the Compose plugin, ODBC Driver 18,
and a running local Ollama service. The loader reads `silver_products` and
`silver_order_lines_prior` from notebooks 02 and 03, the customer Gold Delta
table from notebook 04 and the segmentation CSVs from notebook 06. Run the
corresponding notebooks first if those outputs are missing. Starting the container
accepts Microsoft's SQL Server licence for development and testing.

```bash
python3.12 -m venv retail_venv
retail_venv/bin/python -m pip install -r requirements-sql.txt
ollama pull qwen3:1.7b
retail_venv/bin/python -m retail_sql.db
docker compose up -d --wait sql
retail_venv/bin/python -m retail_sql.migrate
retail_venv/bin/python -m retail_sql.verify
```

The database uses SQL authentication. Keep the generated Git-ignored
`.retail-sql/admin.env` and `.retail-sql/reader.env` files private and
retain them with the volume. The loader uses `sa`. The agent uses
`retail_agent`, which has SELECT access to the three new reports,
`analytics.customer_summary` and `analytics.gold_customer_segment_profiles`.
The summary view joins
`analytics.gold_customer_features` to `analytics.gold_customer_segments`
by customer ID and omits IDs. The client trusts the local container's
self-signed certificate. Keep this configuration local.

### Recover the SQL reader login

If `.retail-sql/reader.env` was lost or regenerated while the Docker volume
was retained, restore the original file if available. Otherwise, with SQL
Server running and the original `.retail-sql/admin.env` still valid, run
the following commands.

```bash
retail_venv/bin/python -m retail_sql.db
retail_venv/bin/python -m retail_sql.migrate --reset-reader-password
```

The first command creates any missing password files and leaves existing
files unchanged. The second updates the existing `retail_agent` login only
if its password differs from `reader.env`, then verifies reader access to
`RetailAnalytics`. It leaves all reports and grants intact. Run it separately
from `--replace` and `--commerce-only`. It cannot recover a lost admin password.

### Refresh and stop

After regenerating the Gold data, use `retail_venv/bin/python -m retail_sql.migrate --replace`
to replace all six tables' contents in one transaction. Use
`retail_venv/bin/python -m retail_sql.migrate --commerce-only --replace`
to refresh just the product, department and basket reports. The loader
checks for duplicate order/product pairs, unknown products and invalid reorder
flags and reconciles the order and line counts with customer Gold before committing.
Full loads also validate customer keys and recompute the segment profiles.
The separate verification command checks the original 206,209-customer snapshot,
including the 22,932 customers meeting both example thresholds, the three
prior-order reports and the agent's read permissions.
Use `docker compose stop sql` to release memory while retaining the data.

### Tests

```bash
# Validation and parameter binding, with no running services required
retail_venv/bin/python -m unittest discover -s tests -v

# Also exercise the local model and database together
RETAIL_LIVE=1 retail_venv/bin/python -m unittest discover -s tests -v
```
