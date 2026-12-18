-- Connect to the local RetailAnalytics SQL Server using the retail_agent login.
SELECT TOP (10)
    product_name,
    department,
    total_orders,
    total_reorders,
    reorder_ratio
FROM [RetailAnalytics].[analytics].[gold_product_performance]
ORDER BY total_orders DESC, product_id;
