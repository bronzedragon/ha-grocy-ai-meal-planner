# Grocy AI Meal Planner

![Grocy AI Meal Planner icon](custom_components/grocy_ai_meal_planner/brand/icon.png)

Version 0.1.3 — development preview

[![HACS / Marketplace validation](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hacs.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hacs.yml) [![Hassfest](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hassfest.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hassfest.yml) [![Planner tests](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/tests.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/tests.yml)

Local AI-powered meal planning for Home Assistant and Grocy. Uses an Ollama-compatible server, including Hailo-Ollama. The LLM selects existing recipe IDs only and receives no Grocy API credentials or write tools. The integration creates approved meal entries without consuming stock, modifying recipes or creating shopping lists.

## Planning policy

A rolling 21-day window starts tomorrow by default. An optional manual start date can override this. Monday through Friday: Dinner only. Saturday and Sunday: Breakfast, Lunch and Dinner. Maximum 33 eligible meal slots (11 per week). Existing entries of any type occupy their date and meal section; partially planned weekends receive only missing meals. A fully occupied window results in no_changes, no LLM request and no new review notification.

The example automation runs Sundays at 10:00 AM in the HA local timezone. It does not replace an outstanding proposal. On a normally completed weekly cycle only 11 new slots need filling, plus any gaps.

## Branding

The integration includes its own transparent 256 × 256 and 512 × 512 PNG icons in `custom_components/grocy_ai_meal_planner/brand/`. Home Assistant 2026.3 and newer support local custom integration brand images. This is an independent custom integration; the artwork is not an official Home Assistant or Grocy logo. Icon display in HACS may depend on the installed frontend version.

## Installation

### Install using Marketplace / HACS (custom repository)

Add `https://github.com/bronzedragon/ha-grocy-ai-meal-planner` as a custom repository of type Integration. Install Grocy AI Meal Planner from the default branch until a versioned release is available. This is not yet listed in the public catalog. Complete steps 2–6 below after installation; Marketplace/HACS installs the integration files, not the examples. Download the example YAML files separately. YAML configuration is required; a UI config flow is not available yet.

### Manual installation and configuration

1. Copy custom_components/grocy_ai_meal_planner into /config/custom_components/ (skip if already installed using Marketplace/HACS).
2. Copy examples/package.yaml into /config/packages/ if packages are enabled, or merge the relevant YAML manually. Replace the notify.mobile_app_your_phone placeholder with your notification action, or remove the optional mobile automations.
3. Add these entries to secrets.yaml, using your own reachable URLs and API key:

~~~yaml
grocy_api_url: http://your-grocy-host/api
grocy_api_key: YOUR_GROCY_API_KEY
grocy_ai_llm_url: http://your-ollama-host:8000
~~~

Use a direct Grocy API URL accessible from HA Core, not browser-only authenticated ingress. Keep credentials private and use HTTPS where configured. Do not expose these services to the public internet.

4. Check HA configuration and restart.
5. Add the optional Markdown review card from examples/dashboard.yaml.
6. Call grocy_ai_meal_planner.generate in Developer Tools > Actions. Review all meals and servings before approval.

The Grocy meal sections must be named Breakfast, Lunch and Dinner. The integration discovers their IDs. Optional recipe_ids allowlists restrict recipe selection per section. Preferences are soft prompts only.

## Approval and revision

Use the mobile notification or Developer Tools action:

~~~yaml
action: grocy_ai_meal_planner.approve
data:
  proposal_id: "COPY_CURRENT_PROPOSAL_ID"
~~~

Reject with grocy_ai_meal_planner.reject and the pending ID. Revise using generate with replace_proposal_id and optional feedback. A successful revision produces a new ID. Approval rechecks the recipe, section and occupancy before writing, and rechecks occupancy immediately before each POST. No Grocy writes happen during generation.

If writes are interrupted, inspect the saved applied and in_flight attributes on sensor.grocy_ai_meal_plan and reconcile Grocy manually. Only then call acknowledge_reconciliation with the proposal ID. There is no automatic rollback or retry of ambiguous writes. Restart during apply enters needs_review.

## Upgrade from the earlier 0.1.0 prototype

Reject pending proposals and reconcile interrupted writes first. Remove the old sections YAML option; the weekday/weekend policy replaces it. Update the package and dashboard examples while preserving your secrets and actual notification service.

## Limitations

Inventory ranking is approximate: ingredient presence and near-expiry hints, not quantity, nested recipes, unit conversion, prices, reservations, nutrition or dietary guarantees. Use curated recipes and review quantities and dietary suitability. The model receives up to 16 candidate recipes per seven-slot batch. Small-model output and context capacity need live testing. There is no transaction across Grocy writes, so concurrent manual editing can race with the occupancy checks; avoid edits during application.

This is a YAML-configured prototype with persistent HA storage and a state-machine sensor, not an entity-registry sensor or UI config flow. Test against a disposable Grocy instance first. Live Home Assistant, Grocy, Hailo-Ollama and mobile notification behavior have not been verified.

## Development

GitHub Actions run HACS/Marketplace validation, Hassfest, and dependency-free planner tests on pushes, pull requests and manual dispatch. The two integration validators also run nightly. The unit tests run on Python 3.12, 3.13 and 3.14; this matrix does not establish a minimum supported Home Assistant version.

**Temporary development exclusion:** HACS validation ignores `topics` while repository topics are unset. Remove this exclusion before requesting public catalog inclusion. The local branding check is enabled. A successful development check is not equivalent to catalog approval or live runtime validation.


Run python -m unittest discover -s tests -v from the repository root. Pure Python tests cover scheduling, occupied slots, rolling overlap, model response validation and inventory ranking. They do not test live API requests or persistence.

Future milestones: config and options flow, quantity-aware stock planning, recipe classification, cost/shopping suggestions, dedicated review UI, partial approval, leftovers and batch cooking, optional Grocy Meal Sections interoperability.

MIT license.
