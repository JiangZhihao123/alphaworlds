# Semi-synthetic market data

AlphaWorlds V0.1 uses historical hourly Uniswap v3 pool observations published by Qingran Zhou, Eric Liu and Alessio Brini in 2025. The authors deposited the Parquet files as a dataset on Zenodo and selected **CC BY 4.0** for that deposit. The license permits adapting and redistributing the data, including commercially, subject to attribution, a license link, an indication of changes, and its other terms. The generated observation manifest includes these credits in `attribution`. Preserve them with subsequent distributions. The authors do not endorse AlphaWorlds. [Versioned dataset and rights statement](https://zenodo.org/records/17302324) · [Authors' publication](https://doi.org/10.1145/3768292.3770392) · [License terms](https://creativecommons.org/licenses/by/4.0/legalcode.en)

## Retrieve and verify

From the project root, with Python 3.12 and the locked environment, run:

```sh
PYTHONPATH=packages/alphaworlds-core/src uv run --frozen python scripts/import_market_data.py
uv run --frozen pytest -q tests/unit/test_realistic.py
```

The importer saves `data/pool_hourly_data.parquet` and the publisher's record JSON in the ignored local data directory. To use a private mounted volume, pass `--directory /path/to/private/volume` and set `ALPHAWORLDS_MARKET_SOURCE` to the downloaded Parquet path for the archive tests. The importer checks the record license, size, publisher MD5, and pinned SHA-256 before saving. Generation independently checks the pinned bytes on every load. The smaller hourly file alone supplies this engine. [Download the pinned file](https://zenodo.org/records/17302324/files/pool_hourly_data.parquet?download=1) · [Publisher metadata](https://zenodo.org/api/records/17302324)

| File | Bytes | Publisher MD5 | SHA-256 |
| --- | ---: | --- | --- |
| `pool_hourly_data.parquet` | 14,313,055 | `650ae23ed014b819b843a537c7d79048` | `ed88166e388b3acf000783c354ba5888434f4c22a50c8e120cd8a6bb3dbdc58f` |

## Generator and time domains

Call `alphaworlds_core.realistic.generate_realistic` with a UUID, a nonnegative seed, mode, DSL family, target IC and `source=Path("data/pool_hourly_data.parquet")`. It returns the shared `WorldBundle`. Defaults are 8,000 visible hourly bars, one asset and three private test paths of 512 bars per asset. Replay requires the same world ID, seed, arguments, generator code, dependency versions and file hash.

The archive has 276,869 pool-hour records across ten pools. For one to four instruments we take, in order, USDC/WETH (500), WBTC/WETH (500), LINK/WETH (3000) and MATIC/WETH (3000). The first instrument is WETH priced in USDC. The other three are WBTC, LINK and MATIC priced in WETH, obtained by reciprocating the source prices and swapping high and low. Each instrument uses the source's volume for its base token. These instruments have different numeraires. Prices are rebased and base volumes are scaled per asset/path. No USD portfolio interpretation is implied.

All dates in the table are UTC. Each interval includes its start and excludes its end. The entire month of January 2023 separates the two generation domains. Within each domain the test interval is divided into one disjoint contiguous interval per test path.

| Mode | Calibration | Visible observations | Private test paths |
| --- | --- | --- | --- |
| Training | 2021-06-01 to 2021-09-01 | 2021-09-01 to 2022-06-01 | 2022-06-01 to 2023-01-01 |
| Blind | 2023-02-01 to 2023-05-01 | 2023-05-01 to 2024-01-01 | 2024-01-01 to 2024-07-01 |

The generator samples aligned 24-hour blocks with replacement inside each interval. Each block requires 24 consecutive valid OHLCV hours and a valid previous close in the same interval for **all** selected assets. The loader discards hours the authors flagged as missing and never joins returns across missing hours. A shared block draw preserves observed co-movement across assets. With-replacement sampling can reuse an hour within a path. Historical windows are finite, adjacent windows in a domain can share market regimes, and separately seeded paths do not establish statistical independence of the underlying market.

Each sampled background log return receives independent, centered Gaussian noise with standard deviation equal to 10% of its source candle's high-low log range. This keeps local volatility structure and avoids an exact return replay. Source bars can still have extreme wicks, and market and volume patterns can remain identifiable. The method does not anonymize the public archive or establish real-market transfer.

Separate random streams draw the causal DSL rule, exogenous features, market blocks and perturbations, and identifiers. Calibration uses 8,192 freshly sampled bars per asset from its exclusive interval to estimate the injection coefficient once. Public observations and test paths never participate in fitting. The requested IC is a population-scale target under orthogonality; realized total-return IC can differ materially across market periods.

Both members of a pair share features, base-volume series, source blocks, opening gaps, wick ratios, and background innovations. The signal calculated after candle t adds to the t→t+1 close-to-close log return. Each trajectory rebuilds open from its own prior close and the sampled gap, compounds its new close, and sets high/low from the new body's endpoints and the sampled wick ratios. An extra simulated candle supplies the final row's next-bar label. Public timestamps use an unrelated synthetic hourly clock.

Private test rows include `oracle` (the injected component), `background_return` and `background_open/high/low/close`. Volume is identical for the pair. Regenerating with the same configuration and `family="null", target_ic=0` reproduces the unmodified background for both visible and test paths. The private provenance lists exact historical windows, block start hours, pools, seed and hashes. Public observations contain the forward label only for training. Prediction inputs require the public observable-column allowlist and must always exclude the forward label.

A feature baseline fitted on realized visible close changes is frozen and assessed on each private path. Private diagnostics report its association with both injection and total return, plus the oracle’s association with total return.

The evaluator measures recovery of the injected component separately from predictive association with total returns. The historical market may contain other signals. An uninjected world means that the target injection was zero. Its other discoveries remain unverified, and it is ineligible for controlled-world false-positive rates.

## AC-04 verification

On 2026-12-07, the archive tests ran on Python 3.12.12, NumPy 2.5.5, SciPy 1.18.1 and Polars 1.44.2. They replayed four-asset worlds in both modes, regenerated the uninjected counterfactuals, compared oracle values with the public-feature DSL, and reconciled subsequent closes with labels. The local application storage check also wrote and read back all six families in both modes using the default one-asset dimensions. Across those 12 worlds it checked 96,000 observation rows and 18,432 private test rows. Source credit survived manifest publication, and the predictor-input filter excluded the oracle, forward labels and paired background.
