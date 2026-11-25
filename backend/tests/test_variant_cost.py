"""SRS acceptance cases AC-01..AC-06 for the sale-unit cost model."""
import pytest

from app.engines.variant_cost import bundle_qty_info, resolve, validate_structure

MIU25 = {
    "variants": [
        {"key": "AO", "name": "Áo", "aliases": ["áo lẻ"], "amount": 49000, "shirts": 1, "unit": "áo"},
        {"key": "QUAN", "name": "Quần", "aliases": ["quần lẻ", "lẻ quần"], "amount": 66000, "pants": 1, "unit": "quần"},
        {"key": "SET", "name": "Set bộ", "aliases": ["set bộ", "bộ"], "price_mode": "components",
         "components": [{"key": "AO", "qty": 1}, {"key": "QUAN", "qty": 1}], "unit": "bộ"},
    ]
}
MIU68 = {
    "variants": [
        {"key": "COC", "name": "Cộc tay", "aliases": ["cộc tay"], "amount": 34000, "shirts": 1,
         "quantity_mode": "sku-shirts"},
        {"key": "DAI", "name": "Dài tay", "aliases": ["dài tay"], "amount": 40000, "shirts": 1,
         "quantity_mode": "sku-shirts"},
    ],
    "legacy_policy": {"enabled": True, "price_per_shirt": 34000, "variant_key": "COC"},
}


def test_structures_validate():
    assert validate_structure(MIU25) == []
    assert validate_structure(MIU68) == []


def test_ac01_set_bo():
    r = resolve(MIU25, "SET BỘ", 1)
    assert r["status"] == "ok" and r["total_cost"] == 115000
    assert (r["shirts"], r["pants"]) == (1, 1)


def test_ac02_le_quan_qty_2():
    r = resolve(MIU25, "Lẻ Quần", 2)
    assert r["total_cost"] == 132000 and r["pants"] == 2 and r["shirts"] == 0


def test_ac03_miu68_legacy_single():
    r = resolve(MIU68, "Đen, M (<54kg)", 1)
    assert r["status"] == "ok" and r["unit_cost"] == 34000 and r["shirts"] == 1 and r["policy"] == "legacy-per-shirt"


def test_ac04_miu68_legacy_two_shirts_qty_2():
    r = resolve(MIU68, "2 Áo (Trắng + Đen)", 2)
    assert r["total_cost"] == 136000 and r["shirts"] == 4


def test_ac05_dai_tay_uses_own_price():
    r = resolve(MIU68, "2 Áo (Dài tay)", 1)
    assert r["total_cost"] == 80000 and r["variant_key"] == "DAI" and r["policy"] is None


def test_ac06_conflicting_shirt_count_needs_review():
    r = resolve(MIU68, "Cộc tay 2 Áo combo 3", 1)
    assert r["status"] == "review"


def test_strange_name_does_not_inherit_legacy_price():
    assert resolve(MIU68, "Họa tiết lạ XYZ", 1)["status"] == "review"


def test_two_matching_variants_is_ambiguous():
    assert resolve(MIU68, "Cộc tay Dài tay", 1)["status"] == "review"


def test_bundle_signals():
    assert bundle_qty_info("COMBO 3 ÁO")["qty"] == 3
    assert bundle_qty_info("Hai áo")["qty"] == 2
    assert bundle_qty_info("Đen M")["qty"] == 1 and not bundle_qty_info("Đen M")["suspicious"]
    assert bundle_qty_info("SET quà tặng")["suspicious"]


def test_invalid_structures_rejected():
    dup = {"variants": [{"key": "A", "aliases": ["x"], "amount": 1000, "shirts": 1},
                        {"key": "A", "aliases": ["y"], "amount": 1000, "shirts": 1}]}
    assert validate_structure(dup)
    cyc = {"variants": [
        {"key": "A", "aliases": ["a"], "price_mode": "components", "components": [{"key": "B", "qty": 1}]},
        {"key": "B", "aliases": ["b"], "price_mode": "components", "components": [{"key": "A", "qty": 1}]}]}
    assert validate_structure(cyc)
    skushirt_with_pants = {"variants": [{"key": "A", "aliases": ["a"], "amount": 1000, "shirts": 1, "pants": 1,
                                         "quantity_mode": "sku-shirts"}]}
    assert validate_structure(skushirt_with_pants)
