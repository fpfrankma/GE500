# Test fixtures

Synthetic API responses in the shape of the OSRS Wiki Real-time Prices API
(`/mapping`, `/1h`, `/latest`). Item ids, names, prices and volumes are invented
for the tests; they are not market data. Each file keeps the edge cases the
ingest tests need: one-sided intervals (`null` side, zero volume), a price above
the 32-bit range, a two-decimal v2 average, and ids absent from the mapping.
