"""The built-in benchmark: 30 original tasks across 12 categories.

25 of the 30 are graded deterministically. The 5 judge-graded tasks are in
categories where nothing else works. 7 tasks are in the holdout split.

Every task states its answer format, because graders parse it.
"""

FA = "End with a line 'FINAL ANSWER: <answer>'."

SALES_CSV = """region,product,units,unit_price
West,Widget,120,2.50
East,Widget,80,2.50
West,Gadget,15,40.00
South,Gadget,22,40.00
West,Gizmo,9,110.00
East,Gizmo,4,110.00"""

APP_LOG = """2026-03-02T10:00:01Z INFO  gateway   request id=a1 path=/checkout
2026-03-02T10:00:01Z INFO  auth      token ok id=a1
2026-03-02T10:00:02Z WARN  inventory cache miss sku=884 id=a1
2026-03-02T10:00:03Z ERROR payments  upstream timeout after 3000ms id=a1
2026-03-02T10:00:03Z ERROR gateway   502 returned to client id=a1
2026-03-02T10:00:09Z INFO  gateway   request id=b7 path=/cart
2026-03-02T10:00:10Z ERROR payments  upstream timeout after 3000ms id=c3
2026-03-02T10:00:11Z ERROR orders    failed to reserve stock id=c3
2026-03-02T10:00:12Z INFO  auth      token ok id=d9"""

DEPLOY_LOG = """12:00:00 deploy started version=4.2.0
12:00:05 config-service healthy
12:00:09 user-service healthy
12:00:14 search-service unhealthy: readiness probe failed (connection refused :9200)
12:00:15 billing-service unhealthy: dependency search-service not ready
12:00:20 deploy rolled back"""

SQL_SETUP = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, country TEXT);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, product TEXT, quantity INTEGER, unit_price REAL, ordered_on TEXT);
INSERT INTO customers VALUES (1,'Acme','US'),(2,'Globex','DE'),(3,'Initech','US'),(4,'Umbrella','UK');
INSERT INTO orders VALUES
 (1,1,'Widget',10,2.5,'2026-01-05'),(2,1,'Gadget',2,40,'2026-01-20'),
 (3,2,'Widget',5,2.5,'2026-02-02'),(4,3,'Gizmo',1,110,'2026-02-11'),
 (5,3,'Widget',30,2.5,'2026-02-15'),(6,1,'Gizmo',2,110,'2026-03-01');
"""

SQL_SCHEMA_TEXT = """customers(id INTEGER PRIMARY KEY, name TEXT, country TEXT)
orders(id INTEGER PRIMARY KEY, customer_id INTEGER, product TEXT, quantity INTEGER, unit_price REAL, ordered_on TEXT)"""

SQL_RULE = "Write one SQLite SELECT query. Put it in a ```sql code block."
CODE_RULE = "Put the complete Python code in one ```python code block. No input() calls, no printing."

INVOICE = """INVOICE #INV-20931
Bill to: Northwind Traders, 12 Harbour Rd, Leith
Issued: 14 March 2026   Due: 13 April 2026
Items: 3 x Annual support plan @ 1,200.00 = 3,600.00
       1 x Onboarding workshop        =   750.00
Subtotal 4,350.00  VAT (20%) 870.00  TOTAL DUE 5,220.00 GBP"""

MEMO = """From: Head of Operations
Our warehouse in Reno will close on 30 June. Its 14 staff have been offered roles at
the Sacramento site, which will take over Reno's orders from 1 July. Customers in
Nevada will see delivery times rise from 2 days to 3 days. The move saves about
$410,000 a year in lease and utility costs. A customer email goes out on 1 June."""

TASKS = [
    # ---------------- Software development ----------------
    dict(
        task_key="SD-01", name="Palindrome check", category="software_development", difficulty="beginner",
        description="Write a Python function is_palindrome(s: str) -> bool that returns True if s reads the same "
        "forwards and backwards, ignoring case and every character that is not a letter or digit. " + CODE_RULE,
        reference_answer="```python\ndef is_palindrome(s):\n    t = [c.lower() for c in s if c.isalnum()]\n    return t == t[::-1]\n```",
        acceptance_criteria="All unit tests pass.", eval_method="unit_tests",
        eval_config={"tests": [
            "assert is_palindrome('A man, a plan, a canal: Panama')",
            "assert not is_palindrome('race a car')",
            "assert is_palindrome('')",
            "assert is_palindrome('No lemon, no melon!')",
            "assert not is_palindrome('ab')",
        ]},
    ),
    dict(
        task_key="SD-02", name="Merge intervals", category="software_development", difficulty="intermediate",
        description="Write a Python function merge_intervals(intervals: list[list[int]]) -> list[list[int]] that merges "
        "overlapping or touching closed intervals and returns them sorted by start. [[1,3],[3,5]] becomes [[1,5]]. "
        + CODE_RULE,
        reference_answer="```python\ndef merge_intervals(intervals):\n    out = []\n    for s, e in sorted(intervals):\n"
        "        if out and s <= out[-1][1]:\n            out[-1][1] = max(out[-1][1], e)\n        else:\n"
        "            out.append([s, e])\n    return out\n```",
        acceptance_criteria="All unit tests pass.", eval_method="unit_tests",
        eval_config={"tests": [
            "assert merge_intervals([[1,3],[2,6],[8,10],[15,18]]) == [[1,6],[8,10],[15,18]]",
            "assert merge_intervals([[1,3],[3,5]]) == [[1,5]]",
            "assert merge_intervals([]) == []",
            "assert merge_intervals([[5,7],[1,2]]) == [[1,2],[5,7]]",
            "assert merge_intervals([[1,10],[2,3]]) == [[1,10]]",
        ]},
    ),
    dict(
        task_key="SD-03", name="Parse durations", category="software_development", difficulty="advanced", split="holdout",
        description="Write a Python function parse_duration(text: str) -> int that converts strings like '1h30m', '45s', "
        "'2h', '1h0m5s' and '90m' into a number of seconds. Units are h, m and s, each used at most once, in that order. "
        "Raise ValueError for an empty string or anything else that doesn't match. " + CODE_RULE,
        reference_answer="```python\nimport re\ndef parse_duration(text):\n    m = re.fullmatch(r'(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?', text or '')\n"
        "    if not text or not m:\n        raise ValueError(text)\n    h, mi, s = (int(g or 0) for g in m.groups())\n"
        "    return h*3600 + mi*60 + s\n```",
        acceptance_criteria="All unit tests pass.", eval_method="unit_tests",
        eval_config={"tests": [
            "assert parse_duration('1h30m') == 5400",
            "assert parse_duration('45s') == 45",
            "assert parse_duration('1h0m5s') == 3605",
            "assert parse_duration('90m') == 5400",
            "try:\n    parse_duration('')\n    raise AssertionError('no error')\nexcept ValueError:\n    pass",
            "try:\n    parse_duration('5x')\n    raise AssertionError('no error')\nexcept ValueError:\n    pass",
        ]},
    ),
    # ---------------- Bug fixing ----------------
    dict(
        task_key="BF-01", name="Off-by-one sum", category="bug_fixing", difficulty="beginner",
        description="This function should return 1 + 2 + ... + n, and 0 when n is 0, but it's wrong. Return the fixed "
        "function, keeping its name.\n\ndef sum_to_n(n):\n    total = 0\n    for i in range(n):\n        total += i\n"
        "    return total\n\n" + CODE_RULE,
        reference_answer="```python\ndef sum_to_n(n):\n    total = 0\n    for i in range(n + 1):\n        total += i\n    return total\n```",
        acceptance_criteria="All unit tests pass.", eval_method="unit_tests",
        eval_config={"tests": ["assert sum_to_n(0) == 0", "assert sum_to_n(1) == 1", "assert sum_to_n(10) == 55"]},
    ),
    dict(
        task_key="BF-02", name="Shared default list", category="bug_fixing", difficulty="intermediate",
        description="Calling add_item('a') and then add_item('b') returns ['a', 'b'] the second time instead of ['b']. "
        "Fix the function, keeping its name and signature behavior: add_item(item, items=None) returns a list with the "
        "item appended, and a list passed in is appended to and returned.\n\ndef add_item(item, items=[]):\n"
        "    items.append(item)\n    return items\n\n" + CODE_RULE,
        reference_answer="```python\ndef add_item(item, items=None):\n    if items is None:\n        items = []\n"
        "    items.append(item)\n    return items\n```",
        acceptance_criteria="All unit tests pass.", eval_method="unit_tests",
        eval_config={"tests": [
            "assert add_item('a') == ['a']",
            "assert add_item('b') == ['b']",
            "x = [1]\nassert add_item(2, x) == [1, 2] and x == [1, 2]",
        ]},
    ),
    dict(
        task_key="BF-03", name="Binary search hang", category="bug_fixing", difficulty="advanced", split="holdout",
        description="This binary search hangs on some inputs. Fix it so it returns the index of target in the sorted "
        "list xs, or -1 if it's absent. Keep the name.\n\ndef binary_search(xs, target):\n    lo, hi = 0, len(xs) - 1\n"
        "    while lo < hi:\n        mid = (lo + hi) // 2\n        if xs[mid] < target:\n            lo = mid\n"
        "        else:\n            hi = mid\n    return lo if xs and xs[lo] == target else -1\n\n" + CODE_RULE,
        reference_answer="```python\ndef binary_search(xs, target):\n    lo, hi = 0, len(xs) - 1\n    while lo <= hi:\n"
        "        mid = (lo + hi) // 2\n        if xs[mid] == target:\n            return mid\n        if xs[mid] < target:\n"
        "            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n```",
        acceptance_criteria="All unit tests pass within the time limit.", eval_method="unit_tests",
        eval_config={"tests": [
            "assert binary_search([1,3,5,7,9], 7) == 3",
            "assert binary_search([1,3,5,7,9], 1) == 0",
            "assert binary_search([1,3,5,7,9], 9) == 4",
            "assert binary_search([1,3,5,7,9], 4) == -1",
            "assert binary_search([], 4) == -1",
        ]},
    ),
    # ---------------- Data analysis ----------------
    dict(
        task_key="DA-01", name="Regional revenue", category="data_analysis", difficulty="beginner",
        description="Revenue is units x unit_price. What is the total revenue for the West region?\n\n" + SALES_CSV
        + "\n\nGive the number only, without a currency sign. " + FA,
        input_data=SALES_CSV, reference_answer="FINAL ANSWER: 1890",
        acceptance_criteria="Within 0.01 of 1890.", eval_method="numeric", eval_config={"value": 1890, "tolerance": 0.01},
    ),
    dict(
        task_key="DA-02", name="Median order size", category="data_analysis", difficulty="intermediate", split="holdout",
        description="Order sizes for one week were: 12, 7, 31, 7, 19, 24, 3, 15. What is the median order size? "
        "Give the number only. " + FA,
        reference_answer="FINAL ANSWER: 13.5", acceptance_criteria="Within 0.01 of 13.5.",
        eval_method="numeric", eval_config={"value": 13.5, "tolerance": 0.01},
    ),
    # ---------------- Mathematical reasoning ----------------
    dict(
        task_key="MR-01", name="Compound interest", category="mathematical_reasoning", difficulty="beginner",
        description="$1,000 is invested at 5% interest compounded once a year. What is it worth after 3 years? "
        "Round to the cent and give the number only. " + FA,
        reference_answer="FINAL ANSWER: 1157.63", acceptance_criteria="Within 0.01 of 1157.63.",
        eval_method="numeric", eval_config={"value": 1157.63, "tolerance": 0.01},
    ),
    dict(
        task_key="MR-02", name="Two trains", category="mathematical_reasoning", difficulty="intermediate",
        description="Train A leaves a station at 9:00 at 80 km/h. Train B leaves the same station on the same track "
        "at 10:00 at 120 km/h. How many hours after 9:00 does B catch A? Give the number only. " + FA,
        reference_answer="FINAL ANSWER: 3", acceptance_criteria="Within 0.01 of 3.",
        eval_method="numeric", eval_config={"value": 3, "tolerance": 0.01},
    ),
    dict(
        task_key="MR-03", name="Dice probability", category="mathematical_reasoning", difficulty="intermediate", split="holdout",
        description="Two fair six-sided dice are rolled. What is the probability that the sum is 8? Give a decimal "
        "rounded to 4 places. " + FA,
        reference_answer="FINAL ANSWER: 0.1389", acceptance_criteria="Within 0.001 of 5/36.",
        eval_method="numeric", eval_config={"value": 0.138889, "tolerance": 0.001},
    ),
    # ---------------- Logical reasoning ----------------
    dict(
        task_key="LR-01", name="Seating order", category="logical_reasoning", difficulty="intermediate",
        description="Ana, Ben, Cy and Dee sit in a row of four seats numbered 1 to 4 from left to right. Ben is in "
        "seat 1 or seat 4. Cy sits directly to the right of Ana. Dee is not next to Ben. Ana is not in seat 1. "
        "Who sits in seat 2? Give the name only. " + FA,
        reference_answer="FINAL ANSWER: Ana", acceptance_criteria="Exactly 'Ana'. Both valid seatings put Ana in seat 2.",
        eval_method="exact_match", eval_config={"answer": "Ana"},
    ),
    dict(
        task_key="LR-02", name="Knights and knaves", category="logical_reasoning", difficulty="advanced", split="holdout",
        description="Knights always tell the truth and knaves always lie. A says: 'B is a knave.' B says: 'A and C "
        "are the same kind.' C says nothing. Is C a knight or a knave? Answer with one word, knight or knave. " + FA,
        reference_answer="FINAL ANSWER: knave", acceptance_criteria="Exactly 'knave'.",
        eval_method="exact_match", eval_config={"answer": "knave"},
    ),
    # ---------------- Document summarization ----------------
    dict(
        task_key="SUM-01", name="Memo summary", category="document_summarization", difficulty="beginner",
        description="Summarize this memo for customers in no more than 50 words. Keep every fact that affects them.\n\n"
        + MEMO + "\n\n" + FA,
        input_data=MEMO,
        reference_answer="FINAL ANSWER: From 1 July, orders are handled by our Sacramento site after the Reno warehouse "
        "closes on 30 June. Nevada deliveries will take 3 days instead of 2. We'll email details on 1 June.",
        acceptance_criteria="Mentions the closure, the Sacramento handover, the 2 to 3 day change for Nevada, and stays "
        "under 50 words. Leaves out internal cost figures.",
        eval_method="judge", eval_config={"max_words": 50},
    ),
    dict(
        task_key="SUM-02", name="Memo key facts", category="document_summarization", difficulty="intermediate",
        description="Summarize this memo for the finance team in 2 to 3 sentences. Include the closure date, the "
        "number of staff affected and the annual saving.\n\n" + MEMO + "\n\n" + FA,
        input_data=MEMO,
        reference_answer="FINAL ANSWER: The Reno warehouse closes on 30 June and its 14 staff are offered roles in "
        "Sacramento. The move saves about $410,000 a year.",
        acceptance_criteria="Contains 30 June, 14 and 410,000.", eval_method="contains_all",
        eval_config={"terms": [["30 June", "June 30"], ["14"], ["410,000", "410000", "410k", "$410K", "410 thousand"]]},
    ),
    # ---------------- Information extraction ----------------
    dict(
        task_key="IE-01", name="Invoice fields", category="information_extraction", difficulty="beginner",
        description="Extract these fields from the invoice as JSON: invoice_number (string), customer (string), "
        "total (number), currency (string, 3-letter code), due_date (YYYY-MM-DD).\n\n" + INVOICE
        + "\n\nPut the JSON object in a ```json code block.",
        input_data=INVOICE,
        reference_answer='```json\n{"invoice_number":"INV-20931","customer":"Northwind Traders","total":5220,'
        '"currency":"GBP","due_date":"2026-04-13"}\n```',
        acceptance_criteria="Valid JSON matching the schema, with every field correct.", eval_method="json_schema",
        eval_config={
            "schema": {"type": "object", "required": ["invoice_number", "customer", "total", "currency", "due_date"],
                       "properties": {"invoice_number": {"type": "string"}, "customer": {"type": "string"},
                                      "total": {"type": "number"}, "currency": {"type": "string"},
                                      "due_date": {"type": "string"}}},
            "expected": {"invoice_number": "INV-20931", "customer": "Northwind Traders", "total": 5220,
                         "currency": "GBP", "due_date": "2026-04-13"},
        },
    ),
    dict(
        task_key="IE-02", name="Line items", category="information_extraction", difficulty="intermediate",
        description="Extract the invoice's line items as a JSON array of objects with description (string), quantity "
        "(integer) and amount (number, the line total).\n\n" + INVOICE + "\n\nPut the JSON array in a ```json code block.",
        input_data=INVOICE,
        reference_answer='```json\n[{"description":"Annual support plan","quantity":3,"amount":3600},'
        '{"description":"Onboarding workshop","quantity":1,"amount":750}]\n```',
        acceptance_criteria="Two items with the right quantities and amounts.", eval_method="json_schema",
        eval_config={
            "schema": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "object",
                       "required": ["description", "quantity", "amount"],
                       "properties": {"description": {"type": "string", "minLength": 1},
                                      "quantity": {"type": "integer"}, "amount": {"type": "number"}}}},
            "expected_items": [{"quantity": 3, "amount": 3600}, {"quantity": 1, "amount": 750}],
        },
    ),
    dict(
        task_key="IE-03", name="Log incident fields", category="information_extraction", difficulty="advanced", split="holdout",
        description="From this log, extract every request id that produced at least one ERROR line, as a JSON object "
        "{\"error_request_ids\": [...]} with the ids sorted alphabetically.\n\n" + APP_LOG
        + "\n\nPut the JSON object in a ```json code block.",
        input_data=APP_LOG, reference_answer='```json\n{"error_request_ids":["a1","c3"]}\n```',
        acceptance_criteria="Exactly [a1, c3].", eval_method="json_schema",
        eval_config={"schema": {"type": "object", "required": ["error_request_ids"]},
                     "expected": {"error_request_ids": ["a1", "c3"]}},
    ),
    # ---------------- SQL generation ----------------
    dict(
        task_key="SQL-01", name="Orders per customer", category="sql_generation", difficulty="beginner",
        description="Schema:\n" + SQL_SCHEMA_TEXT + "\n\nReturn each customer's name and how many orders they placed, "
        "including customers with no orders, as columns name, order_count, sorted by name. " + SQL_RULE,
        reference_answer="```sql\nSELECT c.name, COUNT(o.id) AS order_count FROM customers c LEFT JOIN orders o "
        "ON o.customer_id = c.id GROUP BY c.id ORDER BY c.name;\n```",
        acceptance_criteria="Result rows match exactly, in order.", eval_method="sql_result",
        eval_config={"setup": SQL_SETUP, "expected": [["Acme", 3], ["Globex", 1], ["Initech", 2], ["Umbrella", 0]],
                     "ordered": True},
    ),
    dict(
        task_key="SQL-02", name="Top product by revenue", category="sql_generation", difficulty="intermediate",
        description="Schema:\n" + SQL_SCHEMA_TEXT + "\n\nRevenue is quantity * unit_price. Return the single product "
        "with the highest total revenue, as columns product, revenue. " + SQL_RULE,
        reference_answer="```sql\nSELECT product, SUM(quantity*unit_price) AS revenue FROM orders GROUP BY product "
        "ORDER BY revenue DESC LIMIT 1;\n```",
        acceptance_criteria="One row: Gizmo, 330.", eval_method="sql_result",
        eval_config={"setup": SQL_SETUP, "expected": [["Gizmo", 330.0]], "ordered": True},
    ),
    dict(
        task_key="SQL-03", name="Monthly US revenue", category="sql_generation", difficulty="advanced", split="holdout",
        description="Schema:\n" + SQL_SCHEMA_TEXT + "\n\nordered_on is an ISO date string. Return total revenue "
        "(quantity * unit_price) from customers in the US for each month, as columns month (YYYY-MM) and revenue, "
        "sorted by month. " + SQL_RULE,
        reference_answer="```sql\nSELECT substr(o.ordered_on,1,7) AS month, SUM(o.quantity*o.unit_price) AS revenue "
        "FROM orders o JOIN customers c ON c.id = o.customer_id WHERE c.country = 'US' GROUP BY month ORDER BY month;\n```",
        acceptance_criteria="Rows 2026-01 105, 2026-02 185, 2026-03 220.", eval_method="sql_result",
        eval_config={"setup": SQL_SETUP, "expected": [["2026-01", 105.0], ["2026-02", 185.0], ["2026-03", 220.0]],
                     "ordered": True},
    ),
    # ---------------- Product management ----------------
    dict(
        task_key="PM-01", name="RICE ranking", category="product_management", difficulty="intermediate",
        description="RICE score = reach x impact x confidence / effort. Which feature has the highest score?\n"
        "Bulk export: reach 2000, impact 1, confidence 0.8, effort 2\n"
        "SSO login: reach 500, impact 3, confidence 0.9, effort 3\n"
        "Dark mode: reach 4000, impact 0.5, confidence 1.0, effort 1\n"
        "Audit log: reach 300, impact 2, confidence 0.5, effort 1\n"
        "Give the feature name exactly as written. " + FA,
        reference_answer="FINAL ANSWER: Dark mode", acceptance_criteria="Exactly 'Dark mode' (score 2000).",
        eval_method="exact_match", eval_config={"answer": "Dark mode"},
    ),
    dict(
        task_key="PM-02", name="Problem statement", category="product_management", difficulty="advanced",
        description="Support tickets show that 38% of new users abandon setup at the 'connect data source' step, and "
        "most of them mention not knowing which credentials to use. Write a problem statement of no more than 80 words "
        "for this, naming the user, the problem, the evidence and how success would be measured. " + FA,
        reference_answer="FINAL ANSWER: New users setting up their first workspace can't tell which credentials the "
        "'connect data source' step needs, and 38% abandon setup there, according to support tickets. Success means "
        "fewer abandons at this step, measured as the step's completion rate.",
        acceptance_criteria="Names the user, the problem, the 38% evidence and a measurable success metric.",
        eval_method="judge", eval_config={"max_words": 80},
    ),
    # ---------------- Business decision-making ----------------
    dict(
        task_key="BD-01", name="Build or buy", category="business_decision", difficulty="advanced",
        description="A 40-person company needs an internal search tool. Building it takes 2 engineers 3 months "
        "(fully loaded cost $15,000 per engineer-month) plus $1,000 a month to run. Buying costs $2,500 a month. "
        "Recommend build or buy over a 2-year horizon in no more than 100 words, showing the numbers behind it. " + FA,
        reference_answer="FINAL ANSWER: Buy. Building costs $90,000 up front plus $24,000 to run over 2 years, "
        "$114,000 in total. Buying costs $60,000 over 2 years and ships now. Building only wins if it is used well "
        "beyond 5 years, before counting maintenance.",
        acceptance_criteria="Recommends buy, with correct totals ($114,000 vs $60,000).",
        eval_method="judge", eval_config={"max_words": 100},
    ),
    dict(
        task_key="BD-02", name="Break-even volume", category="business_decision", difficulty="intermediate",
        description="A product has fixed costs of $48,000 a month, sells for $120 a unit and costs $72 a unit to make. "
        "How many units a month must it sell to break even? Give the number only. " + FA,
        reference_answer="FINAL ANSWER: 1000", acceptance_criteria="Exactly 1000.",
        eval_method="numeric", eval_config={"value": 1000, "tolerance": 0.5},
    ),
    # ---------------- Engineering log analysis ----------------
    dict(
        task_key="LOG-01", name="Count errors", category="log_analysis", difficulty="beginner",
        description="How many ERROR lines are in this log? Give the number only.\n\n" + APP_LOG + "\n\n" + FA,
        input_data=APP_LOG, reference_answer="FINAL ANSWER: 4", acceptance_criteria="Exactly 4.",
        eval_method="numeric", eval_config={"value": 4, "tolerance": 0},
    ),
    dict(
        task_key="LOG-02", name="First failing service", category="log_analysis", difficulty="intermediate",
        description="This deploy was rolled back. Which service failed first and caused the rollback? Give the "
        "service name exactly as it appears in the log.\n\n" + DEPLOY_LOG + "\n\n" + FA,
        input_data=DEPLOY_LOG, reference_answer="FINAL ANSWER: search-service",
        acceptance_criteria="Exactly 'search-service'.", eval_method="exact_match",
        eval_config={"answer": "search-service"},
    ),
    dict(
        task_key="LOG-03", name="Incident root cause", category="log_analysis", difficulty="expert",
        description="Explain the likely root cause of the checkout failures in this log, and what to check next, in "
        "no more than 80 words.\n\n" + APP_LOG + "\n\n" + FA,
        input_data=APP_LOG,
        reference_answer="FINAL ANSWER: The payments service is timing out on its upstream call after 3000 ms. The "
        "gateway then returns 502s and orders fail to reserve stock. The inventory cache miss is a warning, not the "
        "cause. Check the payment provider's status and latency, and the 3000 ms timeout setting.",
        acceptance_criteria="Identifies the payments upstream timeout as the cause and the 502s as a symptom.",
        eval_method="judge", eval_config={"max_words": 80},
    ),
    # ---------------- Financial analysis ----------------
    dict(
        task_key="FA-01", name="Gross margin", category="financial_analysis", difficulty="beginner",
        description="Revenue was $2,400,000 and cost of goods sold was $1,560,000. What is the gross margin as a "
        "percentage? Give the number only, rounded to one decimal place. " + FA,
        reference_answer="FINAL ANSWER: 35.0", acceptance_criteria="Within 0.05 of 35.",
        eval_method="numeric", eval_config={"value": 35.0, "tolerance": 0.05},
    ),
    dict(
        task_key="FA-02", name="Margin trend", category="financial_analysis", difficulty="advanced",
        description="Quarterly revenue went 1.0M, 1.2M, 1.5M, 1.9M while operating margin went 12%, 10%, 7%, 4%. "
        "In no more than 80 words, explain what this suggests and the first two things you would investigate. " + FA,
        reference_answer="FINAL ANSWER: Revenue is growing fast but costs are growing faster, so each extra dollar "
        "earns less. Operating profit is flat or falling: 120k, 120k, 105k, 76k. Investigate which cost lines are "
        "growing fastest, and whether discounts or a cheaper customer mix are driving the growth.",
        acceptance_criteria="Notes that costs outgrow revenue and profit is flat or falling, with two sensible checks.",
        eval_method="judge", eval_config={"max_words": 80},
    ),
]

# Fill defaults.
for t in TASKS:
    t.setdefault("split", "dev")
    t.setdefault("input_data", "")
    t.setdefault("expected_outcome", t["acceptance_criteria"])
    t.setdefault("max_time_s", 900)
    t.setdefault("max_cost_usd", 0.25)
