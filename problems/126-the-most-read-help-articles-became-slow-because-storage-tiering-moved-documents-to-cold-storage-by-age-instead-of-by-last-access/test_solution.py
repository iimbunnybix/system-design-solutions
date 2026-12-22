import unittest

from solution import (
    COLD,
    HOT,
    IDLE_DAYS_BEFORE_COLD,
    PROMOTE_READS,
    Document,
    access_based_tier,
    naive_tier,
    simulate,
)

TODAY = 1_000
FIRST_DAY = TODAY
LAST_DAY = TODAY + 59
POPULAR_READS_PER_DAY = 50


def help_centre() -> list[Document]:
    """Two old, popular articles, one old article nobody reads, one new draft."""
    return [
        Document("reset-password", created_day=TODAY - 700),
        Document("update-card", created_day=TODAY - 400),
        Document("legacy-plan-faq", created_day=TODAY - 500),
        Document("new-draft", created_day=TODAY - 5),
    ]


def daily_reads() -> dict[int, list[str]]:
    """Popular articles are read every day; the old FAQ is read once, on day 40."""
    reads: dict[int, list[str]] = {}
    for day in range(FIRST_DAY, LAST_DAY + 1):
        reads[day] = ["reset-password"] * POPULAR_READS_PER_DAY + ["update-card"] * 10
    reads[FIRST_DAY + 40].append("legacy-plan-faq")
    return reads


def tiers(documents: list[Document]) -> dict[str, str]:
    return {document.doc_id: document.tier for document in documents}


class ReproduceProblem(unittest.TestCase):
    def test_old_popular_article_is_sent_to_cold_storage(self):
        self.assertEqual(naive_tier(Document("reset-password", TODAY - 700), TODAY), COLD)

    def test_almost_every_read_hits_the_cold_tier(self):
        result = simulate(help_centre(), daily_reads(), FIRST_DAY, LAST_DAY, use_access_rule=False)
        # Only the first day's reads happen before the first nightly run.
        self.assertEqual(result.hot_reads, 60)
        self.assertEqual(result.cold_reads, 3541)


class FixAccessBasedTiering(unittest.TestCase):
    def test_popular_articles_stay_hot(self):
        documents = help_centre()
        simulate(documents, daily_reads(), FIRST_DAY, LAST_DAY, use_access_rule=True)
        self.assertEqual(tiers(documents)["reset-password"], HOT)
        self.assertEqual(tiers(documents)["update-card"], HOT)

    def test_only_the_single_stray_read_hits_the_cold_tier(self):
        result = simulate(help_centre(), daily_reads(), FIRST_DAY, LAST_DAY, use_access_rule=True)
        self.assertEqual(result.cold_reads, 1)

    def test_unread_documents_still_go_cold(self):
        documents = help_centre()
        simulate(documents, daily_reads(), FIRST_DAY, LAST_DAY, use_access_rule=True)
        self.assertEqual(tiers(documents)["legacy-plan-faq"], COLD)
        self.assertEqual(tiers(documents)["new-draft"], COLD)

    def test_hot_document_goes_cold_exactly_after_the_idle_period(self):
        document = Document("faq", created_day=0, read_days=[TODAY])
        self.assertEqual(access_based_tier(document, TODAY + IDLE_DAYS_BEFORE_COLD - 1), HOT)
        self.assertEqual(access_based_tier(document, TODAY + IDLE_DAYS_BEFORE_COLD), COLD)


class FixPromotionHysteresis(unittest.TestCase):
    def test_one_stray_read_does_not_promote(self):
        document = Document("faq", created_day=0, tier=COLD, read_days=[TODAY])
        self.assertEqual(access_based_tier(document, TODAY), COLD)

    def test_repeated_reads_promote_back_to_hot(self):
        read_days = [TODAY - 2, TODAY - 1, TODAY][:PROMOTE_READS]
        document = Document("faq", created_day=0, tier=COLD, read_days=read_days)
        self.assertEqual(access_based_tier(document, TODAY), HOT)

    def test_reads_older_than_the_window_do_not_count(self):
        document = Document("faq", created_day=0, tier=COLD,
                            read_days=[TODAY - 9, TODAY - 8, TODAY])
        self.assertEqual(access_based_tier(document, TODAY), COLD)

    def test_only_the_two_quiet_documents_change_tier_once_each(self):
        result = simulate(help_centre(), daily_reads(), FIRST_DAY, LAST_DAY, use_access_rule=True)
        self.assertEqual(result.tier_changes, 2)


if __name__ == "__main__":
    unittest.main()
