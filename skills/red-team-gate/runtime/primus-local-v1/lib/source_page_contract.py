"""Shared wire limits for source-complete Red-Team Gate review pages."""

# Keep packet construction and child validation on one byte bound. A full
# checker request also carries reviewer instructions, acceptance evidence,
# page receipts, and the compact changed-path index. The 18 KB page ceiling
# leaves room for those fields inside both the 56 KB checker character bound
# and the live router prompt-token profile.
SOURCE_REVIEW_PAGE_MAX_BYTES = 18_000
SOURCE_REVIEW_PAGE_SCHEMA = "source_review_page_v1"
MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES = 60 * 1024
