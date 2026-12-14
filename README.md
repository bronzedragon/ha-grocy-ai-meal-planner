# Grocy AI Meal Planner

![Grocy AI Meal Planner icon](custom_components/grocy_ai_meal_planner/brand/icon.png)

Version 0.4.6 — Direct date-safe candidate indexing

[![HACS / Marketplace validation](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hacs.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hacs.yml) [![Hassfest](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hassfest.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/hassfest.yml) [![Planner tests](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/tests.yml/badge.svg)](https://github.com/bronzedragon/ha-grocy-ai-meal-planner/actions/workflows/tests.yml)

Local AI-powered meal planning for Home Assistant and Grocy. Uses an Ollama-compatible server, including Hailo-Ollama. The LLM selects existing recipe IDs only and receives no Grocy API credentials or write tools. The integration creates approved meal entries without consuming stock, modifying recipes or creating shopping lists.

## Direct repetition troubleshooting

Each requested slot now includes a deterministic list of allowed recipe IDs excluding existing scheduled meals within six calendar days either side of that slot. Explicit `must_differ_from` fields identify all other slots less than seven days apart, across meal roles. Seven days apart is allowed. Each slot now returns a one-based index into its own allowed recipe list instead of a raw recipe ID. A positive integer in range can only decode to a date-eligible recipe. Zero means abstention. This avoids duplicating large enumerations in the provider's output schema and does not truncate the recipe catalog. Cross-slot repetition is checked on decoded IDs, not indices; invalid indices and conflicting batches still fail. The model must use the list positions accurately; meal suitability and rationale require review. Direct batch errors identify the recipe ID and conflicting dates. On a deterministic constraint failure, the bounded error is saved in the draft and included in the next explicitly initiated Direct request. No extra AI call, fallback, partial acceptance or Grocy write occurs automatically. Resume existing compatible drafts without new date or replacement parameters. Inventory projection refinements are deferred to the next milestone.

## Planning strategy

In the AI Task policy screen select Sequential (existing default) or Direct (complete planning window). Local Ollama continues to use Sequential only. Direct sends one request containing exact unfilled slots, all eligible recipes, known per-serving-scaled product requirements, uncertainty warnings, relevant available stock lots after existing meal reservations, recent existing recipe IDs, and preferences. It does not send API credentials, raw Grocy records, or grant write access. This extends the information shared with the selected AI Task provider.

Direct uses a bounded numeric candidate index and text rationale field per slot; Python maps indices to actual recipe IDs before validation. The complete response must match the requested fields, allowed IDs and seven-calendar-day repetition rule before any batch is accepted. Python independently projects cumulative inventory. There is no automatic retry, partial acceptance, provider fallback or Grocy write. Shortages are permitted unless preferences prohibit them. The existing 60–900-second timeout applies to the whole request. The 200000-byte input limit is enforced without truncation. Direct does not support `max_steps`; a failed Direct batch is retried explicitly as a full request. Sequential drafts remain compatible on update, but switching strategy requires discarding an incompatible incomplete draft. A pending completed proposal is retained until approved, rejected or explicitly revised using its `replace_proposal_id`. No change to existing proposals on configuration alone.

## AI Task eligibility troubleshooting

Empty Grocy Userfields arrays (`[]`), empty objects and missing/null metadata are treated as unclassified. AI Task mode accepts these normal recipes unless a role-specific allowlist excludes them; local mode still requires explicit eligibility. The read-only `recipe_catalog` response now reports the active inference provider, selected AI Task entity, classification counts, and per-role allowlist sizes (`null` means unrestricted, `0` means explicitly empty). No automatic provider change or fallback occurs. Existing compatible drafts remain valid. Direct planning is available as an optional strategy starting in v0.4.4.

## AI Task future meal selection

A planned meal may require purchasing ingredients or verifying uncertain stock. The AI Task prompt now explicitly allows this unless household preferences prohibit it, while preferring suitable meals with verified stock. Explicit restrictions still apply and inventory shortages remain visible for household review; no automatic shopping, inventory changes or fallback are introduced. A valid zero recipe ID still pauses generation. The error reports candidate stock-status counts; opt-in `debug_model_output: true` logs the model's abstention rationale (up to 500 characters, escaped) to local HA logs. This may contain private recipe or preference information, so redact it before sharing. Existing compatible drafts can resume without discarding. Direct mode uses the same future-meal policy.

## Inference providers

Existing installations retain local Ollama/Hailo-Ollama until explicitly changed. In Settings → Devices & services → Grocy AI Meal Planner → Configure, choose Home Assistant AI Task and select an existing generate-data entity (for example `ai_task.openai_ai_task`), then save planning policy. No OpenAI API key is needed in this integration. Cloud selection explicitly authorizes sending recipe names, projected inventory summaries and household preferences to the selected provider; no Grocy credentials are sent. There is no automatic provider fallback.

Sequential AI Task mode uses the native structured `ai_task.generate_data` action, one chronological meal per request, with every eligible non-repeating recipe (no 3-item shortlist), allowing unclassified normal recipes when that role has no explicit allowlist. Explicit tags/exclusions and configured allowlists remain binding. Inventory is projected in Python; the model chooses the recipe and returns a rationale. A zero or invalid ID pauses the draft; no automatic retries or ranked fallback. The five-minute default timeout (1–15 minutes) applies per call. Inputs above 200000 UTF-8 bytes fail explicitly. Direct full-window planning is separately selectable. Switching provider or AI Task entity requires discarding an incompatible draft. Approval remains mandatory and checks current eligibility. Use `max_steps: 1` to test before generating a full draft.

## Meal-role classification (required for local planning)

Grocy's recipe API returns Userfields alongside recipes. Create a **recipe** Userfield with internal name `meal_roles`, type Text, and enter comma-separated roles such as `Breakfast`, `Lunch, Dinner`, or `Dinner`. Use `Side dish`, `Dessert`, `Snack`, `Ingredient`, `Sub-recipe`, `Beverage`, or `Excluded` for recipes that must not occupy a standalone meal slot. Values are case-insensitive; semicolon-separated and list values are also accepted. Unknown values or a combination of standalone and non-meal tags are excluded. Blank/missing fields are unclassified.

Existing integration recipe ID allowlists remain supported: an unclassified normal recipe is eligible only in explicitly listed roles; an existing list also restricts tagged recipes for that role. Explicit conflicting, excluded, malformed or non-normal recipes cannot be overridden by allowlists. Omit a role from the allowlists to use all recipes tagged for that role. A role mapped to an empty list excludes all recipes for that role. No recipe names are automatically interpreted as classification, and the integration never writes Grocy Userfields.

Use Developer Tools → Actions → `grocy_ai_meal_planner.recipe_catalog` with empty data to retrieve counts and each recipe's ID, name, classification and eligible roles. No LLM request is needed. If no eligible non-repeating recipes remain for a slot, generation pauses with an explanatory message. On resume, saved draft selections are checked against current classification and inventory; ineligible selections are removed. Existing drafts can resume after Grocy metadata is updated, without changing planner settings. Changing the integration's recipe allowlist still requires discarding an incompatible draft. Approval checks eligibility again before writing. Verified covered stock is ranked first, measurable shortages second, and unknown coverage last; unknown is not proof of availability. The existing explicit ranked fallback opt-in and nonempty role allowlist requirement remains in force.

## Shared LLM server

Inference now has a configurable total deadline of 300 seconds (5 minutes) per request, including server queue time, with a 60-second TCP connection limit and no separate socket-read deadline. Configure `llm_timeout` (60–900 seconds) in integration options or override it for a single Generate action. Changes to this operational timeout do not invalidate an existing draft. Previously saved timeout values outside the new range use the new 300-second default; valid saved values remain unchanged. Out-of-range action overrides are rejected. Grocy requests retain their 30-second deadline; model discovery uses 60 seconds. Inference timeouts pause the draft without automatic retries, since the shared server may still be processing the request. Resume when the server is available. This does not alter upstream proxy or server-side timeouts, and invalid model responses still fail validation independently of the timeout.

For troubleshooting rejected model responses, `debug_model_output: true` on the Generate action logs a bounded preview of each rejected response to the local Home Assistant log. Off by default. The model may echo private recipe names or preferences, so enable only for a diagnostic run and redact logs before sharing. The option is not persisted in the draft.

## Small-model shortlist

Version 0.3.10 ranks eligible recipes in Python and transmits at most three options per meal, reduced to two on retry. The prompt frames selection as a draft recommendation for review. Rejected row responses are distinguished from model refusals and out-of-shortlist labels. Opt-in `debug_model_output` logs the exact transmitted candidate rows alongside rejected output; recipe names may be private, so redact before sharing. Matching remains strict: a misspelled or otherwise changed row is not a valid selection, and refusals do not become AI selections. Meal-role eligibility is now enforced as described above; automatic classification is not implemented. Draft checkpoints, fallback restrictions and the five-minute default inference timeout are unchanged.

## Exact option-row responses

Version 0.3.9 accepts a single candidate letter or an exact copy of one complete option row transmitted in the current inference request. The row is validated against the request-specific shortlist after any prompt truncation; its original recipe ID is used and the selection is counted as `llm`, not `ranked_fallback`. Modified rows, mismatched labels, multiple options and rows from a different prompt format remain invalid. Existing drafts and the five-minute default inference timeout are unchanged. Exact option echoes identify a candidate but do not prove that the model reasoned about suitability or inventory; review the proposal as usual.

## Selection quality safeguards

Version 0.3.6 excludes a recipe if it was scheduled on the current or preceding six calendar dates (including earlier proposals in the same draft). If no eligible recipe remains, generation pauses rather than repeating it. Ranked fallback is off by default and requires both explicit action opt-in and a nonempty role-specific recipe ID allowlist. All-fallback proposals cannot be approved, including older proposals with selection-source metadata. Model selection still requires a valid single candidate; rejected responses report bounded letter/numeric output or its length only. Older incomplete drafts must be discarded before generating with these safeguards. These constraints do not classify recipes automatically or enforce dietary preferences; use the role allowlists for known suitable recipes. A recipe can be selected again seven days after its previous use.

## Procedural generation

Generate works through missing slots in ascending date order and Breakfast/Lunch/Dinner order within each day. Each LLM call sees only the current slot and its ranked candidates. After each accepted selection, a private Home Assistant draft checkpoint is saved and projected stock is allocated. No Grocy writes occur. The sensor reports `generating` or `generation_paused`, `draft_id`, `generation_progress`, and `draft_entries`. Only a complete proposal becomes `pending` and can be approved. An existing pending proposal is retained internally during a replacement draft and restored if the draft is discarded.

By default Generate completes all missing slots in a single service invocation. Set `max_steps: 1` to select at most one new meal per invocation (or another limit), then invoke Generate again without a new date/feedback. After an error or restart, Generate resumes the original window: it refreshes Grocy data, skips now-occupied/past slots, validates saved recipes and replays their projected inventory allocations in chronological order before selecting new meals. It does not automatically restart after a reboot. Planning settings must match the saved draft; discard it before changing the plan or feedback. Use `discard_draft` with the sensor's `draft_id` to abandon an incomplete run. If the original window has expired, discard and start again. A resumed window may be shorter if dates have passed. Stock reservations remain virtual and are recalculated on resume. The regular weekly automation does not automatically resume a paused draft; manually call Generate.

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

## Hailo-Ollama inference troubleshooting

Version 0.3.4 uses candidate letters (A–H), mapped internally to Grocy recipe IDs. A second attempt uses a simpler prompt. In v0.3.4–0.3.5, if both responses were invalid, the planner defaulted to the first inventory-ranked candidate and marked the meal as `ranked_fallback`; valid model choices are marked `llm`. The proposal includes `selection_summary`, `selection_source` and `selection_attempts`, and the review notification identifies fallbacks. As of v0.3.6, valid AI selection is required by default; see the selection quality safeguards above. No fallback occurs for transport/HTTP failures, invalid inventory data or missing recipes. Ranked fallback does not enforce free-text dietary preferences; review every meal before approval. No Grocy write occurs during generation.


Version 0.3.3 identifies the failing generation stage, meal date and role, and inference attempt where applicable. Invalid model selections report the exact permitted ID list and a bounded numeric response when safe; arbitrary model text and API payloads are omitted. In v0.3.3 the retry explicitly listed valid IDs and requested a single integer; v0.3.4 replaces this protocol with letter choices and an explicitly labeled fallback. An empty recipe allowlist excludes every recipe for that role; omit the role from the JSON object to allow all eligible normal recipes.


Version 0.3.2 accepts a plain integer or an identical integer echoed on its own line before a single-element JSON array (for example, `42` followed by `[42]`) for single-meal selections. All selections must still belong to the exact recipe shortlist sent to the model. Conflicting IDs, arbitrary surrounding text, booleans, extra selections and out-of-list IDs are rejected. Multi-meal parsing remains strict. The observed Qwen2.5-1.5B response is covered by regression tests.


Version 0.3.1 bounds selection prompts to 1,400 UTF-8 bytes and eight candidates, removes newline separators and limits preference text sent to the model. This is a conservative byte budget, not a guaranteed token limit. The full preference setting is retained in Home Assistant. LLM HTTP errors now classify known server error messages without exposing raw response bodies or meal prompts. If an error persists, test a short /api/chat request against the same installed model and inspect server logs. The IPv4 workaround remains supported; automatic address-family fallback and reconfiguration are not included in this patch.

## Inventory review

Each new proposal includes an inventory_summary and per-meal inventory status (covered, shortfall, unknown). Per-product quantities are in the Grocy stock quantity unit and include required, allocated and shortfall amounts. Warnings describe incomplete calculations. Existing saved proposals are unchanged and may lack inventory data. Use the dashboard or sensor attributes to inspect the snapshot before approving.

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

Inventory projection accounts for fixed recipe quantities, base servings, direct product-specific or global quantity-unit conversions (including inverses), nested recipe servings, and dated stock lots. All existing scheduled recipe meals from today through the end of the window reserve stock first, even if later than a proposed meal. New meals allocate stock chronologically using earliest eligible best-before dates. No actual stock is consumed. The model selects one meal at a time from up to 8 ranked recipes, so a full default window can take 33 sequential inference calls. Missing/conflicting conversions, variable ingredients, single-unit checks, malformed lots, unknown existing demand and circular recipes are flagged. Transitive conversions, subproduct substitution, minimum stock levels, planned purchases, opened/freezer-specific expiration adjustments, prices, dietary guarantees and exact Grocy fulfillment parity are not implemented. Shortfalls and unknowns remain proposals for manual review, not automatic purchases. Coverage is a snapshot and is not recalculated on approval; the original slot and recipe checks remain. The Grocy object endpoints and nested recipe semantics require live verification against your instance. Avoid editing stock and meal plans during planning/application.

This development preview provides a config entry, options flow and registry-backed status sensor with persistent proposal storage. Test against a disposable Grocy instance first. Live Home Assistant, Grocy, Hailo-Ollama and mobile notification behavior have not been verified.

## Development

GitHub Actions run HACS/Marketplace validation, Hassfest, and dependency-free planner tests on pushes, pull requests and manual dispatch. The two integration validators also run nightly. The unit tests run on Python 3.12, 3.13 and 3.14; this matrix does not establish a minimum supported Home Assistant version.

**Temporary development exclusion:** HACS validation ignores `topics` while repository topics are unset. Remove this exclusion before requesting public catalog inclusion. The local branding check is enabled. A successful development check is not equivalent to catalog approval or live runtime validation.


Run python -m unittest discover -s tests -v from the repository root. Pure Python tests cover scheduling, occupied slots, rolling overlap, model response validation and inventory ranking. They do not test live API requests or persistence.

Future milestones: recipe classification, cost/shopping suggestions, dedicated review UI, partial approval, leftovers and batch cooking, optional Grocy Meal Sections interoperability.

MIT license.
