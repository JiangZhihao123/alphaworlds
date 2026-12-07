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

Call `alphaworlds_core.realistic.generate_realistic` with a UUID, a nonnegative seed, mode, DSL family, target IC and `source=Path("data/pool_hourly_data.parquet")`. It returns the shared `WorldBundle`. Defaults are 8,000 visible hourly bars, one asset and three private paths of 512 bars per asset. New worlds use `realistic-uniswap-v2` and fresh world IDs. Replay requires the original generator, dependencies, arguments and archive hash. Frozen `realistic-uniswap-v1` worlds retain their original data and manifests. Revision `eb3b0e3` contains the v1 generator.

The archive has 276,869 pool-hour records across ten pools. For one to four instruments we take, in order, USDC/WETH (500), WBTC/WETH (500), LINK/WETH (3000) and MATIC/WETH (3000). WETH is priced in USDC. WBTC, LINK and MATIC are priced in WETH by reciprocating source prices and exchanging high and low. Each synthetic asset starts at 100 in its own numeraire.

All dates in the table are UTC. Each interval includes its start and excludes its end. The entire month of January 2023 separates the two generation domains. Within each domain the test interval is divided into one disjoint contiguous interval per test path.

| Mode | Calibration | Visible observations | Private test paths |
| --- | --- | --- | --- |
| Training | 2021-06-01 to 2021-09-01 | 2021-09-01 to 2022-06-01 | 2022-06-01 to 2023-01-01 |
| Blind | 2023-02-01 to 2023-05-01 | 2023-05-01 to 2024-01-01 | 2024-01-01 to 2024-07-01 |

## Market background and volume

Each synthetic 24-hour segment draws a completed, aligned 24-hour reference block with replacement from its own interval. All assets must have consecutive, author-observed OHLC and positive transaction counts, including the previous hour used for the opening gap. Each asset needs at least one open-to-close move in the reference block. These rules condition the model on active market regimes. Shorter final segments use the same procedure. Historical windows are finite and their volatility regimes can recur.

For each synthetic hour, draw a reference hour uniformly from the block for its joint pool activity and wick-occurrence pattern. Let `K` be that hour's recorded `txCount` for one pool. Both token-quantity columns are zero throughout both visible intervals for all four pools, including 26,001 observed training pool-hours and 23,296 observed blind pool-hours with positive transaction counts. The physical size of a pool transaction in these windows is unknown. Across **all** intervals, `volume` sums `K` independent exponential event sizes with a simulator-defined mean of one unit. The aggregate has distribution `Gamma(K, scale=1)` and conditional mean and variance `K`. This uses the observed distribution of activity, including its cross-asset dependence, without assigning a historical token or dollar amount. The public field unit is **normalized synthetic volume**.

For prices, each reference hour contributes its log opening gap and open-to-close log return for every asset. Every synthetic hour draws 24 fresh independent standard-normal weights shared across those columns. The weighted sums divided by `sqrt(24)` sample centered gaps and bodies with the reference block's joint second moments. Each asset scales both by `sqrt(K / block_mean_txCount)`, so busy hours have higher conditional price variance. For each observed upper or lower wick occurrence, the simulator draws a fresh exponential log excursion with the block's mean positive excursion on that side. It applies these excursions to the endpoints of the new candle. Reference block dates identify the historical data for these estimates. Synthetic hours have their own clock and fresh directions.

Separate random streams govern the DSL rule, observable features, block selection, hourly innovations, wick lengths, event sizes and IDs. Calibration fits the injection once using 8,192 simulated bars per asset from its exclusive interval. A positive target must produce representable variation in the realized returns. Total-return IC in an evaluation period can differ from the requested calibration target.

The paired worlds share reference blocks, generated background, volume, features and identifiers. The signal observed at close t adds to the t→t+1 close-to-close log return. Each trajectory opens from its own preceding close and simulated gap. An extra candle supplies the final row's forward label. Replaying with the same configuration and `family="null", target_ic=0` reproduces the counterfactual. The private paths include `oracle`, `background_return` and `background_open/high/low/close`. Only training observations include the forward label. Prediction inputs use the observable-column allowlist. The private provenance records the seed, chronology of reference blocks, pools, field semantics, runtime and hashes.

A baseline fitted on realized visible close changes is frozen for each private path. The oracle measures the injected component. The generator imposes zero conditional directional drift on its background while retaining market-dependent dispersion, co-movement and activity. Directional predictability in the original market and transfer to future markets remain open questions. Uninjected semi-synthetic worlds remain ineligible for controlled-world false-positive rates.

## AC-04 verification

The 2026-12-07 checks used the pinned archive, Python 3.12.12, NumPy 2.5.5, SciPy 1.18.1 and Polars 1.44.2. The four-asset null comparison below uses development UUID `f24a1325-5df8-4bf9-8452-71ecd0be8bba` and seed `7359455`. Each visible panel has 32,000 rows and each private path has 2,048. The near-flat count uses only public `(high-low)/close < 1e-12` after the first bar of each asset.

| Measurement | Training v1 | Training v2 | Blind v1 | Blind v2 |
| --- | ---: | ---: | ---: | ---: |
| Visible rows with positive volume | 0 | 32,000 | 0 | 32,000 |
| Positive-volume rows on private paths 1 / 2 / 3 | 0 / 0 / 0 | 2,048 / 2,048 / 2,048 | 0 / 1,472 / 2,044 | 2,048 / 2,048 / 2,048 |
| Near-flat visible bars in the uninjected world | 622 | 0 | 354 | 0 |
| Near-flat visible bars in each of five injected families at IC 0.01 | 0 | 0 | 0 | 0 |

In an independent 84-configuration check covering both domains, all six families and one to four assets, all 2,112,000 visible and 405,504 private volume values were finite and positive. Regenerating the empirical event counts and unit-size draws reproduced the volume bytes. A separate 48-world check found zero near-flat bars across both labels. These are regression cases, including matched worlds.

On the same four-asset null comparison, WETH/USDC hourly return standard deviation in the sampled reference blocks and generated prices was 0.00963 and 0.00949 in training, 0.00522 and 0.00530 in blind. The maximum absolute difference across the four-asset return correlation matrix was 0.025 and 0.022 respectively. The price-range/activity association was weaker in the simulation. For WETH/USDC the correlation of log range with `log1p(txCount)` in the reference and `log1p(volume)` in the generated data was 0.637 and 0.382 in training, 0.678 and 0.383 in blind.

An independent exact lookup rounded the opening-gap and two wick ratios to nine decimal places and searched all ten public pools in both price directions. At one asset, v1 identified 7,966–7,991 of 8,000 visible source hours per world using the development UUID above and seeds `7359455`, `36519`, and `98312` in each domain. On 18 private paths its historical next-hour forecast had total-return IC 0.850–0.970. In v2, 48,000 visible and 9,216 private bars produced 16 and 2 candidate matches respectively. None belonged to the actual reference block. In a separate 40-world weak-signal study (20 per domain, three paths each, linear IC 0.03), each v2 world had at most ten candidate rows, too few for the previous 193-coefficient historical residual fit. Study world `i` used seed `49199+i` and `uuid5(NAMESPACE_URL, f"review-public-fit-v1:{mode}:{i}")`, with `i` from 0 through 19.

Giving a nearest-neighbor forecast the correct pool and date partition, its mean private total-return IC from current price ratios was 0.0002 in training and 0.0070 in blind for v2, compared with 0.942 and 0.934 for v1. An eight-neighbor forecast using four completed candles and activity gave −0.0013 and −0.0092 on v2. Both methods' world-level 95% intervals included zero in both domains. These checks bound the measured historical replay shortcuts. The archive is public and volatility regimes can remain recognizable.

For the same development UUID, seed and a linear IC 0.01 world, three fresh macOS processes per case measured generation after imports, including archive verification and baseline fitting. The table gives median elapsed time and maximum process RSS in MiB. Polars used two threads and BLAS one.

| Generator | Training, 1 asset | Blind, 1 asset | Training, 4 assets | Blind, 4 assets |
| --- | ---: | ---: | ---: | ---: |
| v1 | 109 ms / 204 MiB | 40 ms / 203 MiB | 98 ms / 256 MiB | 96 ms / 252 MiB |
| v2 | 38 ms / 193 MiB | 38 ms / 193 MiB | 96 ms / 237 MiB | 96 ms / 238 MiB |

The local filesystem artifact store wrote and read all six families in both modes at default dimensions, covering 96,000 public rows and 18,432 private rows. The published schema carried the synthetic unit and source credit. The predictor projection excluded forward labels, the oracle and paired background. An attempted v2 write under a frozen v1 development UUID failed the existing content-hash check, and all five v1 objects retained their original bytes.
