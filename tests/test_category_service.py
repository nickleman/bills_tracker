import asyncio
from datetime import UTC, datetime

import pytest

from app.database import get_database
from app.models.category import PALETTE
from app.services import category_service as svc
from app.services.category_service import CategoryError

SEED_NAMES = [
    "Credit Card",
    "Education",
    "Insurance",
    "Loan",
    "Medical",
    "Rent",
    "Subscription",
    "Taxes",
    "Utilities",
    "Other",
]


def _bill(category: str, **extra) -> dict:
    return {"name": "b", "category": category, "archived_at": None, **extra}


def test_slugify():
    assert svc.slugify("Credit Card") == "credit_card"
    assert svc.slugify("  Kids' School!! ") == "kids_school"
    assert svc.slugify("$$$") == "category"
    assert svc.slugify("Café") == "caf"


def test_next_color():
    assert svc.next_color([]) == "#257de0"
    assert svc.next_color(list(PALETTE)) == "#257de0"
    assert svc.next_color([*PALETTE, "#257de0"]) == "#f47230"
    assert svc.next_color(PALETTE[:3]) == PALETTE[3]


def test_clean_name_limits():
    with pytest.raises(CategoryError) as e:
        svc.clean_name("x" * 41)
    assert e.value.code == "invalid"
    with pytest.raises(CategoryError):
        svc.clean_name("   ")
    assert svc.clean_name(" " + "x" * 40 + " ") == "x" * 40


async def test_seed_defaults(client):
    db = get_database()
    cats = await svc.list_categories(db)
    assert [c.name for c in cats] == SEED_NAMES
    assert await svc.colors(db) == {
        "utilities": "#f47230",
        "rent": "#257de0",
        "insurance": "#00b894",
        "subscription": "#ee7fac",
        "loan": "#f2a600",
        "other": "#008a17",
        "medical": "#6a4ce2",
        "credit_card": "#ec4647",
        "education": "#257de0",
        "taxes": "#f47230",
    }


async def _unseed(db) -> None:
    await db.categories.delete_many({})
    await db.meta.delete_many({})


async def test_seed_adds_orphans(client):
    db = get_database()
    await _unseed(db)
    await db.bills.insert_many([_bill("pet_care"), _bill("rent")])
    await svc.ensure_categories(db)
    cat = await svc.get_category(db, "pet_care")
    assert cat is not None and cat.name == "Pet Care"
    # after the 10 seeds #257de0 and #f47230 are used twice; first once-used slot wins
    assert cat.color == "#00b894"
    assert await db.categories.count_documents({"key": "rent"}) == 1
    assert await db.categories.count_documents({}) == 11


async def test_seed_never_reseeds(client):
    db = get_database()
    await db.categories.delete_one({"key": "taxes"})
    await svc.ensure_categories(db)
    assert await svc.get_category(db, "taxes") is None


async def test_seed_concurrent(client):
    db = get_database()
    await _unseed(db)
    await asyncio.gather(*(svc.ensure_categories(db) for _ in range(5)))
    assert await db.categories.count_documents({}) == 10


async def test_seed_completes_partial(client):
    db = get_database()
    await _unseed(db)
    await db.categories.insert_one(
        {"key": "rent", "name": "Rent", "color": "#257de0", "created_at": datetime.now(UTC)}
    )
    await svc.ensure_categories(db)
    assert [c.name for c in await svc.list_categories(db)] == SEED_NAMES


async def test_other_restored_when_marker_present(client):
    db = get_database()
    await db.categories.delete_one({"key": "other"})
    await svc.ensure_categories(db)
    other = await svc.get_category(db, "other")
    assert other is not None and other.name == "Other"
    assert await db.categories.count_documents({}) == 10


async def test_create_duplicate_casefold(client):
    with pytest.raises(CategoryError) as e:
        await svc.create_category(get_database(), "medical")
    assert e.value.code == "duplicate"


async def test_create_invalid_color(client):
    with pytest.raises(CategoryError) as e:
        await svc.create_category(get_database(), "Pets", "#000000")
    assert e.value.code == "invalid"


async def test_create_with_color_and_auto_color(client):
    db = get_database()
    pets = await svc.create_category(db, "Pets", "#ec4647")
    assert pets.key == "pets" and pets.color == "#ec4647"
    auto = await svc.create_category(db, "Gifts")
    assert auto.color in PALETTE


async def test_create_key_collision(client):
    db = get_database()
    await svc.update_category(db, "credit_card", name="Cards")
    cat = await svc.create_category(db, "Credit-Card")
    assert cat.key == "credit_card_2"


async def test_resolve_or_create(client):
    db = get_database()
    before = len(await svc.list_categories(db))
    assert await svc.resolve_or_create(db, "  medical ") == "medical"
    assert len(await svc.list_categories(db)) == before
    assert await svc.resolve_or_create(db, "") == "other"
    assert await svc.resolve_or_create(db, "   ") == "other"
    assert await svc.resolve_or_create(db, "Pets") == "pets"
    assert len(await svc.list_categories(db)) == before + 1


async def test_find_by_name(client):
    db = get_database()
    found = await svc.find_by_name(db, " CREDIT card ")
    assert found is not None and found.key == "credit_card"
    assert await svc.find_by_name(db, "nope") is None


async def test_update_rename_and_color(client):
    db = get_database()
    cat = await svc.update_category(db, "taxes", name="Tax", color="#6a4ce2")
    assert cat.name == "Tax" and cat.color == "#6a4ce2" and cat.key == "taxes"
    with pytest.raises(CategoryError) as e:
        await svc.update_category(db, "taxes", color="#000000")
    assert e.value.code == "invalid"
    with pytest.raises(CategoryError) as e:
        await svc.update_category(db, "taxes", name="rent")
    assert e.value.code == "duplicate"
    with pytest.raises(CategoryError) as e:
        await svc.update_category(db, "nope", name="Zed")
    assert e.value.code == "not_found"
    # renaming to own name with different case is allowed
    assert (await svc.update_category(db, "taxes", name="TAX")).name == "TAX"
    # no-op update returns current
    assert (await svc.update_category(db, "taxes")).name == "TAX"


async def test_merge(client):
    db = get_database()
    await db.bills.insert_many(
        [
            _bill("taxes"),
            _bill("taxes", archived_at=datetime.now(UTC)),
            _bill("rent"),
        ]
    )
    assert await svc.merge_category(db, "taxes", "other") == 2
    assert await db.bills.count_documents({"category": "other"}) == 2
    assert await svc.get_category(db, "taxes") is None
    with pytest.raises(CategoryError) as e:
        await svc.merge_category(db, "other", "rent")
    assert e.value.code == "protected"
    with pytest.raises(CategoryError) as e:
        await svc.merge_category(db, "rent", "rent")
    assert e.value.code == "same"
    with pytest.raises(CategoryError) as e:
        await svc.merge_category(db, "nope", "rent")
    assert e.value.code == "not_found"
    with pytest.raises(CategoryError) as e:
        await svc.merge_category(db, "rent", "nope")
    assert e.value.code == "not_found"


async def test_delete(client):
    db = get_database()
    await svc.delete_category(db, "education")
    assert await svc.get_category(db, "education") is None
    await db.bills.insert_one(_bill("rent", archived_at=datetime.now(UTC)))
    with pytest.raises(CategoryError) as e:
        await svc.delete_category(db, "rent")
    assert e.value.code == "in_use" and e.value.count == 1
    with pytest.raises(CategoryError) as e:
        await svc.delete_category(db, "other")
    assert e.value.code == "protected"
    with pytest.raises(CategoryError) as e:
        await svc.delete_category(db, "unknown")
    assert e.value.code == "not_found"


async def test_bill_counts(client):
    db = get_database()
    await db.bills.insert_many(
        [
            _bill("rent"),
            _bill("rent", archived_at=datetime.now(UTC)),
            _bill("loan"),
        ]
    )
    assert await svc.bill_counts(db) == {"rent": 2, "loan": 1}


async def test_category_names_missing_falls_back_to_other(client):
    db = get_database()
    names = await svc.category_names(db)
    assert names["nope"] == "Other"
    assert names["rent"] == "Rent"
    await svc.update_category(db, "other", name="Misc")
    names = await svc.category_names(db)
    assert names["nope"] == "Misc"


async def test_unique_key_index(client):
    from pymongo.errors import DuplicateKeyError

    db = get_database()
    with pytest.raises(DuplicateKeyError):
        await db.categories.insert_one({"key": "rent", "name": "x"})
