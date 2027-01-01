# 145 · EU customers' data was written to the US region whenever they travelled, because requests were routed by IP geolocation

## Problem
An online shop runs one data store in Frankfurt (EU) and one in Virginia
(US). Its contracts promise EU customers that their personal data stays in
the EU. A privacy review found thousands of EU customers' orders, addresses
and payment references in the US database. They all belonged to customers who
had placed orders while travelling: on holiday, on business trips, or behind
a corporate VPN that exited in the US. Legal had to report the breach of the
residency promise, and support saw customers whose order history looked
incomplete because half of it lived in the other region.

In the tests an EU customer places 3 orders from Germany and then 4 from New
York. With the original router, **4 of the 7 orders** end up in the US store.

## Root cause
Data placement was decided per request from the client's current location.
The edge router geolocated the client IP and wrote to the store of that
region. But where a person is right now is not where their data belongs:
the legal home of the data is a property of the *account*, not of the
request. Any traveller, VPN user or mis-geolocated IP range therefore
scattered one account's data across regions.

## Solution
- **Pinned home region** (`HomeRegionDirectory`): at signup the account gets
  a home region, stored once in a small global directory. Signing in again
  from another country never moves it.
- **Forwarding routers** (`ResidencyRouter`): GeoIP now only picks the
  nearest router. That router looks up the account's home region and
  forwards the read or write there, so all 7 orders land in the EU store and
  reads from New York still see the whole history.
- **Refusal at the store** (`checked_put`): a store rejects a record whose
  account lives elsewhere with `ResidencyViolation`. A future routing bug
  fails loudly instead of leaking data quietly.
- **Audit** (`audit_misplaced`): lists every record stored outside its home
  region. Run it once after the fix to find what the old router misplaced
  (the 4 New York orders in the test) so it can be moved and erased.

## Trade-offs
- Travellers pay a cross-region round trip (about 80-100 ms between
  Frankfurt and Virginia) on every request. Caching non-personal data such as
  the catalogue at the edge keeps most page loads local.
- The directory is a global dependency. It is small and read-mostly, so it
  is replicated to every region and cached by routers; a lookup failure must
  block the write rather than fall back to geolocation.
- Moving a customer who really relocates needs an explicit migration job
  (copy, verify, switch the directory entry, delete the old copy), not a
  silent change.
- Logs, backups, analytics exports and search indexes need the same rule;
  pinning only the primary database leaves the other copies leaking.

## Run
```bash
python -m unittest -v test_solution.py
```
