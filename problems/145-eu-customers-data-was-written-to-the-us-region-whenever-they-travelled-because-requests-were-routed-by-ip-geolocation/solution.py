"""Keep each customer's data in their home region, wherever they travel.

The shop runs one data store in the EU and one in the US. The edge router
picked the store from the client's IP geolocation on every request, so an EU
customer ordering from a New York hotel had those orders written to the US
store. That breaks the EU data-residency promise and splits the customer's
history across two regions.

The fix pins a home region to each account once, at signup, in a global
directory. Routers forward every read and write to that home region no matter
where the request arrives, each regional store refuses records for accounts
that do not live there, and an audit lists records that are already misplaced.
"""
from __future__ import annotations

from dataclasses import dataclass, field

EU = "eu"
US = "us"
# Where the IP-geolocation lookup sends each country (simplified).
COUNTRY_TO_REGION = {"DE": EU, "FR": EU, "IE": EU, "US": US, "CA": US}


class ResidencyViolation(Exception):
    """A record was about to be stored outside its account's home region."""


class UnknownAccount(KeyError):
    """The directory has no home region for this account."""


@dataclass(frozen=True)
class StoredRecord:
    account_id: str
    data: str


@dataclass
class RegionalStore:
    """The data store of one region (a dict standing in for a database)."""
    region: str
    records: dict[str, StoredRecord] = field(default_factory=dict)

    def put(self, record_id: str, account_id: str, data: str) -> None:
        """Store without any residency check (what the original code did)."""
        self.records[record_id] = StoredRecord(account_id, data)

    def records_of(self, account_id: str) -> dict[str, str]:
        """All records of one account in this region."""
        found = {}
        for record_id, record in self.records.items():
            if record.account_id == account_id:
                found[record_id] = record.data
        return found


def region_for_country(country: str) -> str:
    """Map a geolocated country to a region, as the edge router does."""
    if country not in COUNTRY_TO_REGION:
        raise ValueError(f"no region configured for country {country!r}")
    return COUNTRY_TO_REGION[country]


# --- the original, buggy version ---------------------------------------------
def naive_write(stores: dict[str, RegionalStore], request_country: str,
                account_id: str, record_id: str, data: str) -> str:
    """Original routing: the client's current location picks the store."""
    region = region_for_country(request_country)
    stores[region].put(record_id, account_id, data)
    return region


# --- the fix -------------------------------------------------------------------
class HomeRegionDirectory:
    """Global, replicated map of account -> home region, written once at signup."""

    def __init__(self) -> None:
        self._home_by_account: dict[str, str] = {}

    def register(self, account_id: str, signup_country: str) -> str:
        """Pin the home region at signup; a second signup never moves it."""
        if account_id in self._home_by_account:
            return self._home_by_account[account_id]
        home = region_for_country(signup_country)
        self._home_by_account[account_id] = home
        return home

    def home_of(self, account_id: str) -> str:
        """The account's home region; unknown accounts are an error, not a guess."""
        if account_id not in self._home_by_account:
            raise UnknownAccount(account_id)
        return self._home_by_account[account_id]


def checked_put(store: RegionalStore, directory: HomeRegionDirectory,
                record_id: str, account_id: str, data: str) -> None:
    """Store a record only if this store is the account's home region.

    This is the second line of defence: even a buggy router cannot place
    data in the wrong region, because the store itself refuses it.
    """
    home = directory.home_of(account_id)
    if home != store.region:
        raise ResidencyViolation(
            f"account {account_id} lives in {home}, refusing write in {store.region}")
    store.put(record_id, account_id, data)


@dataclass
class ResidencyRouter:
    """The router in one region; it forwards requests to the account's home region."""
    local_region: str
    directory: HomeRegionDirectory
    stores: dict[str, RegionalStore]
    forwarded_requests: int = 0

    def write(self, account_id: str, record_id: str, data: str) -> str:
        """Write to the home region and return which region stored the record."""
        home = self.directory.home_of(account_id)
        # Forwarding costs one cross-region round trip for travellers; that is
        # the price of keeping the data where the customer's contract says.
        if home != self.local_region:
            self.forwarded_requests += 1
        checked_put(self.stores[home], self.directory, record_id, account_id, data)
        return home

    def read_all(self, account_id: str) -> dict[str, str]:
        """Read the account's records from its home region only."""
        home = self.directory.home_of(account_id)
        return self.stores[home].records_of(account_id)


def router_for_request(request_country: str, directory: HomeRegionDirectory,
                       stores: dict[str, RegionalStore]) -> ResidencyRouter:
    """GeoIP now only picks the nearest *router*, never where data is stored."""
    return ResidencyRouter(region_for_country(request_country), directory, stores)


@dataclass(frozen=True)
class MisplacedRecord:
    record_id: str
    account_id: str
    found_in: str
    home_region: str


def audit_misplaced(stores: dict[str, RegionalStore],
                    directory: HomeRegionDirectory) -> list[MisplacedRecord]:
    """List every record stored outside its account's home region.

    Run this once after deploying the fix to find the data the old router
    already put in the wrong place, so it can be moved and erased.
    """
    misplaced = []
    for region in sorted(stores):
        for record_id, record in sorted(stores[region].records.items()):
            home = directory.home_of(record.account_id)
            if home != region:
                misplaced.append(MisplacedRecord(record_id, record.account_id, region, home))
    return misplaced
