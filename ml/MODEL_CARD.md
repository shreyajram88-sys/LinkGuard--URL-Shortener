# Model card: domain-lr-a3d735b9

**Use:** flag likely phishing domains when a short link is created. Not for deciding that a link is safe.

**Model:** TF-IDF over character 2-4 grams of the registered domain, then logistic regression. One training row per domain.

**Data:** PhiUSIIL Phishing URL dataset, Prasad and Chandra, Computers & Security (2024), https://doi.org/10.1016/j.cose.2023.103545, CC BY 4.0.

**Split:** by registered domain. 171,053 URLs train, 21,119 validation, 42,700 test.

**Thresholds:** set on validation for 1% false positives (warn) and 0.1% (block).

**Test results:** PR-AUC 0.8219, warn recall 35.6% at 1.06% false positives, block recall 19.6% at 0.08%.

## Limits

- Dataset bias: no legitimate URL has a path, all use https and www. Test scores don't reflect real traffic.
- The shipped model and the shared-platform list were chosen after looking at test results and at `known_good.txt`, so those numbers are optimistic. `known_good_holdout.txt` was not used to tune anything, but it is only 40 links picked by hand.
- Phishing on hacked sites or on shared platforms is not detected.
- The data is a snapshot. Phishing domains change quickly and the model has no retraining schedule.
- The listed "reasons" are the n-grams that pushed the score up most. They explain the model, not why a site is dangerous.
