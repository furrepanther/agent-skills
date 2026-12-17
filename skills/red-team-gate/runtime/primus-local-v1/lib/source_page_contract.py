"""Shared wire limits for source-complete Red-Team Gate review pages."""

# Keep packet construction and child validation on one byte bound. The current
# local router advertises 196,608 safe prompt characters; a 112 KB source page
# leaves room for the typed receipt, criteria, tests, and reviewer prompt while
# reducing serial page dispatches for large source-complete packets.
SOURCE_REVIEW_PAGE_MAX_BYTES = 112_000
SOURCE_REVIEW_PAGE_SCHEMA = "source_review_page_v1"
MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES = 192 * 1024
