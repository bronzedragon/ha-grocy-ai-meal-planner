# Grocy AI Meal Planner

![Grocy AI Meal Planner icon](custom_components/grocy_ai_meal_planner/brand/icon.png)

Version 0.2.0 — native configuration preview

[![HACS / Marketplace validation](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hacs.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hacs.yml) [![Hassfest](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hassfest.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hassfest.yml) [![Planner tests](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/tests.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/tests.yml)

Local AI-powered meal planning for Home Assistant and Grocy. Uses an Ollama-compatible server, including Hailo-Ollama. The LLM selects existing recipe IDs only and receives no Grocy API credentials or write tools. The integration creates approved meal entries without consuming stock, modifying recipes or creating shopping lists.

## Planning policy

A rolling window starts tomorrow by default and covers 21 days unless changed in options. An optional manual start date can override this. Monday through Friday: Dinner only. Saturday and Sunday: Breakfast, Lunch and Dinner. With the default policy, a maximum of 33 eligible meal slots (11 per week). Existing entries of any type occupy their date and meal section; partially planned weekends receive only missing meals. A fully occupied window results in no_changes, no LLM request and no new review notification.

The example automation runs Sundays at 10:00 AM in the HA local timezone. It does not replace an outstanding proposal. On a normally completed weekly cycle only 11 new slots need filling, plus any gaps.

## Branding

The integration includes its own transparent 256 × 256 and 512 × 512 PNG icons in `custom_components/grocy_ai_meal_planner/brand/`. Home Assistant 2026.3 and newer support local custom integration brand images. This is an independent custom integration; the artwork is not an official Home Assistant or Grocy logo. Icon display in HACS may depend on the installed frontend version.

## Installation

### Install using Marketplace / HACS (custom repository)

Add `https://github.com/bronzedragon/ha-grocy-ai-meal-planner` as a custom repository of type Integration. Install Grocy AI Meal Planner from the default branch until a versioned release is available. This is not yet listed in the public catalog. Complete the configuration steps below after installation; Marketplace/HACS installs the integration files, not the examples. Download the example YAML files separately. Configure the integration from Settings → Devices & services → Add integration → Grocy AI Meal Planner.

### Configure in Home Assistant

1. If installing manually, copy custom_components/grocy_ai_meal_planner into /config/custom_components/ and restart Home Assistant.
2. Open Settings → Devices & services → Add integration → Grocy AI Meal Planner. Enter the Grocy API URL/key and the local LLM base URL (for Hailo-Ollama, typically port 8000).
3. Choose an installed model and map Breakfast, Lunch and Dinner to three distinct Grocy sections. Defaults are 21 days, weekday dinners, weekend breakfasts/lunches/dinners, and 3 servings. Use Configure to change these options later (1–42 days).
4. Add examples/package.yaml for optional scheduled generation and mobile notifications. Replace the notification service placeholder or remove the mobile automations. The integration itself requires no YAML.
5. Add examples/dashboard.yaml if desired. Verify the entity ID is sensor.grocy_ai_meal_plan (if an existing registry entry caused a suffix, rename the sensor or update the examples).
6. Call grocy_ai_meal_planner.generate in Developer Tools → Actions. Review every entry before approval.

Setup uses read-only Grocy section and Ollama /api/tags discovery; it does not download models or run inference. Credentials are held in Home Assistant's config entry storage. Use direct reachable URLs and HTTPS where configured. Do not expose either service to the public internet.

Options are read at generation time, without reload. Existing proposals keep their original schedule, servings, section IDs and recipe choices. Approval still checks Grocy for conflicts. The setup endpoints are intentionally fixed for this milestone; changing them requires resolving existing proposals and recreating the config entry. Only one entry is supported.

## Approval and revision

Use the mobile notification or Developer Tools action:

~~~yaml
action: grocy_ai_meal_planner.approve
data:
  proposal_id: "COPY_CURRENT_PROPOSAL_ID"
~~~

Reject with grocy_ai_meal_planner.reject and the pending ID. Revise using generate with replace_proposal_id and optional feedback. A successful revision produces a new ID. Approval rechecks the recipe, section and occupancy before writing, and rechecks occupancy immediately before each POST. No Grocy writes happen during generation.

If writes are interrupted, inspect the saved applied and in_flight attributes on sensor.grocy_ai_meal_plan and reconcile Grocy manually. Only then call acknowledge_reconciliation with the proposal ID. There is no automatic rollback or retry of ambiguous writes. Restart during apply enters needs_review.

## Upgrade from YAML (0.1.x)

Back up Home Assistant and Grocy. Keep the old YAML and secrets for the first restart after installing 0.2.0. A successful import creates a single config entry, preserving the model, servings, preferences and recipe allowlists, and maps the original Breakfast/Lunch/Dinner section names. If import fails, verify endpoints and model availability, then restart. After the entry loads, remove only the old grocy_ai_meal_planner YAML block; keep your scheduling and notification automations.

The original persistent storage key is retained. Pending proposals from a successful YAML import remain available, with their original ID and contents. Interrupted writes remain locked for reconciliation. A manually created replacement entry cannot approve a proposal belonging to a previous or unknown config entry; reject and regenerate, or reconcile interrupted writes manually. Never delete the storage file to bypass reconciliation.

## Limitations

Inventory ranking is approximate: ingredient presence and near-expiry hints, not quantity, nested recipes, unit conversion, prices, reservations, nutrition or dietary guarantees. Use curated recipes and review quantities and dietary suitability. The model receives up to 16 candidate recipes per seven-slot batch. Small-model output and context capacity need live testing. There is no transaction across Grocy writes, so concurrent manual editing can race with the occupancy checks; avoid edits during application.

This development preview provides a config entry, options flow and registry-backed status sensor with persistent proposal storage. Test against a disposable Grocy instance first. Live Home Assistant, Grocy, Hailo-Ollama and mobile notification behavior have not been verified.

## Development

GitHub Actions run HACS/Marketplace validation, Hassfest, and dependency-free planner tests on pushes, pull requests and manual dispatch. The two integration validators also run nightly. The unit tests run on Python 3.12, 3.13 and 3.14; this matrix does not establish a minimum supported Home Assistant version.

**Temporary development exclusion:** HACS validation ignores `topics` while repository topics are unset. Remove this exclusion before requesting public catalog inclusion. The local branding check is enabled. A successful development check is not equivalent to catalog approval or live runtime validation.


Run python -m unittest discover -s tests -v from the repository root. Pure Python tests cover scheduling, occupied slots, rolling overlap, model response validation and inventory ranking. They do not test live API requests or persistence.

Future milestones: quantity-aware stock planning, recipe classification, cost/shopping suggestions, dedicated review UI, partial approval, leftovers and batch cooking, optional Grocy Meal Sections interoperability.

MIT license.
