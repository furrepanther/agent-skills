"""Shared wire limits for source-complete Red-Team Gate review pages."""

# Keep packet construction and child validation on one byte bound. A full
# checker request also carries the reviewer contract and acceptance evidence.
# The 24 KB page ceiling was measured against every enabled SDLC and Solid
# Snake lane; the largest serialized request retained over 6 KiB of headroom
# below the checker's conservative 60 KiB local-router envelope.
SOURCE_REVIEW_PAGE_MAX_BYTES = 24_000
MAX_REVIEW_PACKET_BYTES = 65_536
SOURCE_REVIEW_PAGE_SCHEMA = "source_review_page_v1"
MAX_SAFE_LOCAL_REVIEW_REQUEST_BYTES = 60 * 1024
