# Promotion calibration: paired and serial dependence

## Scope

`tools/analytics/promotion_calibration.py` is a synthetic calibration harness for the binary promotion gate. It does not measure live Ares strength, and none of its synthetic results are promotion evidence.

The production estimator in `strength_statistics.py` is unchanged. This work adds stress scenarios so we can test the existing paired bootstrap against dependence patterns that its current independent-pair resampling assumption does not represent.

## Outcome model

Each experimental unit is a two-game pair with the same opening seed and inverted challenger colour. Individual games remain binary:

- challenger win;
- baseline win.

There is no draw outcome for a valid RedWar game. A pair with one win for each system is a split pair, not a game draw.

For a nominal Elo difference \(\Delta\), the base challenger log-odds are:

\[
\eta = \Delta \frac{\ln(10)}{400}.
\]

The simulator can add three nuisance effects.

### Shared pair effect

Each pair receives one latent effect \(u_j\), shared by both games in that pair:

\[
u_j \sim \mathcal{N}(0,\sigma_u^2).
\]

This creates within-pair dependence: both games experience the same latent opening/pair difficulty.

### Serial pair dependence within a stage

Within each promotion stage, the latent effect follows a stationary AR(1) process:

\[
u_j = \rho u_{j-1} +
\sigma_u\sqrt{1-\rho^2}\epsilon_j,
\qquad \epsilon_j\sim\mathcal{N}(0,1).
\]

Here `rho` is the lag-one correlation of the **latent logit effects**, not the
correlation of the observed binary game outcomes. Bernoulli sampling adds
outcome noise, so the observed outcome correlation is generally smaller.

At a stage boundary the process is restarted from its stationary marginal. The default stage sizes are:

| Promotion games added | New pairs |
|---:|---:|
| 96 | 48 |
| 96 | 48 |
| 128 | 64 |
| 192 | 96 |
| **512 total** | **256 total** |

This reset models the promotion collector's process restart between stages. It is a synthetic stress model, not an estimate of the actual C++ engine's TT influence.

### Challenger colour advantage

An optional colour effect is added with opposite signs:

\[
\eta_{\text{white}} = \eta + u_j + c,
\qquad
\eta_{\text{black}} = \eta + u_j - c.
\]

It allows us to test whether colour inversion removes a fixed first-player advantage in expectation.

The final per-game outcome is sampled as a Bernoulli event with probability \(\operatorname{logistic}(\eta_{\text{colour}})\).

## Reported measures

For each synthetic cell, the harness reports:
- accept, reject and continue counts;
- empirical acceptance/rejection rates;
- a one-sided 95% Clopper-Pearson upper bound for the empirical acceptance rate;
- mean stopping games and stopping-stage counts;
- the pair-effect SD, AR(1) coefficient, colour advantage and stage partition.

The confidence bound describes Monte-Carlo uncertainty across independent synthetic experiments. It is not the same as the bootstrap interval inside one promotion decision.

The production promotion gate currently uses **2,000 paired-bootstrap replicates
per sequential look**. The calibration harness defaults to 250 for quick screening
runs, and records `matches_production_bootstrap_budget=false` for those results.
A final calibration intended to reproduce the production decision procedure must
explicitly use `--bootstrap-replicates 2000`.

For example, zero false accepts in 40 calibration experiments still has a one-sided 95% upper bound above 5%. A small test suite can provide a quick regression check, but cannot establish a 5% type-I error rate.

## Execution budget and grid partitioning

The manual `promotion_calibration.yml` launcher estimates the maximum work as:

```
experiments × bootstrap_replicates × Elo_cells × sequential_looks
```

It uses the production `PROMOTION_STAGES` count, currently four looks. This is a conservative upper bound because a simulation that reaches an early terminal decision uses fewer looks.

The launcher caps one dispatch at 1,000,000 bootstrap replications across all looks. For example, 100 experiments × 2,000 replicates × 1 Elo cell × 4 looks = 800,000 units; the same settings across six cells would require up to 4,800,000 and must be split across dispatches or reduced.

When splitting a grid into one-cell dispatches, predeclare non-overlapping seed blocks in the governing protocol. For a common base seed `S` and an equal `E` experiments per cell, cell index `i` (zero-based) uses base seed `S + 2 × E × i`. This matches the seed-block reservation used by `run_calibration_grid`. Each artifact records its base seed; do not reuse a block between dispatches. If cell experiment counts differ, reserve blocks cumulatively using twice the total number of preceding experiments.

## Example scenarios

IID baseline:

```bash
python tools/analytics/promotion_calibration.py \
  --deltas 0 50 100 200 \
  --experiments 100 --bootstrap-replicates 250 --seed 23
```

Pair and serial dependence stress:

```bash
python tools/analytics/promotion_calibration.py \
  --deltas -50 0 50 100 \
  --experiments 100 --bootstrap-replicates 250 \
  --pair-logit-sd 0.8 --pair-ar1-rho 0.7 \
  --challenger-white-advantage-elo 25 \
  --stage-pair-counts 48 48 64 96 \
  --seed 29 --output promotion-dependence-stress.json
```

These values are illustrative stress parameters, not estimated RedWar engine parameters. A serious calibration campaign must predeclare a grid wide enough to span plausible dependence levels and enough independent experiments to make the upper confidence bound informative.

## Interpretation rules

1. Compare IID and dependent scenarios at the same nominal \(\Delta\), stage schedule, experiment count and bootstrap budget.
2. Do not equate observed acceptance rate with the production gate's nominal alpha without considering Monte-Carlo uncertainty.
3. If acceptance is inflated under serial dependence, the current independent-pair bootstrap is not calibrated for that scenario.
4. Do not tune the production threshold or change the bootstrap merely to make synthetic tests pass. First validate plausible dependence parameters with lifecycle experiments and independent statistical review.
5. The lifecycle diagnostic in #697 provides empirical evidence about engine process/TT state. The present calibration harness provides controlled synthetic stress. Neither substitutes for the other.
6. No change to the promotion estimator, stage thresholds, or #372 authority is authorized by this document.

## Known model limits

- A Gaussian random intercept and AR(1) process are stress models, not claims about the true distribution of opening or TT effects.
- The model does not yet include non-stationary drift, opening-specific heterogeneity, seed families, or outcome-dependent game invalidity.
- The Clopper-Pearson interval assumes the outer calibration experiments are independent. Each experiment therefore uses a distinct simulation seed.
- The current bootstrap resamples whole pairs but not contiguous blocks of pairs. If serial dependence across pairs is plausible, this may understate uncertainty; the calibration stress is designed to expose that limitation, not conceal it.

## Random-stream provenance

Each outer experiment uses separate deterministic random streams for synthetic
outcomes and bootstrap resampling. For base seed `s` and experiment index
`i` (zero-based):

- simulation outcomes use `s + 2i`;
- bootstrap resampling uses `s + 2i + 1`.

Different strength-grid cells reserve non-overlapping seed blocks based on the
experiment count. The output records the base seed and seed policy. This avoids
using the same initial pseudo-random sequence for both data generation and
resampling.
