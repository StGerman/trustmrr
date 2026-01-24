#!/usr/bin/env python3
"""
Test script to demonstrate caching and deduplication functionality.
Run with: python test_caching.py
"""

import asyncio
import sys
from pathlib import Path

import pytest

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from db import StartupRepository, get_db_connection, initialize_database
from models.startup import Category, StartupData


@pytest.mark.asyncio
async def test_deduplication():
    """Test that duplicate slugs are updated, not duplicated."""
    print("=" * 80)
    print("TEST 1: Deduplication")
    print("=" * 80)

    async with get_db_connection() as conn:
        await initialize_database(conn)
        repo = StartupRepository(conn)

        # Create initial startup
        startup_v1 = StartupData(
            slug="test-startup",
            name="Test Startup v1",
            url="https://teststartup.com",
            mrr_cents=100000,  # $1,000
            categories=[Category.SAAS],
        )

        print("\n1. Saving initial version...")
        await repo.upsert_startup(startup_v1)

        # Verify it was saved
        result = await repo.get_startup_by_slug("test-startup")
        print(f"   ✓ Saved: {result['name']}, MRR: ${result['mrr_cents'] / 100:.2f}")

        # Update with new data
        startup_v2 = StartupData(
            slug="test-startup",  # Same slug
            name="Test Startup v2 (Updated)",
            url="https://teststartup.com",
            mrr_cents=150000,  # $1,500 (increased)
            categories=[Category.SAAS, Category.AI],
        )

        print("\n2. Updating with same slug...")
        await repo.upsert_startup(startup_v2)

        # Verify it was updated (not duplicated)
        result = await repo.get_startup_by_slug("test-startup")
        print(f"   ✓ Updated: {result['name']}, MRR: ${result['mrr_cents'] / 100:.2f}")

        # Count total records with this slug
        cursor = await conn.execute(
            "SELECT COUNT(*) as count FROM startups WHERE slug = ?", ("test-startup",)
        )
        count = (await cursor.fetchone())["count"]
        print(f"\n3. Total records with slug 'test-startup': {count}")

        if count == 1:
            print("   ✅ PASS: No duplicates created")
        else:
            print(f"   ❌ FAIL: Found {count} records (expected 1)")

        # Cleanup
        await conn.execute("DELETE FROM startups WHERE slug = ?", ("test-startup",))
        await conn.commit()


@pytest.mark.asyncio
async def test_cache_lookup():
    """Test cache hit/miss detection."""
    print("\n" + "=" * 80)
    print("TEST 2: Cache Lookup")
    print("=" * 80)

    async with get_db_connection() as conn:
        await initialize_database(conn)
        repo = StartupRepository(conn)

        # Create test startups
        test_startups = [
            StartupData(
                slug="cached-startup-1",
                name="Cached Startup 1",
                url="https://cached1.com",
                mrr_cents=50000,
                categories=[Category.SAAS],
            ),
            StartupData(
                slug="cached-startup-2",
                name="Cached Startup 2",
                url="https://cached2.com",
                mrr_cents=75000,
                categories=[Category.AI],
            ),
        ]

        print("\n1. Saving test startups to cache...")
        for startup in test_startups:
            await repo.upsert_startup(startup)
            print(f"   ✓ Cached: {startup.slug}")

        # Test cache lookups
        test_slugs = [
            "cached-startup-1",  # Hit
            "cached-startup-2",  # Hit
            "uncached-startup-3",  # Miss
            "uncached-startup-4",  # Miss
        ]

        print("\n2. Checking cache for multiple slugs...")
        hits = []
        misses = []

        for slug in test_slugs:
            result = await repo.get_startup_by_slug(slug)
            if result:
                hits.append(slug)
                print(f"   ✅ HIT:  {slug}")
            else:
                misses.append(slug)
                print(f"   ❌ MISS: {slug}")

        hit_rate = len(hits) / len(test_slugs)
        print("\n3. Cache Statistics:")
        print(f"   Hits: {len(hits)}/{len(test_slugs)} ({hit_rate * 100:.0f}%)")
        print(f"   Misses: {len(misses)}/{len(test_slugs)}")

        # Cleanup
        for slug in ["cached-startup-1", "cached-startup-2"]:
            await conn.execute("DELETE FROM startups WHERE slug = ?", (slug,))
        await conn.commit()


@pytest.mark.asyncio
async def test_bulk_operations():
    """Test bulk cache checking."""
    print("\n" + "=" * 80)
    print("TEST 3: Bulk Cache Operations")
    print("=" * 80)

    async with get_db_connection() as conn:
        await initialize_database(conn)
        repo = StartupRepository(conn)

        # Create 10 test startups
        print("\n1. Creating 10 test startups...")
        for i in range(10):
            startup = StartupData(
                slug=f"bulk-test-{i}",
                name=f"Bulk Test {i}",
                url=f"https://bulktest{i}.com",
                mrr_cents=(i + 1) * 10000,
                categories=[Category.SAAS],
            )
            await repo.upsert_startup(startup)
        print("   ✓ Created 10 startups")

        # Bulk lookup
        print("\n2. Bulk cache lookup (checking 15 slugs)...")
        slugs_to_check = [f"bulk-test-{i}" for i in range(15)]  # 10 exist, 5 don't

        placeholders = ",".join("?" * len(slugs_to_check))
        query = f"SELECT slug FROM startups WHERE slug IN ({placeholders})"
        cursor = await conn.execute(query, slugs_to_check)
        found_slugs = {row["slug"] for row in await cursor.fetchall()}

        hits = [s for s in slugs_to_check if s in found_slugs]
        misses = [s for s in slugs_to_check if s not in found_slugs]

        print(f"   Found: {len(hits)} cached")
        print(f"   Missing: {len(misses)} not cached")
        print(f"   Hit rate: {len(hits) / len(slugs_to_check) * 100:.0f}%")

        if len(hits) == 10 and len(misses) == 5:
            print("   ✅ PASS: Bulk lookup working correctly")
        else:
            print("   ❌ FAIL: Expected 10 hits and 5 misses")

        # Cleanup
        for i in range(10):
            await conn.execute("DELETE FROM startups WHERE slug = ?", (f"bulk-test-{i}",))
        await conn.commit()


async def check_real_cache():
    """Check cache status of real evaluated startups."""
    print("\n" + "=" * 80)
    print("REAL DATA: Evaluated Startups Cache Status")
    print("=" * 80)

    evaluated_startups = [
        ("1capture", "1Capture"),
        ("rezi", "Rezi"),
        ("huskyapp", "HuskyApp"),
        ("followr", "Followr"),
        ("launch-club", "Launch Club"),
    ]

    async with get_db_connection() as conn:
        repo = StartupRepository(conn)

        print("\nChecking cache for evaluated startups...")
        print("-" * 80)

        hits = 0
        for slug, name in evaluated_startups:
            result = await repo.get_startup_by_slug(slug)
            if result:
                hits += 1
                mrr = f"${result['mrr_cents'] / 100:,.0f}" if result["mrr_cents"] else "N/A"
                print(f"✅ {name:15} | MRR: {mrr:>15} | Scraped: {result['scraped_at']}")
            else:
                print(f"❌ {name:15} | NOT IN CACHE")

        print("-" * 80)
        print(
            f"Cache hit rate: {hits}/{len(evaluated_startups)} ({hits / len(evaluated_startups) * 100:.0f}%)"
        )


async def main():
    """Run all tests."""
    print("\n🧪 TrustMRR Caching & Deduplication Tests\n")

    try:
        await test_deduplication()
        await test_cache_lookup()
        await test_bulk_operations()
        await check_real_cache()

        print("\n" + "=" * 80)
        print("✅ All tests completed!")
        print("=" * 80 + "\n")

    except Exception as e:
        print(f"\n❌ Test failed with error: {e}")
        import traceback

        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())
