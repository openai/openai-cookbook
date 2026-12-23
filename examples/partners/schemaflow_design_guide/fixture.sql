-- Synthetic rows. Use only inside the private PostgreSQL rehearsal.
CREATE SCHEMA ods;
CREATE SCHEMA core;
CREATE TABLE ods.ods_customer_profile (customer_id integer PRIMARY KEY);
CREATE TABLE core.dim_customer (
  customer_id integer NOT NULL, loyalty_tier text, is_current boolean NOT NULL
);
INSERT INTO ods.ods_customer_profile VALUES (1), (2), (3), (4);
INSERT INTO core.dim_customer VALUES
  (1, 'Bronze', false), (1, 'Gold', true), (2, 'Silver', false),
  (4, NULL, true), (5, 'Platinum', true);
