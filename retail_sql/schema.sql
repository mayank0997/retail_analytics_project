IF OBJECT_ID('analytics.gold_customer_features', 'U') IS NULL
CREATE TABLE analytics.gold_customer_features (
    user_id int PRIMARY KEY,
    total_orders int NOT NULL CHECK (total_orders > 0),
    total_products int NOT NULL,
    distinct_products int NOT NULL,
    avg_basket_size float NOT NULL,
    max_basket_size int NOT NULL,
    reorder_ratio float NOT NULL CHECK (reorder_ratio BETWEEN 0 AND 1),
    distinct_aisles int NOT NULL,
    distinct_departments int NOT NULL,
    avg_days_between_orders float NOT NULL,
    max_days_between_orders float NOT NULL
);

IF OBJECT_ID('analytics.gold_customer_segment_profiles', 'U') IS NULL
CREATE TABLE analytics.gold_customer_segment_profiles (
    cluster int PRIMARY KEY,
    segment nvarchar(100) NOT NULL,
    customers int NOT NULL,
    share_pct float NOT NULL,
    total_orders float NOT NULL,
    avg_basket_size float NOT NULL,
    reorder_ratio float NOT NULL,
    mean_silhouette_sq float NOT NULL,
    negative_pct float NOT NULL,
    UNIQUE (cluster, segment)
);

IF OBJECT_ID('analytics.gold_customer_segments', 'U') IS NULL
CREATE TABLE analytics.gold_customer_segments (
    user_id int PRIMARY KEY REFERENCES analytics.gold_customer_features (user_id),
    cluster int NOT NULL,
    segment nvarchar(100) NOT NULL,
    silhouette_sq float NOT NULL,
    FOREIGN KEY (cluster, segment)
        REFERENCES analytics.gold_customer_segment_profiles (cluster, segment)
);

IF OBJECT_ID('analytics.gold_department_performance', 'U') IS NULL
CREATE TABLE analytics.gold_department_performance (
    department_id int PRIMARY KEY,
    department nvarchar(100) NOT NULL UNIQUE,
    distinct_products int NOT NULL CHECK (distinct_products > 0),
    total_orders bigint NOT NULL CHECK (total_orders > 0),
    total_order_lines bigint NOT NULL, CHECK (total_order_lines >= total_orders),
    total_reorders bigint NOT NULL, CHECK (total_reorders BETWEEN 0 AND total_order_lines),
    reorder_ratio float NOT NULL CHECK (reorder_ratio BETWEEN 0 AND 1),
    UNIQUE (department_id, department)
);

IF OBJECT_ID('analytics.gold_product_performance', 'U') IS NULL
CREATE TABLE analytics.gold_product_performance (
    product_id int PRIMARY KEY,
    product_name nvarchar(512) NOT NULL,
    department_id int NOT NULL,
    department nvarchar(100) NOT NULL,
    aisle nvarchar(100) NOT NULL,
    total_orders bigint NOT NULL CHECK (total_orders > 0),
    total_reorders bigint NOT NULL, CHECK (total_reorders BETWEEN 0 AND total_orders),
    reorder_ratio float NOT NULL CHECK (reorder_ratio BETWEEN 0 AND 1),
    FOREIGN KEY (department_id, department)
        REFERENCES analytics.gold_department_performance (department_id, department)
);

IF OBJECT_ID('analytics.gold_basket_summary', 'U') IS NULL
CREATE TABLE analytics.gold_basket_summary (
    basket_size int PRIMARY KEY CHECK (basket_size > 0),
    total_orders bigint NOT NULL CHECK (total_orders > 0),
    share_pct float NOT NULL CHECK (share_pct > 0 AND share_pct <= 100)
);
