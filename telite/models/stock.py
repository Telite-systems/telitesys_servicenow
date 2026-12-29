"""Catalogue, stock balances with an immutable movement ledger, and purchasing."""

from sqlalchemy import Boolean, Date, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from ..extensions import db
from .base import TS, Big, Money, Qty, TenantOwned, col, many, one, one_of, owned


class Item(TenantOwned, db.Model):
    __tablename__ = "items"
    sku = col(String(60))
    name = col(String(200))
    category = col(String(60), null=True)
    brand = col(String(80), null=True)
    specification = col(Text, null=True)
    condition = col(String(20), default="new")
    tracking = col(String(20), default="quantity")
    unit = col(String(20), default="pcs")
    sale_price = col(Money, null=True)
    reorder_level = col(Qty, default=0)
    warranty_months = col(Integer, default=0)
    active = col(Boolean, default=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "sku"), one_of("tracking", ("serial", "quantity")),
        one_of("condition", ("new", "used", "refurbished")),
        Index("ix_items_search", db.text("lower(name) gin_trgm_ops"), postgresql_using="gin"),
    )


@one(item=("Item", "item_id"), branch=("Branch", "branch_id"))
class StockBalance(TenantOwned, db.Model):
    """Current totals. Always equal to the sum of the movement ledger."""

    __tablename__ = "stock_balances"
    item_id = col(Big)
    branch_id = col(Big)
    on_hand = col(Qty, default=0)
    reserved = col(Qty, default=0)
    damaged = col(Qty, default=0)
    in_transit = col(Qty, default=0)  # sent from this branch, not yet accepted
    avg_cost = col(Money, default=0)
    bin = col(String(60), null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "item_id", "branch_id"),
        db.CheckConstraint("reserved >= 0 AND on_hand >= reserved AND damaged >= 0 AND in_transit >= 0", name="not_negative"),
        item_id="items", branch_id="branches",
    )

    @property
    def available(self):
        return self.on_hand - self.reserved


SERIAL_STATUS = ("in_stock", "reserved", "issued", "sold", "damaged", "in_transit", "vendor_return", "lost")


@one(item=("Item", "item_id"), branch=("Branch", "branch_id"))
class SerialUnit(TenantOwned, db.Model):
    __tablename__ = "serial_units"
    list_with = ("branch",)
    item_id = col(Big)
    serial = col(String(120))
    serial_norm = col(String(120))
    branch_id = col(Big)
    status = col(String(20), default="in_stock")
    cost = col(Money, default=0)
    bin = col(String(60), null=True)
    supplier_id = col(Big, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "item_id", "serial_norm"), one_of("status", SERIAL_STATUS),
        Index("ix_serial_units_lookup", "tenant_id", "serial_norm"),
        Index("ix_serial_units_status", "tenant_id", "branch_id", "status"),
        item_id="items", branch_id="branches", supplier_id="suppliers",
    )


@one(item=("Item", "item_id"), branch=("Branch", "branch_id"), serial=("SerialUnit", "serial_unit_id"),
     member=("Membership", "created_by"))
class StockMovement(TenantOwned, db.Model):
    """One ledger entry. Append-only."""

    __tablename__ = "stock_movements"
    item_id = col(Big)
    branch_id = col(Big)
    kind = col(String(30))
    d_on_hand = col(Qty, default=0)
    d_reserved = col(Qty, default=0)
    d_damaged = col(Qty, default=0)
    d_in_transit = col(Qty, default=0)
    unit_cost = col(Money, default=0)
    serial_unit_id = col(Big, null=True)
    ref_type = col(String(30), null=True)
    ref_id = col(Big, null=True)
    reason = col(Text, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        Index("ix_movements_item", "tenant_id", "item_id", "branch_id", "id"),
        Index("ix_movements_recent", "tenant_id", db.text("id DESC")),
        item_id="items", branch_id="branches", serial_unit_id="serial_units", created_by="memberships",
    )


class Supplier(TenantOwned, db.Model):
    __tablename__ = "suppliers"
    name = col(String(160))
    phone = col(String(40), null=True)
    email = col(String(254), null=True)
    address = col(Text, null=True)
    active = col(Boolean, default=True)
    __table_args__ = owned(UniqueConstraint("tenant_id", "name"))


@one(supplier=("Supplier", "supplier_id"), branch=("Branch", "branch_id"), requester=("Membership", "created_by"))
@many(lines=("PurchaseLine", "order_id", "PurchaseLine.id"))
class PurchaseOrder(TenantOwned, db.Model):
    __tablename__ = "purchase_orders"
    list_with = ("supplier", "branch")
    number = col(String(40))
    branch_id = col(Big)
    supplier_id = col(Big, null=True)
    status = col(String(20), default="requested")
    expected_on = col(Date, null=True)
    note = col(Text, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"),
        one_of("status", ("requested", "ordered", "partial", "received", "cancelled")),
        Index("ix_purchase_orders_status", "tenant_id", "status"),
        branch_id="branches", supplier_id="suppliers", created_by="memberships",
    )


@one(item=("Item", "item_id"))
class PurchaseLine(TenantOwned, db.Model):
    __tablename__ = "purchase_lines"
    order_id = col(Big)
    item_id = col(Big)
    qty = col(Qty)
    received_qty = col(Qty, default=0)
    unit_cost = col(Money, default=0)
    __table_args__ = owned(
        db.CheckConstraint("qty > 0 AND received_qty >= 0 AND received_qty <= qty", name="qty"),
        Index("ix_purchase_lines_order", "tenant_id", "order_id"), order_id="purchase_orders", item_id="items",
    )


@one(supplier=("Supplier", "supplier_id"), branch=("Branch", "branch_id"), member=("Membership", "created_by"))
class GoodsReceipt(TenantOwned, db.Model):
    __tablename__ = "goods_receipts"
    list_with = ("supplier", "branch")
    number = col(String(40))
    branch_id = col(Big)
    supplier_id = col(Big, null=True)
    purchase_order_id = col(Big, null=True)
    supplier_invoice = col(String(120), null=True)
    lines = col(JSONB, default=list)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), branch_id="branches", supplier_id="suppliers",
        purchase_order_id="purchase_orders", created_by="memberships",
    )


@one(source=("Branch", "from_branch_id"), destination=("Branch", "to_branch_id"))
@many(lines=("StockTransferLine", "transfer_id", "StockTransferLine.id"))
class StockTransfer(TenantOwned, db.Model):
    __tablename__ = "stock_transfers"
    list_with = ("source", "destination")
    number = col(String(40))
    from_branch_id = col(Big)
    to_branch_id = col(Big)
    status = col(String(20), default="in_transit")
    note = col(Text, null=True)
    dispatched_by = col(Big, null=True)
    received_by = col(Big, null=True)
    received_at = col(TS, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), one_of("status", ("in_transit", "partial", "received", "cancelled")),
        db.CheckConstraint("from_branch_id <> to_branch_id", name="different_branches"),
        Index("ix_stock_transfers_status", "tenant_id", "status"),
        from_branch_id="branches", to_branch_id="branches", dispatched_by="memberships", received_by="memberships",
    )


@one(item=("Item", "item_id"), serial=("SerialUnit", "serial_unit_id"))
class StockTransferLine(TenantOwned, db.Model):
    __tablename__ = "stock_transfer_lines"
    transfer_id = col(Big)
    item_id = col(Big)
    serial_unit_id = col(Big, null=True)
    qty = col(Qty)
    accepted_qty = col(Qty, default=0)
    damaged_qty = col(Qty, default=0)
    lost_qty = col(Qty, default=0)
    unit_cost = col(Money, default=0)
    __table_args__ = owned(
        db.CheckConstraint("qty > 0 AND accepted_qty >= 0 AND damaged_qty >= 0 AND lost_qty >= 0 "
                           "AND accepted_qty + damaged_qty + lost_qty <= qty", name="qty"),
        Index("ix_stock_transfer_lines_t", "tenant_id", "transfer_id"),
        transfer_id="stock_transfers", item_id="items", serial_unit_id="serial_units",
    )

    @property
    def outstanding(self):
        return self.qty - self.accepted_qty - self.damaged_qty - self.lost_qty


@one(branch=("Branch", "branch_id"))
@many(lines=("StocktakeLine", "stocktake_id", "StocktakeLine.id"))
class Stocktake(TenantOwned, db.Model):
    __tablename__ = "stocktakes"
    list_with = ("branch",)
    number = col(String(40))
    branch_id = col(Big)
    status = col(String(20), default="counting")
    note = col(Text, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), one_of("status", ("counting", "submitted", "posted", "cancelled")),
        branch_id="branches", created_by="memberships",
    )


@one(item=("Item", "item_id"))
class StocktakeLine(TenantOwned, db.Model):
    __tablename__ = "stocktake_lines"
    stocktake_id = col(Big)
    item_id = col(Big)
    system_qty = col(Qty)
    counted_qty = col(Qty, null=True)
    __table_args__ = owned(UniqueConstraint("stocktake_id", "item_id"), stocktake_id="stocktakes", item_id="items")


@one(supplier=("Supplier", "supplier_id"), item=("Item", "item_id"), serial=("SerialUnit", "serial_unit_id"),
     branch=("Branch", "branch_id"))
class VendorReturn(TenantOwned, db.Model):
    __tablename__ = "vendor_returns"
    list_with = ("supplier", "item", "serial")
    number = col(String(40))
    branch_id = col(Big)
    supplier_id = col(Big)
    item_id = col(Big)
    serial_unit_id = col(Big, null=True)
    qty = col(Qty)
    reason = col(Text)
    rma_reference = col(String(120), null=True)
    status = col(String(20), default="sent")
    outcome = col(Text, null=True)
    unit_cost = col(Money, default=0)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), one_of("status", ("sent", "replaced", "credited", "rejected")),
        db.CheckConstraint("qty > 0", name="qty"),
        branch_id="branches", supplier_id="suppliers", item_id="items", serial_unit_id="serial_units",
    )
