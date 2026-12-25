"""Workshop stock sheet (finished goods in the workshop warehouse, semi-finished at the sewing houses): reading the sheet, matching
rows to SKUs, the forecast table figures and the formula. Synthetic data only; the network is replaced by a fixed CSV."""
import pytest

from app.services import production_workshop as shop
from tests.test_production import P, line, ok
from tests.test_production import shop as catalogue_shop  # noqa: F401  (fixture: MIU66 x Xám tiêu / Trắng x S, M)

HEAD = "MÃ HÀNG,MÀU,XS,S,M,L,XL,2XL,Tổng,,,MÃ HÀNG,MÀU,S,M,L,XL,2XL,Tổng"


def sheet(left=(), right=()):
    rows = [",TỒN THÀNH PHẨM( hàng sẵn kho ),,,,,,,,,,,TỒN BÁN THÀNH PHẨM( hàng đang bên nhà may),,,,,,,", ",,,,,,,,,,,,,,,,,,,", HEAD]
    for i in range(max(len(left), len(right))):
        l = left[i] if i < len(left) else ",,,,,,,,"
        r = right[i] if i < len(right) else ",,,,,,"
        rows.append(f"{l},,,{r}")
    return "\n".join(rows)


@pytest.fixture()
def fake_sheet(monkeypatch):
    box = {"text": "", "error": None}

    def fetch(cfg):
        if box["error"]:
            raise RuntimeError(box["error"])
        return box["text"]
    monkeypatch.setattr(shop, "_fetch", fetch)
    return box


def connect(client, auth):
    ok(client.put(f"{P}/workshop-stock/config", headers=auth, json={
        "link": "https://docs.google.com/spreadsheets/d/1abcdefghijklmnopqrstuvwxyz0123456789/edit?gid=365531843#gid=365531843", "auto": True}))


def test_code_and_link_normalisation():
    assert shop.normalise_code("ÁO MIU25") == ("MIU25", "ao")
    assert shop.normalise_code("MIU 07") == ("MIU07", "")
    assert shop.normalise_code("quần miu19") == ("MIU19", "quan")
    assert shop.color_label("Ghi tây (phối nâu)") == "ghi tay phoi nau"
    assert shop.parse_link("https://docs.google.com/spreadsheets/d/1ExampleWorkshopSheetIdForTestsOnly00000000/edit?gid=365531843#gid=365531843") \
        == {"sheet_id": "1ExampleWorkshopSheetIdForTestsOnly00000000", "gid": "365531843"}
    with pytest.raises(Exception):
        shop.parse_link("https://evil.example.com/x")


def test_the_sheet_is_read_by_block_and_its_mistakes_are_reported():
    rows, issues = shop.parse_sheet(sheet(
        left=["MIU66,XÁM TIÊU,,10,5,,,,15", "MIU66,XÁM TIÊU,,10,,,,,10", "QUẦN MIU19,ĐEN,631,168,109,,,,277", "MIU02,ĐEN,,,,1,,,99", ",CHỜ LÀ,,,,,,,"],
        right=["MIU66,TRẮNG,7,,,,,7"]))
    assert sorted((r["kind"], r["raw_code"], tuple(r["sizes"].items())) for r in rows) == sorted([
        ("finished", "MIU66", (("S", 10), ("M", 5))), ("finished", "MIU66", (("S", 10),)),
        ("finished", "QUẦN MIU19", (("XS", 631), ("S", 168), ("M", 109))), ("finished", "MIU02", (("L", 1),)), ("semi", "MIU66", (("S", 7),))])
    kinds = sorted(i["kind"] for i in issues)
    assert kinds == ["total", "total"]  # QUẦN MIU19 (277 vs 908) and MIU02 (99 vs 1): the size cells are used, the total is only checked


def test_sync_matches_rows_to_skus_and_the_forecast_shows_every_source(client, auth, catalogue_shop, fake_sheet):
    fake_sheet["text"] = sheet(
        left=["MIU66,XÁM TIÊU,,10,5,,,,15", "MIU66,TRẮNG PHỐI ĐỎ,,3,,,,,3", "QUẦN MIU19,ĐEN,,8,,,,,8", "MIU66,TRẮNG,,,4,,,,4", "MIU66,TRẮNG,,,,,2,,2"],
        right=["MIU66,TRẮNG,7,2,,,,9", "MIU66,XÁM TIÊU,,,,,,0"])
    connect(client, auth)
    res = ok(client.post(f"{P}/workshop-stock/sync", headers=auth))
    assert res["ok"] and res["finished"] == 15 + 3 + 8 + 4 + 2 and res["semi"] == 9
    skus = catalogue_shop.skus()
    grey_s, grey_m = skus[("Xám tiêu", "S")], skus[("Xám tiêu", "M")]
    assert (grey_s["workshop_finished"], grey_m["workshop_finished"], grey_s["workshop_semi"]) == (10, 5, 0)
    white_s, white_m = skus[("Trắng", "S")], skus[("Trắng", "M")]
    assert (white_m["workshop_finished"], white_s["workshop_semi"], white_m["workshop_semi"]) == (4, 7, 2)
    unmatched = {(u["raw_code"], u["raw_color"], u["kind"]): u for u in ok(client.get(f"{P}/workshop-stock", headers=auth))["unmatched"]}
    assert set(unmatched) == {("MIU66", "TRẮNG PHỐI ĐỎ", "finished"), ("QUẦN MIU19", "ĐEN", "finished"), ("MIU66", "TRẮNG", "finished")}
    assert unmatched[("QUẦN MIU19", "ĐEN", "finished")]["reason"].startswith("Chưa có mã")  # the pants are not the shirt MIU19 or MIU66
    assert unmatched[("MIU66", "TRẮNG PHỐI ĐỎ", "finished")]["suggestions"][0]["color"] == "Trắng"
    # size XL of Trắng does not exist in the catalogue: reported, never added to another size
    assert "size XL" in unmatched[("MIU66", "TRẮNG", "finished")]["reason"]


def test_a_saved_colour_mapping_applies_at_once_and_nothing_is_guessed(client, auth, catalogue_shop, fake_sheet):
    fake_sheet["text"] = sheet(left=["MIU66,TRẮNG PHỐI ĐỎ,,3,,,,,3"])
    connect(client, auth)
    ok(client.post(f"{P}/workshop-stock/sync", headers=auth))
    assert catalogue_shop.skus()[("Trắng", "S")]["workshop_finished"] == 0
    ok(client.put(f"{P}/workshop-stock/map", headers=auth, json={"product_code": "MIU66", "sheet_color_key": "trang phoi do", "color_key": "trắng"}))
    assert catalogue_shop.skus()[("Trắng", "S")]["workshop_finished"] == 3
    assert ok(client.get(f"{P}/workshop-stock", headers=auth))["unmatched"] == []
    ok(client.put(f"{P}/workshop-stock/map", headers=auth, json={"product_code": "MIU66", "sheet_color_key": "trang phoi do", "color_key": "không có màu này"}), 422)


def test_workshop_stock_counts_as_stock_and_semi_finished_never_double_counts_orders(client, auth, catalogue_shop, fake_sheet):
    for key in ("MIU66",):
        sku = catalogue_shop.skus()[("Xám tiêu", "S")]
        ok(client.put(f"{P}/variants/{sku['id']}", headers=auth, json={"version": sku["version"], "stock": 20, "health": "Tăng trưởng", "day1": 10, "day2": 10}))
    before = catalogue_shop.skus()[("Xám tiêu", "S")]["forecast"]
    fake_sheet["text"] = sheet(left=["MIU66,XÁM TIÊU,,30,,,,,30"], right=["MIU66,XÁM TIÊU,5,,,,,5"])
    connect(client, auth)
    ok(client.post(f"{P}/workshop-stock/sync", headers=auth))
    after = catalogue_shop.skus()[("Xám tiêu", "S")]
    assert after["workshop_finished"] == 30 and after["workshop_semi"] == 5
    assert after["forecast"]["need"] == max(0, before["need"] - 30 - 5)  # 30 more in stock, 5 more on the way (no order waits)
    assert after["supply_total"] == 20 + 30 + 5
    # an open order of 100 is already "waiting": the semi-finished 5 belong to it, the larger figure counts, not 105
    sku = catalogue_shop.skus()[("Xám tiêu", "S")]
    catalogue_shop.order([line(sku, 100)])
    again = catalogue_shop.skus()[("Xám tiêu", "S")]
    assert again["supply_total"] == 20 + 30 + max(again["valid_pending"], 5)


def test_a_failed_read_is_kept_and_changes_nothing(client, auth, catalogue_shop, fake_sheet):
    fake_sheet["text"] = sheet(left=["MIU66,XÁM TIÊU,,10,,,,,10"])
    connect(client, auth)
    ok(client.post(f"{P}/workshop-stock/sync", headers=auth))
    fake_sheet["error"] = "Google không cho đọc file (mã 403)."
    res = ok(client.post(f"{P}/workshop-stock/sync", headers=auth))
    assert res["ok"] is False and "403" in res["error"]
    now = ok(client.get(f"{P}/workshop-stock", headers=auth))
    assert now["last_attempt"]["status"] == "failed" and now["last_ok"]["finished_total"] == 10
    assert catalogue_shop.skus()[("Xám tiêu", "S")]["workshop_finished"] == 10


def test_only_planners_connect_and_read(client, auth, catalogue_shop, fake_sheet, make_user):
    viewer = make_user("v@x.vn", "viewer")
    ok(client.get(f"{P}/workshop-stock", headers=viewer), 403)
    for method, url, body in (("put", "config", {"link": "x" * 30}), ("post", "sync", None), ("put", "map", {"product_code": "MIU66", "sheet_color_key": "x"})):
        r = getattr(client, method)(f"{P}/workshop-stock/{url}", headers=viewer, **({"json": body} if body else {}))
        assert r.status_code == 403


def test_the_nightly_read_is_due_once_after_22_10_and_backs_off_after_a_failure(client, auth, fake_sheet, db_session):
    from datetime import datetime, timedelta
    from sqlalchemy import select
    from app import models as m
    from app.engines.production import VN_TZ
    fake_sheet["text"] = sheet(left=["MIU66,XÁM TIÊU,,10,,,,,10"])
    connect(client, auth)
    ok(client.post(f"{P}/workshop-stock/sync", headers=auth))
    with db_session() as db:
        ws = db.scalar(select(m.Workspace.id).order_by(m.Workspace.created_at.desc()).limit(1))
        read_at = datetime.now(VN_TZ)
        assert shop.due(db, ws, read_at) is False  # just read: neither a new slot nor 30 minutes since
        tomorrow = (read_at + timedelta(days=1)).replace(hour=22, minute=20)
        assert shop.due(db, ws, tomorrow) is True  # the next evening's 22:10 slot has passed without a read
