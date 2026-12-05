-- ============================================================================
-- DataVigil — RDS/Aurora PostgreSQL ETL demo schema
-- Deploy:  psql -h <rds-endpoint> -U <user> -d <db> -f etl_demo_setup.sql
--
-- Creates schema `etl` mirroring the etl_*.csv sample files exactly, so the
-- same pipelines run File->Table (CSV -> these tables), Table->Table
-- (src_* -> tgt_*), or Table->File. Source tables carry the same planted
-- dirty rows as etl_orders_raw.csv: one duplicate order_id, negative and
-- zero quantities, a CANCELLED row, an unknown customer (C999) and an
-- unknown product (SKU-999). Target tables are created empty with typed
-- columns — real marts you INSERT into (if_exists=append) rather than
-- tables pandas infers.
-- ============================================================================

BEGIN;
DROP SCHEMA IF EXISTS etl CASCADE;
CREATE SCHEMA etl;
SET search_path = etl;

-- ---------------------------------------------------------------------------
-- Dimensions (lookup / joiner references)
-- ---------------------------------------------------------------------------
CREATE TABLE ref_customers (
    cust_id       VARCHAR(10) PRIMARY KEY,
    cust_name     VARCHAR(60),
    region        VARCHAR(10),
    segment       VARCHAR(10),
    contact_email VARCHAR(120)          -- PII: classifier flags this
);
INSERT INTO ref_customers VALUES
 ('C001','Acme Retail','North','Gold','ops@acmeretail.example.com'),
 ('C002','BestBuy Wholesale','North','Silver','orders@bestbuyw.example.com'),
 ('C003','Corner Store','South','Bronze','cornerstore@example.com'),
 ('C004','Delta Mart','South','Gold','buy@deltamart.example.com'),
 ('C005','East Emporium','East','Silver','sales@eastemporium.example.com'),
 ('C006','Fairway Foods','East','Bronze','supply@fairwayfoods.example.com'),
 ('C007','Green Grocers','West','Gold','it@greengrocers.example.com'),
 ('C008','Harbor Hub','West','Silver','admin@harborhub.example.com');

CREATE TABLE ref_products (
    sku          VARCHAR(10) PRIMARY KEY,
    product_name VARCHAR(60),
    category     VARCHAR(20),
    unit_cost    NUMERIC(10,2)
);
INSERT INTO ref_products VALUES
 ('SKU-100','Wireless Mouse','Electronics',12.00),
 ('SKU-101','Keyboard','Electronics',25.00),
 ('SKU-102','USB-C Cable','Electronics',4.00),
 ('SKU-200','Office Chair','Furniture',80.00),
 ('SKU-201','Desk Lamp','Furniture',18.00),
 ('SKU-300','Coffee Beans 1kg','Grocery',9.00),
 ('SKU-301','Green Tea 20ct','Grocery',3.50),
 ('SKU-302','Water Bottle','Kitchen',6.00);

-- ---------------------------------------------------------------------------
-- Facts — src_orders carries the planted dirty rows
-- ---------------------------------------------------------------------------
CREATE TABLE src_orders (
    order_id    VARCHAR(10),
    cust_id     VARCHAR(10),
    sku         VARCHAR(10),
    qty         INT,
    unit_price  NUMERIC(10,2),
    order_date  DATE,
    status      VARCHAR(12),
    channel     VARCHAR(10)
);
INSERT INTO src_orders VALUES
 ('O-1001','C001','SKU-100', 5, 29.99,'2024-08-01','SHIPPED','web'),
 ('O-1002','C002','SKU-200', 2,149.50,'2024-08-01','SHIPPED','store'),
 ('O-1003','C003','SKU-102',20,  9.99,'2024-08-02','SHIPPED','web'),
 ('O-1004','C004','SKU-201', 3, 39.99,'2024-08-02','PENDING','store'),
 ('O-1005','C001','SKU-300',10, 14.99,'2024-08-03','SHIPPED','web'),
 ('O-1006','C005','SKU-101', 4, 59.99,'2024-08-03','SHIPPED','partner'),
 ('O-1007','C006','SKU-302',25, 11.99,'2024-08-04','SHIPPED','store'),
 ('O-1008','C007','SKU-200', 1,149.50,'2024-08-04','SHIPPED','web'),
 ('O-1002','C002','SKU-200', 2,149.50,'2024-08-01','SHIPPED','store'),  -- exact dup
 ('O-1010','C003','SKU-100',-2, 29.99,'2024-08-05','SHIPPED','web'),    -- negative qty
 ('O-1011','C004','SKU-102', 0,  9.99,'2024-08-05','SHIPPED','web'),    -- zero qty
 ('O-1012','C005','SKU-301', 6,  7.99,'2024-08-06','CANCELLED','web'),  -- cancelled
 ('O-1013','C999','SKU-100', 3, 29.99,'2024-08-06','SHIPPED','web'),    -- unknown cust
 ('O-1014','C006','SKU-999', 2, 19.99,'2024-08-07','SHIPPED','store'),  -- unknown sku
 ('O-1015','C007','SKU-101', 8, 59.99,'2024-08-07','PENDING','web'),
 ('O-1016','C008','SKU-300',15, 14.99,'2024-08-08','SHIPPED','partner'),
 ('O-1017','C001','SKU-102',50,  9.99,'2024-08-08','SHIPPED','web'),
 ('O-1018','C003','SKU-201', 2, 39.99,'2024-08-09','SHIPPED','store'),
 ('O-1019','C004','SKU-302',30, 11.99,'2024-08-09','PENDING','web'),
 ('O-1020','C008','SKU-200', 4,149.50,'2024-08-10','SHIPPED','store');

CREATE TABLE src_returns (
    return_id VARCHAR(10) PRIMARY KEY,
    order_id  VARCHAR(10),
    sku       VARCHAR(10),
    qty       INT,
    reason    VARCHAR(40)
);
INSERT INTO src_returns VALUES
 ('R-501','O-1002','SKU-200',1,'damaged'),
 ('R-502','O-1005','SKU-300',2,'wrong item'),
 ('R-503','O-1007','SKU-302',5,'defective'),
 ('R-504','O-1016','SKU-300',1,'changed mind'),
 ('R-505','O-1020','SKU-200',1,'arrived late');

CREATE TABLE src_wide_sales (
    sales_date DATE,
    web        NUMERIC(12,2),
    store      NUMERIC(12,2),
    partner    NUMERIC(12,2)
);
INSERT INTO src_wide_sales VALUES
 ('2024-08-01',149.95,299.00,   0.00),
 ('2024-08-02',199.80,119.97,   0.00),
 ('2024-08-03',389.86,  0.00, 239.96),
 ('2024-08-04',149.50,299.75,   0.00),
 ('2024-08-05',  0.00,  0.00,   0.00),
 ('2024-08-06', 89.97,  0.00,   0.00),
 ('2024-08-07',479.92, 39.98,   0.00),
 ('2024-08-08',499.50,  0.00, 224.85),
 ('2024-08-09',359.70, 79.98,   0.00),
 ('2024-08-10',  0.00,598.00,   0.00);

-- ---------------------------------------------------------------------------
-- Targets — empty typed marts the ETL pipelines write into
-- (use if_exists=append; if_exists=replace also works and recreates them)
-- ---------------------------------------------------------------------------
-- orders_mart pipeline: region+segment revenue rollup from valid orders
CREATE TABLE tgt_sales_mart (
    region        VARCHAR(10),
    segment       VARCHAR(10),
    total_revenue NUMERIC(14,2),
    n_orders      INT
);

-- rejects output: rows routed out by the qty<=0 rule group
CREATE TABLE tgt_rejects (
    order_id    VARCHAR(10),
    cust_id     VARCHAR(10),
    sku         VARCHAR(10),
    qty         INT,
    unit_price  NUMERIC(10,2),
    order_date  DATE,
    status      VARCHAR(12),
    channel     VARCHAR(10)
);

-- net_movement pipeline: sales qty minus returns per sku
CREATE TABLE tgt_net_units (
    sku        VARCHAR(10),
    net_units  BIGINT
);

-- channel_pivot pipeline: date x channel matrix
CREATE TABLE tgt_channel_pivot (
    sales_date DATE,
    web        NUMERIC(12,2),
    store      NUMERIC(12,2),
    partner    NUMERIC(12,2)
);

COMMIT;

-- ============================================================================
-- Verify:  psql -c "SELECT * FROM etl.src_orders LIMIT 3"
-- ============================================================================
