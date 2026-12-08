CREATE DATABASE IF NOT EXISTS sawitreport CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE sawitreport;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(80) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    name VARCHAR(150) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'employee',
    title VARCHAR(120) NOT NULL DEFAULT 'Karyawan',
    department VARCHAR(120) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS report_categories (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS reports (
    id VARCHAR(40) PRIMARY KEY,
    title VARCHAR(150) NOT NULL,
    reporter_id INT NOT NULL,
    department VARCHAR(120) NOT NULL,
    category_id INT NOT NULL,
    location VARCHAR(180) NOT NULL,
    latitude DOUBLE NULL,
    longitude DOUBLE NULL,
    description TEXT NOT NULL,
    priority VARCHAR(20) NOT NULL DEFAULT 'Normal',
    due_at DATETIME NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'Baru',
    admin_note TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT fk_reports_user FOREIGN KEY (reporter_id) REFERENCES users(id),
    CONSTRAINT fk_reports_category FOREIGN KEY (category_id) REFERENCES report_categories(id),
    INDEX idx_reports_created_at (created_at),
    INDEX idx_reports_status (status)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS report_photos (
    id INT AUTO_INCREMENT PRIMARY KEY,
    report_id VARCHAR(40) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    mime_type VARCHAR(80) NOT NULL,
    kind VARCHAR(20) NOT NULL DEFAULT 'initial',
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_report_photos_report FOREIGN KEY (report_id) REFERENCES reports(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS report_status_history (
    id INT AUTO_INCREMENT PRIMARY KEY,
    report_id VARCHAR(40) NOT NULL,
    actor_id INT NOT NULL,
    status VARCHAR(30) NOT NULL,
    note TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_report_history_report FOREIGN KEY (report_id) REFERENCES reports(id) ON DELETE CASCADE,
    CONSTRAINT fk_report_history_actor FOREIGN KEY (actor_id) REFERENCES users(id),
    INDEX idx_report_history_created_at (report_id, created_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS notifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    report_id VARCHAR(40) NOT NULL,
    message VARCHAR(255) NOT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_notifications_user FOREIGN KEY (user_id) REFERENCES users(id),
    CONSTRAINT fk_notifications_report FOREIGN KEY (report_id) REFERENCES reports(id) ON DELETE CASCADE,
    INDEX idx_notifications_user_read_created (user_id, is_read, created_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS report_comments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    report_id VARCHAR(40) NOT NULL,
    actor_id INT NOT NULL,
    message TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_comments_report FOREIGN KEY (report_id) REFERENCES reports(id) ON DELETE CASCADE,
    CONSTRAINT fk_comments_actor FOREIGN KEY (actor_id) REFERENCES users(id),
    INDEX idx_comments_report_created (report_id, created_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS plant_assets (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(50) NOT NULL UNIQUE,
    name VARCHAR(150) NOT NULL,
    location VARCHAR(180) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS audit_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    actor_id INT NOT NULL,
    action VARCHAR(80) NOT NULL,
    entity VARCHAR(80) NOT NULL,
    entity_id VARCHAR(80) NOT NULL,
    detail TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_audit_actor FOREIGN KEY (actor_id) REFERENCES users(id),
    INDEX idx_audit_created (created_at)
) ENGINE=InnoDB;
