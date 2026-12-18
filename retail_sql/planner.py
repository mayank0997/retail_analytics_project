"""Translate one question into a constrained reporting plan using local Ollama."""
import json
import re
from urllib.request import ProxyHandler, Request, build_opener

MODEL = "qwen3:1.7b"
URL = "http://127.0.0.1:11434/api/chat"


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


FILTER = obj(field={"enum": ["department", "aisle", "product", "segment", "orders", "reorders",
                             "reorder_pct", "basket_size", "avg_basket_size", "products", "order_lines"]},
             op={"enum": ["=", ">", ">=", "<", "<="]}, value={"type": "string"})
SCHEMA = obj(
    group_by={"enum": ["product", "department", "aisle", "segment", "basket_size", "overall", "unsupported"]},
    metric={"enum": ["orders", "reorders", "reorder_pct", "products", "order_lines", "customers",
                     "avg_orders", "avg_basket_size", "customer_pct", "order_pct", "mean_size",
                     "median_size", "compare_segments", "unsupported"]},
    filters={"type": "array", "items": FILTER, "maxItems": 6},
    direction={"enum": ["desc", "asc"]}, limit={"type": "integer", "minimum": 1, "maximum": 100})

SYSTEM = """Plan one read-only report on prior Instacart orders. Output JSON only.
group_by is the entity to list or rank. Pick a metric from its list:
product: orders (popularity), reorders, reorder_pct (rate)
department: orders, products, order_lines, reorders, reorder_pct
aisle: products, order_lines, reorders, reorder_pct
segment: customers, avg_orders, avg_basket_size, reorder_pct, compare_segments (full profile)
basket_size: orders (frequency), order_pct
overall: products (count products), customers (count people), customer_pct, avg_orders,
avg_basket_size (mean customer average), orders (count baskets), order_pct, mean_size or median_size of orders.
Use overall for "how many" unless broken down by group. For unavailable fields, dates, money,
writes, combinations across reports or unknown intent use unsupported.
filters: include ALL requested conditions, no others. Use [] without conditions.
Use original text for product, aisle or department names. Segment number is an integer.
Numbers are strings without commas. Percentages use 60 for 60%. 'at least' is >=, 'over' is >.
Set direction asc for lowest, otherwise desc. Limit is top N, 1 for a single winner or overall,
10 for plural lists, 4 for all segments. Never turn a limit into a filter.
Example: Top 3 products in produce by reorder rate with at least 500 orders
{"group_by":"product","metric":"reorder_pct","filters":[{"field":"department","op":"=","value":"produce"},{"field":"orders","op":">=","value":"500"}],"direction":"desc","limit":3}
Example: How many baskets have more than 12 items?
{"group_by":"overall","metric":"orders","filters":[{"field":"basket_size","op":">","value":"12"}],"direction":"desc","limit":1}"""


def propose(question):
    payload = {"model": MODEL, "stream": False, "think": False, "format": SCHEMA,
               "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 320},
               "messages": [{"role": "system", "content": SYSTEM},
                            {"role": "user", "content": question}]}
    request = Request(URL, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(request, timeout=180) as response:
        try:
            return json.loads(json.load(response)["message"]["content"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("Ollama did not return a complete query plan. Try rephrasing.") from exc


COMPARISONS = {
    "at least": ">=", "no fewer than": ">=", "at most": "<=", "no more than": "<=",
    "more than": ">", "over": ">", "above": ">", "greater than": ">",
    "under": "<", "below": "<", "less than": "<", "fewer than": "<", "exactly": "=",
}
NUMBER = r"\d+(?:\.\d+)?"
DEPARTMENTS = ("produce", "dairy eggs", "snacks", "beverages", "bakery", "frozen", "pantry",
               "household", "meat seafood", "personal care", "babies", "deli", "dry goods pasta",
               "canned goods", "breakfast", "international", "alcohol", "pets", "bulk")
WORDS = "zero one two three four five six seven eight nine ten".split()


def normalize(question):
    text = " ".join(question.lower().split()).strip(' "?.!\\').replace("besket", "basket")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    return re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: str(WORDS.index(m[0])), text)


def check_scope(text):
    if re.search(r"\b(?:revenue|profit|sales|prices?|costs?|dollars?|dates?|today|yesterday|"
                 r"days?|weeks?|months?|years?|hours?|weekends?|weekdays?|20\d{2}-\d\d-\d\d)\b", text):
        raise ValueError("The reports have no prices, revenue or calendar dates.")
    if re.search(r"\b(?:delete|drop|insert|update|truncate|alter|execute|grant|merge|sql)\b|;|--", text):
        raise ValueError("Ask a read-only analytics question in plain language.")
    if re.search(r"\b(?:together|pairs?|co-purchased|combinations?|or|excluding|except)\b", text):
        raise ValueError("Use one report with filters joined by 'and'. Product pairs are unavailable.")
    if re.search(r"\b(?:customers?|segments?|shoppers?)\b", text) and re.search(
            r"\b(?:products?|departments?|aisles?|items?)\b", text) and "basket" not in text:
        raise ValueError("Product and department reports cannot be filtered by customer or segment.")
    if re.search(r"\b(?:units sold|quantities|quantity)\b", text):
        raise ValueError("Actual quantities are unavailable. Ask about the number of orders instead.")
    if re.search(r"\b(?:top|bottom)\s+-\d|(?:above|below|than|least|most|over|under) -\d", text):
        raise ValueError("Use nonnegative thresholds and limits.")
    check_limit(text)


def check_limit(text):
    limit = re.search(r"\b(?:top|bottom|first|which|show|the|list) (\d+)\b", text)
    if limit and not 1 <= int(limit[1]) <= 100:
        raise ValueError("Request between 1 and 100 rows.")
    return limit


def grounded_plan(text):
    """Require explicit filters to survive the model's interpretation."""
    plan = propose(text)
    if not isinstance(plan, dict) or plan.keys() != SCHEMA["properties"].keys():
        raise ValueError("Invalid model response.")
    for key in ("group_by", "metric", "direction"):
        if plan[key] not in SCHEMA["properties"][key]["enum"] or plan[key] == "unsupported":
            raise ValueError("That question is outside the available retail reports.")
    filters = plan["filters"]
    if (type(plan["limit"]) is not int or not 1 <= plan["limit"] <= 100
            or not isinstance(filters, list) or len(filters) > 6):
        raise ValueError("Invalid model limits.")
    remaining = ground_dimensions(text, plan)
    plan["filters"] = ground_filters(remaining, filters)
    return plan


def ground_dimensions(text, plan):
    # Explicit counts take precedence over a metric mentioned only in a condition.
    count = re.match(r"(?:(?:what is the|what|show the) )?"
                     r"(how many|count of|number of|percentage of|percent of|share of) "
                     r"(?:all |distinct )?(customers|products|orders|baskets)\b", text)
    group = re.search(r"\b(?:per|each|by|every) (?:customer )?(segment|department|aisle|basket size)s?\b", text)
    if group:
        plan.update(group_by=group[1].replace(" ", "_"), limit=100)
    if count:
        if count[1] in ("percentage of", "percent of", "share of"):
            if count[2] == "products":
                raise ValueError("Ask for a product count instead of a share.")
            metric = "customer_pct" if count[2] == "customers" else "order_pct"
        else:
            metric = "orders" if count[2] == "baskets" else count[2]
        plan["metric"] = metric
        if not group:
            plan.update(group_by="overall", limit=1)

    if re.search(r"\b(lowest|bottom|fewest|smallest|least popular|ascending)\b", text):
        plan["direction"] = "asc"
    elif group or re.search(r"\b(top|most|highest|largest|descending)\b", text):
        plan["direction"] = "desc"
    # A list size is not a numeric filter.
    limit = check_limit(text)
    remaining = text
    if limit:
        if plan["group_by"] == "overall":
            raise ValueError("Expected a ranked report.")
        plan["limit"] = int(limit[1])
        remaining = text[:limit.start(1)] + text[limit.end(1):]
    elif not group and re.search(r"\b(?:which|what) (?:product|department|aisle|segment)\b", text):
        plan["limit"] = 1
    return remaining


def ground_filters(text, filters):
    error = "I couldn't verify all the filters. Try an explicit name, comparison and number."
    remaining = text
    checked = []
    for item in filters:
        if not isinstance(item, dict) or item.keys() != FILTER["properties"].keys():
            raise ValueError(error)
        field, value = item["field"], item["value"]
        if (field not in FILTER["properties"]["field"]["enum"] or not isinstance(value, str)
                or item["op"] not in FILTER["properties"]["op"]["enum"]):
            raise ValueError(error)
        if field in ("department", "product", "aisle"):
            # A plural entity in a count question is not a name.
            if value.lower() == field + "s" and re.search(r"\bhow many " + field + "s\\b", text):
                continue
            if value.lower() in (field, field + "s") or not re.search(
                    r"(?<!\w)" + re.escape(value.lower()) + r"(?!\w)", text):
                raise ValueError(error)
            if field == "department" and value.lower() == "dairy":
                item["value"] = "dairy eggs"
            checked.append(item)
            continue
        if not re.fullmatch(NUMBER, value):
            raise ValueError(error)
        match = re.search(r"(?<![\d.])" + re.escape(value) + r"(?![\d.])", remaining)
        if not match:
            raise ValueError(error)
        before, after = remaining[:match.start()], remaining[match.end():]
        # Small models sometimes change inclusive comparisons or misread percentages.
        for phrase, op in COMPARISONS.items():
            if before.endswith(phrase + " "):
                item["op"] = op
                break
        if after.startswith("%") and field != "reorder_pct":
            raise ValueError(error)
        if re.match(r" orders?\b", after) and field != "orders":
            raise ValueError(error)
        if field == "basket_size" and "customer" in text and "basket" in text:
            item["field"] = "avg_basket_size"
        remaining = before + "#" + after
        checked.append(item)
    if re.search(r"\d", remaining):
        raise ValueError(error)
    for dept in (*DEPARTMENTS, "dairy"):
        if re.search(r"\b" + dept + r"\b", text) and not any(
                dept in f["value"].lower() for f in checked):
            raise ValueError(error)
    if re.search(r"\b(?:products?|items?)\s+(?:in|from|within)\b", text) and not any(
            f["field"] in ("department", "aisle") for f in checked):
        raise ValueError(error)
    if not checked and re.search(r"\b(?:with|containing|contain|more than|less than|at least)\b", text):
        raise ValueError(error)
    return checked
