-- Synthetic data in the shape of the old system, including the awkward values it allowed.
INSERT INTO "user" (id, username, password_hash, phone_number, user_level) VALUES
 (1, 'Old Admin', 'scrypt:fake', '9000000001', 'admin'), (2, 'manager.one', 'scrypt:fake', '9000000002', 'manager'),
 (3, 'tech', 'scrypt:fake', '9000000003', 'staff'), (4, 'odd', 'scrypt:fake', '9000000004', 'super');
INSERT INTO customer (id, name, location, whatsapp_number, device_count, bill_value) VALUES
 (10, 'Asha', 'Karur', '9840000001', 2, 0), (11, 'Bala', 'Trichy', '98400', 1, 0), (12, 'Chitra', 'Karur', '9840000003', 3, 0);
INSERT INTO device (id, service_id, device_type, device_name, model, serial_number, issue_description, device_status, assign_status, remark, image_filename, total_cost, assigned_to,
  added_by, customer_id, bill_value, amount_received, bill_status, received_date, expected_delivery_date, delivery_date, expected_budget) VALUES
 (100, 'SY-1', 'Laptop', 'Dell', 'Vostro', 'ABC123', 'Dead', 'Scratched', 'DELIVERED', 'Board', 'one.png', 700, 3, 1, 10, 1500.505, 1500.505, 'PAID', '2025-01-02 10:00', '2025-01-05 10:00', '2025-01-06 18:00', 1500),
 (101, 'SY-2', 'Laptop', 'Dell', 'Vostro', 'abc-123', 'Slow', 'Good', 'UNDELIVERED', NULL, 'gone.png', 0, 3, 1, 10, 2000, 500, 'PAID', '2025-02-01 10:00', '2025-02-03 10:00', NULL, 1000),
 (102, 'OD12', 'Printer', 'HP', '1020', 'NA', 'Jam', 'Good', 'ASSIGNED', NULL, '../secret.png', 0, 3, 2, 11, 0, 0, 'UNPAID', '2025-02-02 10:00', '2025-02-04 10:00', NULL, 0),
 (103, 'OD13', 'Desktop', 'Lenovo', 'M70', 'L-9', 'Noise', 'Good', 'UNASSIGNED', NULL, NULL, 0, NULL, 2, 12, -50, 'NaN', 'UNPAID', '2025-02-05 10:00', '2025-02-07 10:00', NULL, 300),
 (104, 'OD14', 'Desktop', 'Lenovo', 'M71', 'L-10', 'Fan', 'Good', 'SERVICED', NULL, NULL, 100, 3, 2, 12, 800, 300, 'PARTIAL', '2025-02-06 10:00', '2025-02-08 10:00', '2025-02-09 10:00', 300),
 (105, 'OD15', 'Laptop', 'Acer', 'A1', 'L-11', 'Screen', 'Good', 'DELIVERED', NULL, NULL, 0, NULL, 2, 12, 900, 1000, 'PAID', '2025-02-06 10:00', '2025-02-08 10:00', NULL, 300);
INSERT INTO service (id, device_id) VALUES (1, 100), (2, 104);
INSERT INTO spare_part (id, spare_name, cost, service_id) VALUES (1, 'Mosfet', 500, 1), (2, 'Fan', 250, 2);
INSERT INTO device_history (id, device_id, service_id, device_snapshot, customer_snapshot, spare_parts_snapshot, total_cost, bill_value, expected_budget, delivered_at) VALUES
 (1, 100, 100, '{"service_id": "SY-1"}', '{"name": "Asha"}', '[]', 700, 1500.5, 1500, '2025-01-06 18:00'),
 (2, 100, 5, '{"service_id": "OD15"}', '{"name": "Chitra"}', '[]', 0, 900, 300, '2025-02-09 18:00'),
 (3, 999, 9, '{"service_id": "ZZ"}', '{"name": "Gone"}', '[]', 0, 1, 1, '2025-02-09 18:00');
INSERT INTO device_update_log (id, device_id, updated_by, old_description, new_description, old_assigned_to, new_assigned_to, update_reason) VALUES (1, 100, 2, 'Dead', 'No power', 1, 3, 'Clearer'), (2, 998, 2, 'x', 'y', 1, 1, NULL);
INSERT INTO lead (id, name, phone, status, priority, assigned_to, estimated_value, next_follow_up, created_at) VALUES
 (1, 'Dev', '9840000009', 'Converted', 'High', 2, 50000, NULL, '2025-01-01 00:00'), (2, 'Esha', '9840000008', 'Somewhere', 'Medium', 3, 1000, '2025-03-01 10:00', '2025-01-01 00:00');
INSERT INTO lead_note (id, lead_id, user_id, note, created_at) VALUES (1, 2, 3, 'Wants i5', '2025-01-02 00:00');
INSERT INTO lead_timeline (id, lead_id, event_type, meta, created_by, created_at) VALUES (1, 2, 'status_change', '{"from": "New", "to": "Contacted"}', 3, '2025-01-02 00:00');
INSERT INTO followup (id, lead_id, note, followup_date, completed, created_at) VALUES (1, 2, 'Call', '2025-03-01 10:00', false, '2025-01-02 00:00'), (2, 2, 'Called', '2025-01-10 10:00', true, '2025-01-02 00:00'), (3, NULL, 'Lost', NULL, false, NULL);
INSERT INTO inv_item (id, sku, name, item_type) VALUES (1, 'SSD-1', 'SSD 256', 'Storage'), (2, 'ssd-1', 'SSD 512', 'Storage'), (3, NULL, 'Charger', 'Accessory');
INSERT INTO inv_serial (id, item_id, serial_number, status, location) VALUES (1, 1, 'S1', 'IN', 'A1'), (2, 1, 'S2', 'OUT', NULL), (3, 1, 's-1', 'IN', NULL), (4, 2, 'S1', 'DAMAGED', NULL), (5, 3, 'C1', 'RESERVED', NULL), (6, 3, 'C2', 'banana', NULL);
INSERT INTO inv_goods_in (id, ref_no, vendor, created_by) VALUES (1, 'GRN1', 'Parts House', 1);
INSERT INTO inv_goods_in_line (id, goodsin_id, item_id, serial_number, serial_item_id) VALUES (1, 1, 1, 'S1', 1);
INSERT INTO inv_goods_out (id, ref_no, to_customer) VALUES (1, 'OUT1', 'Asha');
INSERT INTO inv_goods_out_line (id, goodsout_id, item_id, serial_number, serial_item_id) VALUES (1, 1, 1, 'S2', 2);
INSERT INTO inv_transaction (id, serial_item_id, item_id, change_type, ref_id) VALUES (1, 1, 1, 'goods_in', 1), (2, 2, 1, 'goods_out', 1);
