-- ============================================================================
-- PayFlow Payment Gateway Integration Platform - MySQL 8.x Database Schema & Dump
-- ============================================================================

CREATE DATABASE IF NOT EXISTS `payment_db`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

-- Recommended MySQL user setup (run as MySQL root/admin):
-- CREATE USER IF NOT EXISTS 'payment_user'@'localhost' IDENTIFIED BY 'your_password';
-- GRANT ALL PRIVILEGES ON payment_db.* TO 'payment_user'@'localhost';
-- FLUSH PRIVILEGES;

USE `payment_db`;

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- ----------------------------------------------------------------------------
-- Django Core Auth User Table (Referenced by Gateway Models)
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `auth_user`;
CREATE TABLE `auth_user` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `password` VARCHAR(128) NOT NULL,
  `last_login` DATETIME(6) NULL,
  `is_superuser` TINYINT(1) NOT NULL,
  `username` VARCHAR(150) NOT NULL,
  `first_name` VARCHAR(150) NOT NULL,
  `last_name` VARCHAR(150) NOT NULL,
  `email` VARCHAR(254) NOT NULL,
  `is_staff` TINYINT(1) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `date_joined` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_paymenttransaction
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_paymenttransaction`;
CREATE TABLE `gateway_paymenttransaction` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `transaction_id` VARCHAR(100) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `currency` VARCHAR(3) NOT NULL DEFAULT 'INR',
  `payment_method` VARCHAR(20) NOT NULL,
  `status` VARCHAR(20) NOT NULL DEFAULT 'pending',
  `description` LONGTEXT NOT NULL,
  `gateway_response` LONGTEXT NOT NULL,
  `gateway_transaction_id` VARCHAR(100) NOT NULL,
  `card_last_four` VARCHAR(4) NOT NULL,
  `card_type` VARCHAR(20) NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `completed_at` DATETIME(6) NULL,
  `user_id` INT NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `transaction_id` (`transaction_id`),
  KEY `gateway_paymenttransaction_user_id_idx` (`user_id`),
  KEY `gateway_paymenttransaction_status_idx` (`status`),
  KEY `gateway_paymenttransaction_created_at_idx` (`created_at`),
  CONSTRAINT `gateway_paymenttransaction_user_id_fk`
    FOREIGN KEY (`user_id`) REFERENCES `auth_user` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_refund
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_refund`;
CREATE TABLE `gateway_refund` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `refund_id` VARCHAR(100) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `reason` LONGTEXT NOT NULL,
  `status` VARCHAR(20) NOT NULL DEFAULT 'pending',
  `gateway_response` LONGTEXT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `completed_at` DATETIME(6) NULL,
  `transaction_id` BIGINT NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `refund_id` (`refund_id`),
  KEY `gateway_refund_transaction_id_idx` (`transaction_id`),
  CONSTRAINT `gateway_refund_transaction_id_fk`
    FOREIGN KEY (`transaction_id`) REFERENCES `gateway_paymenttransaction` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_customer
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_customer`;
CREATE TABLE `gateway_customer` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `stripe_customer_id` VARCHAR(100) NOT NULL,
  `razorpay_customer_id` VARCHAR(100) NOT NULL,
  `default_payment_method` VARCHAR(20) NOT NULL,
  `billing_address` LONGTEXT NOT NULL,
  `shipping_address` LONGTEXT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `user_id` INT NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `user_id` (`user_id`),
  CONSTRAINT `gateway_customer_user_id_fk`
    FOREIGN KEY (`user_id`) REFERENCES `auth_user` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_subscription
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_subscription`;
CREATE TABLE `gateway_subscription` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `subscription_id` VARCHAR(100) NOT NULL,
  `plan_name` VARCHAR(100) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `currency` VARCHAR(3) NOT NULL DEFAULT 'INR',
  `status` VARCHAR(20) NOT NULL DEFAULT 'active',
  `start_date` DATETIME(6) NOT NULL,
  `end_date` DATETIME(6) NOT NULL,
  `cancellation_date` DATETIME(6) NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `user_id` INT NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `subscription_id` (`subscription_id`),
  KEY `gateway_subscription_user_id_idx` (`user_id`),
  CONSTRAINT `gateway_subscription_user_id_fk`
    FOREIGN KEY (`user_id`) REFERENCES `auth_user` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_invoice
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_invoice`;
CREATE TABLE `gateway_invoice` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `invoice_number` VARCHAR(50) NOT NULL,
  `invoice_date` DATETIME(6) NOT NULL,
  `due_date` DATETIME(6) NOT NULL,
  `total_amount` DECIMAL(12,2) NOT NULL,
  `tax_amount` DECIMAL(12,2) NOT NULL DEFAULT 0.00,
  `discount_amount` DECIMAL(12,2) NOT NULL DEFAULT 0.00,
  `is_paid` TINYINT(1) NOT NULL DEFAULT 0,
  `pdf_file` VARCHAR(100) NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `customer_id` BIGINT NOT NULL,
  `transaction_id` BIGINT NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `invoice_number` (`invoice_number`),
  KEY `gateway_invoice_customer_id_idx` (`customer_id`),
  KEY `gateway_invoice_transaction_id_idx` (`transaction_id`),
  CONSTRAINT `gateway_invoice_customer_id_fk`
    FOREIGN KEY (`customer_id`) REFERENCES `gateway_customer` (`id`) ON DELETE CASCADE,
  CONSTRAINT `gateway_invoice_transaction_id_fk`
    FOREIGN KEY (`transaction_id`) REFERENCES `gateway_paymenttransaction` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_webhooklog
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_webhooklog`;
CREATE TABLE `gateway_webhooklog` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `event_type` VARCHAR(100) NOT NULL,
  `payload` LONGTEXT NOT NULL,
  `headers` LONGTEXT NOT NULL,
  `status` VARCHAR(20) NOT NULL DEFAULT 'received',
  `processed_at` DATETIME(6) NULL,
  `error_message` LONGTEXT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `gateway_webhooklog_created_at_idx` (`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Table: gateway_paymentsettings
-- ----------------------------------------------------------------------------
DROP TABLE IF EXISTS `gateway_paymentsettings`;
CREATE TABLE `gateway_paymentsettings` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `gateway_name` VARCHAR(50) NOT NULL,
  `api_key` VARCHAR(200) NOT NULL,
  `api_secret` VARCHAR(200) NOT NULL,
  `webhook_secret` VARCHAR(200) NOT NULL,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Seed Sample Records
-- ----------------------------------------------------------------------------
INSERT INTO `auth_user` (`id`, `password`, `last_login`, `is_superuser`, `username`, `first_name`, `last_name`, `email`, `is_staff`, `is_active`, `date_joined`)
VALUES
  (1, 'pbkdf2_sha256$1000000$sample$placeholderhash', NULL, 0, 'demo_user', 'Demo', 'Merchant', 'demo@payflow.local', 0, 1, NOW(6));

INSERT INTO `gateway_customer` (`id`, `stripe_customer_id`, `razorpay_customer_id`, `default_payment_method`, `billing_address`, `shipping_address`, `created_at`, `updated_at`, `user_id`)
VALUES
  (1, 'cus_demo_stripe_01', 'cust_demo_rzp_01', 'credit_card', 'Bengaluru, Karnataka, India', 'Bengaluru, Karnataka, India', NOW(6), NOW(6), 1);

INSERT INTO `gateway_paymentsettings` (`id`, `gateway_name`, `api_key`, `api_secret`, `webhook_secret`, `is_active`, `created_at`, `updated_at`)
VALUES
  (1, 'razorpay', 'rzp_test_sandbox', 'rzp_secret_sandbox', 'rzp_webhook_sandbox', 1, NOW(6), NOW(6)),
  (2, 'stripe', 'pk_test_sandbox', 'sk_test_sandbox', 'whsec_sandbox', 1, NOW(6), NOW(6)),
  (3, 'paypal', 'paypal_client_sandbox', 'paypal_secret_sandbox', 'paypal_webhook_sandbox', 1, NOW(6), NOW(6));

INSERT INTO `gateway_paymenttransaction` (`id`, `transaction_id`, `amount`, `currency`, `payment_method`, `status`, `description`, `gateway_response`, `gateway_transaction_id`, `card_last_four`, `card_type`, `created_at`, `updated_at`, `completed_at`, `user_id`)
VALUES
  (1, 'TXN-20261203100000-DEMO0001', 2499.00, 'INR', 'credit_card', 'completed', 'Pro Plan Annual Upgrade', '{"gateway":"razorpay","mode":"sandbox"}', 'order_rzp_DEMO0001', '1111', 'Visa', NOW(6), NOW(6), NOW(6), 1),
  (2, 'TXN-20261203100500-DEMO0002', 799.00, 'INR', 'upi', 'completed', 'Monthly SaaS Invoice', '{"gateway":"razorpay","mode":"sandbox"}', 'order_rzp_DEMO0002', '', '', NOW(6), NOW(6), NOW(6), 1);

INSERT INTO `gateway_invoice` (`id`, `invoice_number`, `invoice_date`, `due_date`, `total_amount`, `tax_amount`, `discount_amount`, `is_paid`, `pdf_file`, `created_at`, `updated_at`, `customer_id`, `transaction_id`)
VALUES
  (1, 'INV-20261203100000-DEMO0001', NOW(6), NOW(6), 2499.00, 381.20, 0.00, 1, NULL, NOW(6), NOW(6), 1, 1);

INSERT INTO `gateway_refund` (`id`, `refund_id`, `amount`, `reason`, `status`, `gateway_response`, `created_at`, `updated_at`, `completed_at`, `transaction_id`)
VALUES
  (1, 'REF-20261203101000-DEMO0001', 250.00, 'Promotional credit adjustment', 'completed', '{"gateway":"razorpay","status":"succeeded"}', NOW(6), NOW(6), NOW(6), 1);

INSERT INTO `gateway_subscription` (`id`, `subscription_id`, `plan_name`, `amount`, `currency`, `status`, `start_date`, `end_date`, `cancellation_date`, `created_at`, `updated_at`, `user_id`)
VALUES
  (1, 'SUB-20261203101500-DEMO0001', 'Pro Monthly', 1499.00, 'INR', 'active', NOW(6), DATE_ADD(NOW(6), INTERVAL 30 DAY), NULL, NOW(6), NOW(6), 1);

INSERT INTO `gateway_webhooklog` (`id`, `event_type`, `payload`, `headers`, `status`, `processed_at`, `error_message`, `created_at`)
VALUES
  (1, 'payment.captured', '{"event":"payment.captured","transaction_id":"TXN-20261203100000-DEMO0001"}', '{"X-Razorpay-Signature":"verified_demo"}', 'processed', NOW(6), '', NOW(6));

SET FOREIGN_KEY_CHECKS = 1;
