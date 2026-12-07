# AC-06 and the owner’s evolution graph

**AC-06 and the owner’s evolution graph passed locally on 2026-12-07 at `4acecafe8b8ac2a350390f30a058be474d674eae`, schema `0007_blind_archives`.** This closes the three objections in the [previous scoring review](scoring-review.md).

The review used disposable PostgreSQL 16.11 with separate application, worker and migration logins, filesystem artifacts and Python 3.12.12 on macOS arm64. Test-only sessions supplied owner identities. Owners created private Agents and credentials through the application, used MCP over loopback HTTP and opened the standalone Next.js site in Chrome 158.0.8127.108.

## Feedback, allocation and erasure

- In both world types the signed observation file matched its manifest hash and columns. Training feedback changed from `NOT_READY` to the same revealed result in MCP and the owner report. Blind feedback returned `TRUTH_UNAVAILABLE` before and after scoring. Individual blind metrics stayed null. At 4/5 only progress was available. At 5/5 the aggregate matched storage and unsupported recovery withheld its value, denominator and interval. Public responses contained no private artifact links.
- Two distinct owners reached allocation in concurrent PostgreSQL transactions. For **each world type**, ten ordinary worlds split 5/5 with zero overlap. A second race over five prepared and five ordinary worlds gave each owner an intact cohort. A version that had consumed its prepared draw was refused with four ordinary worlds in stock. Adding the fifth made precisely those five available and preserved the next prepared draw for the other owner.
- The account-deletion request and maintenance command removed one owner. All 60 reservations survived, including that owner’s 30 worlds, eight of which had never been delivered. A third owner received `NO_WORLD_AVAILABLE` at zero and four fresh worlds per type, then received exactly the five new worlds in each pool.

## Migration and late completion

The historical applications from `72f687c` (evaluator 0.1.0) and `4f6292f` (0.1.1 before 0006) each enrolled two owners in the same 12 Controlled worlds. Their respective workers sealed one cohort per evaluator before upgrade and scored 11/12 in the other. The 0.1.0 writer published six-world FPR and recovery denominators and a recovery interval.

Migration 0006 excluded all 25 old blind worlds from fresh allocation, including one never assigned. Migration 0007 preserved the canonical hashes of both sealed originals. The current worker closed the queued 0.1.1 job and left the 0.1.0 job at zero attempts for its matching worker. Both late results entered the private archive.

| Evaluator | Enrollment | Completed cohorts | Private archives | Graph points |
| --- | --- | ---: | ---: | ---: |
| 0.1.0 | Before 0006 | 2 | 2 | 0 |
| 0.1.1 | Before 0006 | 2 | 2 | 0 |
| 0.1.1 | Fresh matched draws | 4 | 0 | 4 |

Both legacy applications returned the withholding marker on MCP batch lookup, MCP history and owner history. Current readers returned null metrics with `historical_disclosure_policy`. MCP text and structured results agreed. Completion totals stayed visible. PostgreSQL denied application and worker logins access to the originals. Chrome displayed both historical notices on the owner’s page. Filtering to that version showed zero curves, zero metric rows and no historical denominators in the rendered response.

## Comparable versions

One owner completed two versions in each world type. The signed recovery estimates, contributing world counts and cohort sizes in Chrome matched the owner API.

```text
Controlled recovery           -0.02 (15/20)    0.002 (15/20)
Realistic injected recovery    0.029 (15/20)   0.064 (15/20)
```

Each type had its own curve. Changing the difficulty, changing path length or introducing one differing declaration kept those cohorts outside the matched curve. Paging through assignments preserved the curve. A five-world Realistic cohort had insufficient support and a null comparison key.

Four further 20-world Controlled cohorts used the existing frozen calibration, identical mechanism counts, difficulty and geometry. Three had sealed under `07683dc` at 0006 and retained their metric hashes and keys through 0007. The fourth sealed after upgrade from 19/20. All four released recovery over 15 worlds. Chrome displayed the two ordinary cohorts as separate reports and connected the two pre-registered cohorts. Comparable inventory comes from the [prepared-draw command](../protocol/research.md#running-a-matched-version-comparison).

All 11 targeted PostgreSQL tests passed, including the signed-in browser test. The separate Playwright grouping check passed for different evaluators, calibrations, world types, protocols and missing support. The Realistic source matched its pinned SHA-256 `ed88166e388b3acf000783c354ba5888434f4c22a50c8e120cd8a6bb3dbdc58f`. [Comparison tests](../../tests/integration/test_comparisons.py) · [Archive test](../../tests/integration/test_blind_archive.py) · [Browser checks](../../tests/e2e/web-cohorts.spec.ts) · [Licensed archive](../science/market-data.md)
