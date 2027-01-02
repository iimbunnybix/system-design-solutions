# System Design Solutions

Real scaling problems from distributed systems (sharding, ID generation, queues, consistency), each with root cause, a working Python implementation and tests.

Every problem folder has the same structure:

| File | Contents |
|---|---|
| `README.md` | The incident or requirement, root cause, solution and trade-offs |
| `solution.py` | Working implementation (Python standard library only) |
| `test_solution.py` | Tests that reproduce the problem and prove the fix |

## Problems

<!-- INDEX:START -->
| # | Problem |
|---|---|
| 001 | [Adding one cache server during a sale emptied the whole cache and took down the DB](problems/001-consistent-hashing-cache-scaling) |
| 002 | [URL shortener: random short codes started colliding, and the DB sequence became a bottleneck](problems/002-url-shortener-id-generation) |
| 003 | [Database CPU spikes to 100% every few minutes, exactly when the homepage cache entry expires](problems/003-cache-stampede-single-flight) |
| 004 | [Two schedulers both thought they were leader and charged the same subscriptions twice](problems/004-lease-fencing-tokens) |
| 005 | [Users saved their profile, the page reloaded with the old value, and some edits seemed to vanish](problems/005-read-your-writes-replica-lag) |
| 006 | [Items customers added to their cart on one device disappeared when they checked out on another](problems/006-multi-region-cart-crdt) |
| 007 | [One viral post made "like" requests time out, and the whole site slowed down with it](problems/007-hot-row-sharded-counter) |
| 008 | [The "is this username available?" check became the biggest source of database load](problems/008-bloom-filter-username-check) |
| 009 | [Basic-plan API keys got 2,000 requests a minute instead of 100, and the first fix throttled paying customers](problems/009-distributed-rate-limit-shared-store) |
| 010 | [Product search got slower with every catalog import, and "shoes running" returned nothing](problems/010-inverted-index-product-search) |
| 011 | [Whenever a celebrity posted, everyone's home feed froze for minutes and new posts from friends showed up late](problems/011-celebrity-timeline-fanout) |
| 012 | ["Finding drivers near you" took longer every month as the fleet grew, and the matching service fell over on Friday nights](problems/012-geohash-nearby-drivers) |
| 013 | [Products showed "out of stock" while the warehouse shelves were full, and some customers were charged for orders that never shipped](problems/013-saga-compensation-stuck-inventory) |
| 014 | [Users' saved settings flipped back to old values at random, and got much worse after a storage node came back from maintenance](problems/014-quorum-reads-stale-replica) |
| 015 | [Two replicas quietly disagreed for weeks, and the nightly repair job that should have fixed it ran for hours and saturated the network](problems/015-merkle-tree-replica-repair) |
| 016 | [During the flash sale half of all checkouts failed with 503, while analytics pings kept getting through](problems/016-priority-load-shedding) |
| 017 | [One database shard pegged at 100% CPU while the other seven idled, and event ingestion lagged by hours](problems/017-timestamp-key-hot-shard) |
| 018 | [Reminder notifications started arriving minutes late, and got later every week as the queue grew](problems/018-delayed-jobs-timing-wheel) |
| 019 | [A storage node lost power and then crash-looped on restart, and after a manual fix one account showed a wrong balance](problems/019-torn-write-log-recovery) |
| 020 | [The database cluster failed over dozens of times a day, and each time the "dead" primary turned out to be healthy](problems/020-phi-accrual-failure-detector) |
| 021 | [Two customers signed up with the same username after the user table was sharded](problems/021-cross-shard-unique-username) |
| 022 | [Users' profile edits silently reverted, but only when saved through one data center](problems/022-lww-clock-skew-hybrid-logical-clock) |
| 023 | [After a switch failure, two nodes both claimed to be leader and customer balances diverged](problems/023-split-brain-majority-leader-election) |
| 024 | [Search pages took half a second at p99 even though every shard answered in 10 ms on average](problems/024-hedged-requests-tail-latency) |
| 025 | [Customers got three "your video is ready" emails, and the transcoding queue never emptied](problems/025-visibility-timeout-heartbeat-redelivery) |
| 026 | [After a shard split, some users' profile changes "saved" successfully and then reverted](problems/026-stale-shard-map-misrouted-writes) |
| 027 | [A three-second database slowdown turned into a full outage that only ended when traffic was cut](problems/027-layered-retry-amplification) |
| 028 | [A 1,000-unit flash deal sold 1,250 units, and 250 customers got "sorry, cancelled" emails after paying](problems/028-flash-deal-oversell-escrow) |
| 029 | [One product went viral and a quarter of all page loads timed out on a single cache node, while the other nine sat idle](problems/029-hot-cache-key-replication) |
| 030 | [Fraud scoring was OOM-killed 16 seconds into a sale, and 16,400 orders were never checked](problems/030-credit-based-flow-control) |
| 031 | [The "newest listings" feed ended after 13 pages, and sellers said most of their listings never showed up](problems/031-scatter-gather-pagination-merge) |
| 032 | [Merchants changed a price, and shoppers kept seeing the old one for exactly 10 minutes even though the cache had been cleared](problems/032-cache-fill-from-lagging-replica) |
| 033 | [Messages users had deleted reappeared in their chats after a database node came back from a three-day repair](problems/033-tombstone-gc-zombie-resurrection) |
| 034 | [One tenant's month-end dashboard refresh timed out every query on one worker while nine others sat half idle](problems/034-bounded-load-consistent-hashing) |
| 035 | [One customer uploaded 2,000 reports and every other customer's export sat "queued" for over a minute and a half](problems/035-noisy-tenant-fifo-queue-fair-scheduling) |
| 036 | [Order events piled up for seconds at the lunch peak, though the log server's CPU and disk bandwidth were nearly idle](problems/036-per-write-fsync-group-commit) |
| 037 | [The weekly-active-users dashboard showed 7x more users than had signed up, and it grew with every shard added](problems/037-summed-shard-distinct-counts-hyperloglog) |
| 038 | [Large video uploads from phones kept restarting at 0% and most never finished, while users' mobile data ran out](problems/038-flaky-network-upload-restarts-from-zero) |
| 039 | [Customers saw "payment received" on orders that had already shipped, and warehouse dashboards showed paid orders stuck for days](problems/039-round-robin-partitions-reorder-order-events) |
| 040 | [Every night at 2 a.m. product pages slowed to a crawl and the database hit 100% CPU, right when the analytics export started](problems/040-nightly-scan-flushes-lru-cache) |
| 041 | [After the metadata leader crashed, the cluster sat with no leader for minutes while every node kept starting elections and logs showed the term climbing](problems/041-identical-election-timeouts-split-votes) |
| 042 | [The hourly ledger audit kept reporting thousands of dollars created or lost, but every account balanced when checked by hand](problems/042-cross-shard-audit-total-drifts-snapshot-reads) |
| 043 | [After a rack switch failed, customers on one rack kept seeing their old balance for 20 minutes even though every write was committed](problems/043-partitioned-leader-serves-stale-reads) |
| 044 | [After the rebalancer moved a busy shard to a new server, users found profile edits from the last few minutes undone and some new accounts gone](problems/044-shard-move-loses-writes-during-copy) |
| 045 | [After the cart cache restarted, shoppers' recently added items vanished even though every "add to cart" had returned success](problems/045-write-behind-cache-loses-acknowledged-writes) |
| 046 | [Minutes after a new API node joined, it fell over under every client's traffic while the old nodes sat idle](problems/046-least-loaded-balancer-herds-onto-new-node) |
| 047 | [The team tripled the consumers during a 3.6-million-message backlog, and the backlog drained no faster](problems/047-consumers-beyond-partition-count-sit-idle) |
| 048 | [After a big enterprise customer went live, one web server ran at six times its share and timed out while the other seven idled](problems/048-nat-source-ip-affinity-overloads-one-backend) |
| 049 | [Product-API pods were OOM-killed every few hours although the cache "held at most 10,000 entries"](problems/049-entry-count-cache-limit-oom-on-large-values) |
| 050 | [Product pages returned 500s on and off for the 20 minutes a pricing release took to roll out](problems/050-rolling-deploy-cache-format-change-crashes-old-pods) |
| 051 | [Clients kept getting connection errors from a cache node that had crashed, because it kept flipping back to "alive"](problems/051-stale-gossip-resurrects-dead-member) |
| 052 | [Customers saw money leave their account but never reach the recipient after a coordinator restart](problems/052-prepared-participant-timeout-abort-splits-transfer) |
| 053 | [Checkout failed with "duplicate key" on new orders after the order service scaled out](problems/053-hashed-worker-ids-collide-duplicate-snowflake-ids) |
| 054 | [After a price drop, customers saw the old price on some page loads and the new one on others for five minutes](problems/054-local-l1-cache-serves-stale-after-l2-update) |
| 055 | [Every scale-out of the order consumers caused a lag spike, because one new pod reshuffled a third of all partitions](problems/055-consumer-join-reshuffles-every-partition-cold-caches) |
| 056 | [The season leaderboard showed the wrong top 10, and every total on it was too low](problems/056-merged-shard-top-k-leaderboard-misses-true-leader) |
| 057 | [During a cricket final, live-score updates reached every fan minutes late because one subscriber was on a bad connection](problems/057-slow-subscriber-stalls-fan-out-for-everyone) |
| 058 | [One customer's corrupt upload took the PDF rendering service down for every customer within seconds](problems/058-poison-tenant-crashes-every-shared-worker) |
| 059 | [A price cut never appeared on the bestselling product page, while quiet products updated within minutes](problems/059-sliding-cache-ttl-hot-keys-never-refresh) |
| 060 | [One storage node crashed and 8% of profile reads failed, although every key had two healthy copies](problems/060-retries-pinned-to-same-dead-replica) |
| 061 | [Readers in Asia saw answers "replying to a deleted comment" for questions that had just been posted](problems/061-reply-replicated-before-question-shows-orphan-comments) |
| 062 | [After a 10-second traffic spike, the pricing service timed out every request for another 11 seconds](problems/062-overload-backlog-serves-only-timed-out-requests) |
| 063 | [The image queue autoscaled from 1 to 10 workers, but the backlog took 9½ minutes to drain and nine workers sat idle](problems/063-high-prefetch-consumer-hoards-queue-others-idle) |
| 064 | [The moment reads moved to the new cache cluster, product pages failed and the database read load jumped 21x](problems/064-cold-cache-cluster-cutover-overloads-database) |
| 065 | [After a dead disk was replaced, 150 user profiles came back old or "not found" although nothing was deleted](problems/065-empty-replacement-replica-counted-in-read-quorum) |
| 066 | [One multi-page invoice stopped every invoice email for the day while the producer retried it over and over](problems/066-oversized-event-payload-blocks-producer-queue) |
| 067 | [Like counts on popular posts drifted 15% above the real number, and the "fix" made them drop by 60%](problems/067-like-counter-replicas-double-count-on-redelivered-sync) |
| 068 | [The "s-z" user shard ran out of disk while the other three were half empty](problems/068-alphabet-range-shards-overload-one-shard) |
| 069 | [After a consumer restart, 721 orders from the morning were shipped a second time even though the consumer "deduplicated" messages](problems/069-dedup-ttl-shorter-than-replay-double-ships-orders) |
| 070 | [After moving to multi-worker app servers, logged-in users were bounced to the login page on most clicks](problems/070-process-salted-hash-routes-sessions-to-random-shards) |
| 071 | [Growing the metadata cluster from 3 to 5 nodes produced two leaders, and both accepted writes](problems/071-direct-membership-change-elects-two-leaders) |
| 072 | [After the orders database failed over, 79 orders customers had been told were placed did not exist](problems/072-async-replica-failover-loses-acknowledged-orders) |
| 073 | [A customer's video sat at "processing 40%" for three days while its worker was deadlocked and still heartbeating](problems/073-heartbeat-thread-keeps-hung-worker-lease-alive) |
| 074 | [Every customer was charged three times on the first of the month after billing scaled to three replicas](problems/074-every-replica-runs-the-monthly-billing-job) |
| 075 | [Readers saw a new comment, refreshed and it was gone, refreshed again and it was back](problems/075-replica-hopping-reads-make-comments-vanish-and-reappear) |
| 076 | [One storage node died and some keys were gone for good, although every key was "stored three times"](problems/076-adjacent-vnodes-put-all-replicas-on-one-machine) |
| 077 | [After going active-active across two regions, about half of all new orders disappeared from one region or the other](problems/077-active-active-auto-increment-ids-collide-orders-dropped) |
| 078 | [Password-reset emails sent at night arrived the next morning, and some never arrived at all](problems/078-size-only-batching-strands-messages-at-low-traffic) |
| 079 | [Customers charged up to four times for one order after the payment API scaled from 1 node to 4](problems/079-node-local-idempotency-cache-retries-on-other-node-double-charge) |
| 080 | [Login got slower every time the user database was re-sharded: each lookup by email queried all 64 shards](problems/080-lookup-by-non-shard-key-fans-out-to-every-shard) |
| 081 | [Orders shipped twice after broker hiccups, although the shipping consumer deduplicates by message id](problems/081-producer-retry-mints-new-message-id-dedup-misses-duplicates) |
| 082 | [One region went down and took the other two with it within minutes](problems/082-region-failover-sends-everything-to-nearest-region-cascade) |
| 083 | [Customers were billed twice after a GC pause let two workers run the nightly invoice job](problems/083-lock-released-by-wrong-worker-double-billing) |
| 084 | [We doubled the WebSocket gateways mid-event, but the 4 new servers sat idle while the old 4 stayed at 95% CPU](problems/084-websocket-scale-out-new-servers-stay-idle) |
| 085 | [One checkout host with a dying disk failed 1 in 10 orders for hours while every health check stayed green](problems/085-gray-failing-host-passes-health-checks-keeps-failing-requests) |
| 086 | [A routine rolling kernel patch moved 48 TB across the storage network and doubled read latency for a day](problems/086-rolling-reboot-triggers-full-re-replication-storm) |
| 087 | [Gift cards that had already been delivered showed "paid, awaiting delivery" after the consumer was made multi-threaded](problems/087-consumer-thread-pool-reorders-events-orders-stuck-in-paid) |
| 088 | [Origin traffic jumped when the CDN added more edge locations, although nothing on the site had changed](problems/088-every-cdn-edge-misses-to-origin-without-shield-tier) |
| 089 | [Search results stopped updating for every order after one checkout failed, and the indexer's memory kept climbing](problems/089-rolled-back-sequence-number-stalls-change-feed-forever) |
| 090 | [One storage node was down for a few hours, and then two healthy nodes crashed with full disks and writes started failing](problems/090-unbounded-hinted-handoff-fills-disks-and-crashes-healthy-nodes) |
| 091 | [Some storage servers carried 44 connections and timed out while others had only 17, though the plan assumed 30 each](problems/091-random-backend-subsets-overload-some-servers-while-others-idle) |
| 092 | [Every time the biggest customer ran its catalogue sync, pages for all the other customers got slow](problems/092-big-tenant-sync-evicts-every-small-tenant-from-shared-cache) |
| 093 | [A rebuilt replica downloaded the leader's snapshot 30 times in an hour and never rejoined, leaving the cluster one failure away from losing writes](problems/093-log-truncated-during-snapshot-transfer-follower-never-catches-up) |
| 094 | [A fourth coordination node was added "for redundancy", and the next zone outage stopped every write in the platform](problems/094-fourth-voter-in-second-zone-zone-outage-stops-all-writes) |
| 095 | [After bigger cache nodes joined the cluster, the hit rate fell and the old nodes ran out of memory while the new ones sat mostly empty](problems/095-equal-vnodes-on-mixed-size-nodes-small-nodes-evict-hot-keys) |
| 096 | [A write the cluster had acknowledged disappeared after two leader changes](problems/096-new-leader-commits-old-term-entry-acknowledged-write-overwritten) |
| 097 | [Two customers were told they won the same giveaway, and replicas showed a different winner than the primary](problems/097-statement-replication-replicas-pick-different-giveaway-winners) |
| 098 | [Adding one line to the top of a large file re-uploaded the entire file on every save](problems/098-one-byte-insert-reuploads-whole-file-fixed-size-chunks) |
| 099 | [Two replicas showed different emails for the same user for weeks, and repair jobs never fixed it](problems/099-same-millisecond-writes-replicas-disagree-forever) |
| 100 | [A limited sneaker drop showed "sold out" within minutes, but only a quarter of the pairs were ever sold](problems/100-abandoned-carts-hold-stock-forever-product-shows-sold-out) |
| 101 | [Stock updates were silently dropped for hours after the inventory service restarted](problems/101-stock-updates-silently-dropped-for-hours-after-the-inventory-service-restarted) |
| 102 | [Doubling a topic's partitions processed cancellations before their orders, and cancelled orders shipped](problems/102-doubling-topic-partitions-processed-cancellations-before-their-orders-and-cancelled-orders-shipped) |
| 103 | [Couriers were dispatched to cancelled orders because the status index lagged behind](problems/103-couriers-were-dispatched-to-cancelled-orders-because-the-status-index-lagged-behind) |
| 104 | [Flapping primary node took leadership back every time it returned; writes failed every 30 seconds](problems/104-flapping-primary-node-took-leadership-back-every-time-it-returned-writes-failed-every-30-seconds) |
| 105 | [Customers were throttled at 43% of their purchased API quota because it was split evenly across regions](problems/105-customers-were-throttled-at-43-percent-of-their-purchased-api-quota-because-it-was-split-evenly-across-regions) |
| 106 | [Duplicate order IDs after NTP stepped the clock back and the ID service was restarted](problems/106-duplicate-order-ids-after-ntp-stepped-the-clock-back-and-the-id-service-was-restarted) |
| 107 | [Order consumer down over a long weekend silently skipped four days of orders after restart](problems/107-order-consumer-down-over-a-long-weekend-silently-skipped-four-days-of-orders-after-restart) |
| 108 | [SMS provider suspended the account because the fixed-window rate limiter let twice the limit through at each minute boundary](problems/108-sms-provider-suspended-the-account-because-the-fixed-window-rate-limiter-let-twice-the-limit-through-at-each-minute-boundary) |
| 109 | [Payment authorisations waited 3x longer on sale day after only 7.5% more traffic because the pool was sized to run 90% busy](problems/109-payment-queue-wait-tripled-on-7-percent-more-traffic-because-workers-were-sized-to-run-90-percent-busy) |
| 110 | [Coordination service overloaded every night because each lock release woke all 500 waiting workers](problems/110-coordination-service-overloaded-because-every-lock-release-woke-all-500-waiting-workers) |
| 111 | [Opening a busy merchant's wallet took longer every month because each load replayed its whole event history](problems/111-opening-a-busy-merchants-wallet-took-longer-every-month-because-each-load-replayed-its-whole-event-history) |
| 112 | [One slow disk made every save slow because writes waited for all three copies](problems/112-one-slow-disk-made-every-save-slow-because-writes-waited-for-all-three-copies) |
| 113 | [The live order dashboard froze for the whole platform every night after one small market went to sleep](problems/113-one-quiet-partition-stops-all-results-of-the-stream-job) |
| 114 | [Every data-center power cut destroyed some customer files, although each file had three copies on three servers](problems/114-random-replica-placement-loses-data-in-every-power-cut) |
| 115 | [The network between two regions was full although almost nobody was editing anything](problems/115-two-regions-send-the-same-change-back-and-forth-forever) |
| 116 | [The nightly job took eight hours instead of two, while 19 of its 20 machines had nothing to do](problems/116-one-slow-machine-delays-the-whole-nightly-job) |
| 117 | [Every deploy logged out all users because sessions lived in server memory](problems/117-every-deploy-logged-out-all-users-because-sessions-lived-in-server-memory) |
| 118 | [Retrying a failed broadcast sent the same push notification five times](problems/118-retrying-a-failed-broadcast-sent-the-same-push-notification-five-times) |
| 119 | [Rate limiter memory grew with attack traffic because the sliding log stored every request, including rejected ones](problems/119-rate-limiter-memory-grew-with-attack-traffic-because-the-sliding-log-stored-every-request-including-rejected-ones) |
| 120 | [Second identical wallet top-up vanished because the queue deduplicated messages by content hash](problems/120-second-identical-wallet-top-up-vanished-because-the-queue-deduplicated-messages-by-content-hash) |
| 121 | [Guest checkouts all landed on one partition because their empty user id was the partition key](problems/121-guest-checkouts-all-landed-on-one-partition-because-their-empty-user-id-was-the-partition-key) |
| 122 | [Bulk order import created duplicate order ids because the id sequence wrapped within one millisecond](problems/122-bulk-order-import-created-duplicate-order-ids-because-the-id-sequence-wrapped-within-one-millisecond) |
| 123 | [After the balance service was rebuilt, every wallet showed only its last transaction as the balance](problems/123-rebuilt-wallets-showed-only-the-last-transaction-because-the-change-log-was-compacted) |
| 124 | [Doubling the cache servers cost twice as much and left every server almost as busy as before](problems/124-doubling-the-cache-servers-did-not-help-because-every-page-still-asked-every-server) |
| 125 | [Freshly uploaded photos showed as broken because the orphan cleaner deleted files whose database row was not written yet](problems/125-freshly-uploaded-photos-showed-as-broken-because-the-orphan-cleaner-deleted-files-whose-database-row-was-not-written-yet) |
| 126 | [The most-read help articles became slow because storage tiering moved documents to cold storage by age instead of by last access](problems/126-the-most-read-help-articles-became-slow-because-storage-tiering-moved-documents-to-cold-storage-by-age-instead-of-by-last-access) |
| 127 | [Product search returned nothing for twenty minutes every night because the reindex job rebuilt the live index in place](problems/127-product-search-returned-nothing-for-twenty-minutes-every-night-because-the-reindex-job-rebuilt-the-live-index-in-place) |
| 128 | [Cancelled orders were shipped because a failed update went to the retry topic and was applied after the cancellation](problems/128-cancelled-orders-were-shipped-because-a-failed-update-went-to-the-retry-topic-and-was-applied-after-the-cancellation) |
| 129 | [Newest-orders page showed hours-old orders first and the partner sync skipped orders, because ids came from per-server blocks](problems/129-newest-orders-page-showed-hours-old-orders-first-and-the-sync-skipped-orders-because-ids-came-from-per-server-blocks) |
| 130 | [Price changes took 16 minutes to reach shoppers although no cache kept prices longer than 10 minutes](problems/130-price-changes-took-16-minutes-to-reach-shoppers-although-no-cache-kept-prices-longer-than-10-minutes) |
| 131 | [Login rate limit stopped working during the big sale because the shared cache evicted the attempt counters](problems/131-login-rate-limit-stopped-working-during-the-big-sale-because-the-shared-cache-evicted-the-attempt-counters) |
| 132 | [Checkout failed for everyone while only the report endpoint was broken because one circuit breaker guarded the whole service](problems/132-checkout-failed-for-everyone-while-only-the-report-endpoint-was-broken-because-one-circuit-breaker-guarded-the-whole-service) |
| 133 | [Cache hit rate collapsed after the new collection launched, because LFU counts from last season never decayed](problems/133-cache-hit-rate-collapsed-after-the-new-collection-launched-because-lfu-counts-from-last-season-never-decayed) |
| 134 | [Abuse filter blocked thousands of normal API clients, because its count-min sketch was sized for a hundredth of today's traffic](problems/134-abuse-filter-blocked-thousands-of-normal-api-clients-because-its-count-min-sketch-was-sized-for-a-hundredth-of-todays-traffic) |
| 135 | [Order inserts slowed down as the table grew, because random UUID keys sent every insert to a different index page](problems/135-order-inserts-slowed-down-as-the-table-grew-because-random-uuid-keys-sent-every-insert-to-a-different-index-page) |
| 136 | [Product prices reverted to old values, because a retried producer batch landed after the batch sent behind it](problems/136-product-prices-reverted-to-old-values-because-a-retried-producer-batch-landed-after-the-batch-sent-behind-it) |
| 137 | [Support agent's notes vanished when two regions edited the same ticket, because last-write-wins cannot tell concurrent edits from updates](problems/137-support-agents-notes-vanished-when-two-regions-edited-the-same-ticket-because-last-write-wins-cannot-tell-concurrent-edits-from-updates) |
| 138 | [Checkout API answered almost nothing in time during a traffic spike, because its unbounded FIFO queue served requests clients had abandoned](problems/138-checkout-api-answered-almost-nothing-in-time-during-a-traffic-spike-because-its-unbounded-fifo-queue-served-requests-clients-had-abandoned) |
| 139 | [Replacing one failed cache node caused twice the cache misses, because the new host got new ring positions from its new name](problems/139-replacing-a-failed-cache-node-caused-twice-the-cache-misses-because-the-new-host-got-new-ring-positions-from-its-new-name) |
| 140 | [One shard ran out of disk while the cluster was a third empty, because tenants were placed by hash and could not be moved](problems/140-one-shard-ran-out-of-disk-while-the-cluster-was-a-third-empty-because-tenants-were-placed-by-hash-and-could-not-be-moved) |
| 141 | [Customers' new orders "disappeared" for minutes during a bulk catalog import, because the importer wrote faster than the replicas could replay](problems/141-users-saw-orders-missing-for-minutes-after-a-bulk-import-because-the-importer-outran-replica-replay) |
| 142 | [Every request timed out while the database was merely slower, because a fixed concurrency limit let too many requests wait](problems/142-every-request-timed-out-when-the-database-slowed-because-a-fixed-concurrency-limit-let-too-many-requests-wait) |
| 143 | [An acknowledged write was lost when one replica died, because the coordinator counted a retried ack from the same replica twice](problems/143-an-acknowledged-write-was-lost-when-one-replica-died-because-the-coordinator-counted-a-retried-ack-from-the-same-replica-twice) |
| 144 | [Healthy storage nodes were declared dead during re-replication, because their heartbeats queued behind 64 MB chunks on the same connection](problems/144-healthy-storage-nodes-were-declared-dead-during-re-replication-because-their-heartbeats-queued-behind-64-mb-chunks-on-the-same-connection) |
| 145 | [EU customers' data was written to the US region whenever they travelled, because requests were routed by IP geolocation](problems/145-eu-customers-data-was-written-to-the-us-region-whenever-they-travelled-because-requests-were-routed-by-ip-geolocation) |
| 146 | [An accidental DELETE was copied to every replica within seconds, and there was nothing to restore from](problems/146-an-accidental-delete-was-copied-to-every-replica-within-seconds-and-there-was-nothing-to-restore-from) |
| 147 | [In-app notifications went missing after every subscriber crash, because it acknowledged messages before processing them](problems/147-in-app-notifications-went-missing-after-every-subscriber-crash-because-it-acknowledged-messages-before-processing-them) |
| 148 | [Clients kept calling crashed instances for hours, because service discovery only removed instances that shut down cleanly](problems/148-clients-kept-calling-crashed-instances-for-hours-because-service-discovery-only-removed-instances-that-shut-down-cleanly) |
<!-- INDEX:END -->

## Run the tests

```bash
python run_tests.py                       # all problems
cd problems/<folder> && python -m unittest -v
```

Requires Python 3.10+. No third-party packages.

## Author

Hrishikesh Jadhav
