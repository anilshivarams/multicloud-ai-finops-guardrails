# Multimodal Inference Capacity Planning

## Background

In [Beyond prefill-decode: scaling open-weight multimodal LLMs with TEPD disaggregation](https://blog.cloudflare.com/tepd-disaggregation/) (23 Dec 2026), Cloudflare Workers AI describes separating tokenization, vision encoding, prefill, and decoding. Tokenization runs on CPUs, cached prompts can avoid repeated image encoding, and each stage scales independently. Cloudflare reports that its production p95 time to first token fell by 51.9% while prompt throughput rose by 24.2%. The post also notes that traffic mix and fleet size differed between the measured windows.

Disaggregation is not automatically cheaper. Extra spare replicas and data transfer between services add cost, and a colocated pool can share GPUs across stages. \`scripts/inference_capacity_planner.py\` therefore evaluates both architectures in every supplied cloud region.

## Sizing Model

Each scenario describes one traffic profile. All requests are tokenized because the full token sequence is needed to find cached prefixes. Only uncached images are encoded, and only uncached prompt tokens go through prefill. Every output token goes through decode. Both architectures use the same cache fractions for a given scenario.

- **Disaggregated:** Each stage is sized for its highest load across all scenarios. Every stage offers one or more homogeneous instance options.
- **Colocated:** For each scenario, GPU occupancy is the sum of encoding, prefill, and decode load divided by the corresponding colocated throughput. CPU occupancy is the tokenization load divided by its throughput. The replica count is based on the larger of the two.
- **Headroom and availability:** Required replicas are rounded up after reserving headroom through \`target_utilization\`. With \`high_availability\` enabled, every active pool receives one spare replica. A stage with no load receives no replicas.
- **Instance selection:** Dynamic programming finds the lowest-cost combination of disaggregated instances that fits each stage's replica limit and the cloud's total GPU quota.
- **Cost:** Monthly compute cost uses the supplied hourly prices and hours. Disaggregated plans add the supplied transfer cost per million requests, using \`average_requests_per_second\`.

## Decision Rules

A plan is excluded if its location is outside \`allowed_locations\`, if any replica limit or GPU quota is exceeded, or if its unrounded monthly cost exceeds \`monthly_budget_usd\`. The cheapest remaining plan wins. Ties prefer fewer GPUs and then the plan identifier. Unknown fields, duplicate JSON keys, and invalid numbers are rejected rather than silently ignored.

Regions that exceed a constraint remain in the report with the reasons, which helps explain the decision during a FinOps review.

## Rollout Guidance

1. Replace the synthetic throughput and price values with measurements from each target deployment on Azure, GCP Vertex AI, or Huawei Cloud ModelArts.
2. Include text-only, image-heavy, and long-context scenarios.
3. Check the recommended plan against latency objectives with a load test, then compare actual spend using the FOCUS 1.2 normalizer.
4. Re-run the planner before changing traffic mix or committing to reserved capacity.

## Limitations

This is an offline capacity estimator. It does not simulate queues, predict latency, or model quadratic attention cost, cache storage, autoscaling delays, or minimum billing periods. Throughput values should already reflect the expected input lengths. Sizing each disaggregated stage for a different scenario's peak is conservative and can overestimate the capacity needed if those peaks never occur together. Each disaggregated pool uses a single instance type.
